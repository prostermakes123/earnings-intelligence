"""Serialization helpers shared by routers."""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .analytics import company_history, drift_summary, get_settings
from .models import (
    Company,
    EarningsCall,
    Notification,
    SentimentResult,
    Transcript,
    TranscriptSegment,
)
from .nlp.lexicon import strength_for_score


def _loads(value: str | None, default):
    try:
        return json.loads(value) if value else default
    except json.JSONDecodeError:
        return default


def call_brief(call: EarningsCall, company: Company, transcript: Transcript) -> dict:
    result = transcript.result
    return {
        "call_id": call.id,
        "transcript_id": transcript.id,
        "ticker": company.ticker,
        "company": company.company_name,
        "industry": company.industry,
        "period": f"{call.fiscal_quarter} {call.fiscal_year}",
        "fiscal_quarter": call.fiscal_quarter,
        "fiscal_year": call.fiscal_year,
        "earnings_date": call.earnings_date.isoformat(),
        "source_type": transcript.source_type,
        "is_demo": transcript.source_type == "demo_fixture",
        "model_name": result.model_name if result else None,
        "score": result.overall_score if result else None,
        "label": result.sentiment_label if result else None,
        "strength": strength_for_score(result.overall_score) if result else None,
        "confidence": result.confidence if result else None,
    }


def result_payload(session: Session, transcript: Transcript) -> dict:
    call = transcript.earnings_call
    company = call.company
    result = transcript.result
    if result is None:
        raise ValueError("Transcript has not been analyzed")

    summary = _loads(result.summary_json, {})
    rows = session.execute(
        select(TranscriptSegment,)
        .where(TranscriptSegment.transcript_id == transcript.id)
        .order_by(TranscriptSegment.ordinal)
    ).scalars().all()

    segments = []
    for row in rows:
        senti = row.sentiment
        segments.append(
            {
                "ordinal": row.ordinal,
                "speaker": row.speaker,
                "role": row.speaker_role,
                "section": row.section,
                "text": row.text,
                "start": row.start_position,
                "end": row.end_position,
                "score": senti.sentiment_score if senti else 0.0,
                "label": senti.sentiment_label if senti else "neutral",
                "confidence": senti.confidence if senti else 0.35,
                "topics": [t for t in (senti.financial_topic or "").split(", ") if t] if senti else [],
                "forward_looking": senti.forward_looking if senti else False,
                "importance": senti.importance if senti else 1.0,
            }
        )

    return {
        "transcript_id": transcript.id,
        "call_id": call.id,
        "source_type": transcript.source_type,
        "is_demo": transcript.source_type == "demo_fixture",
        "company": {
            "ticker": company.ticker,
            "company_name": company.company_name,
            "industry": company.industry,
            "exchange": company.exchange,
        },
        "call": {
            "id": call.id,
            "period": f"{call.fiscal_quarter} {call.fiscal_year}",
            "fiscal_quarter": call.fiscal_quarter,
            "fiscal_year": call.fiscal_year,
            "earnings_date": call.earnings_date.isoformat(),
            "transcript_source": call.transcript_source,
        },
        "result": {
            "model_name": result.model_name,
            "overall_score": result.overall_score,
            "sentiment_label": result.sentiment_label,
            "strength": strength_for_score(result.overall_score),
            "confidence": result.confidence,
            "management_score": result.management_score,
            "management_label": result.sentiment_label if result.management_score is None else strength_for_score(result.management_score),
            "forward_looking_pct": result.forward_looking_pct,
            "positive_count": result.positive_count,
            "neutral_count": result.neutral_count,
            "negative_count": result.negative_count,
            "created_at": result.created_at.isoformat() if result.created_at else None,
        },
        "topics": _loads(result.topics_json, []),
        "findings": summary.get("findings", []),
        "outlook": summary.get("outlook", {}),
        "timeline": summary.get("timeline", []),
        "segments": segments,
        "processed_text": transcript.processed_text,
    }


def company_payload(session: Session, company: Company) -> dict:
    settings = get_settings(session)
    history = company_history(session, company.id)
    drift = drift_summary(session, company, settings["drift_threshold"])

    topic_rows: dict[str, list[dict]] = {}
    for row in history:
        transcript = session.get(Transcript, row["transcript_id"])
        if not transcript or not transcript.result:
            continue
        for topic in _loads(transcript.result.topics_json, []):
            topic_rows.setdefault(topic["topic"], []).append(
                {"period": row["period"], "date": row["earnings_date"], "score": topic["score"], "count": topic["count"]}
            )

    topics = []
    for name, points in topic_rows.items():
        avg = sum(p["score"] for p in points) / len(points)
        delta = points[-1]["score"] - points[0]["score"] if len(points) > 1 else None
        topics.append(
            {
                "topic": name,
                "average_score": round(avg, 3),
                "latest_score": points[-1]["score"],
                "delta": round(delta, 3) if delta is not None else None,
                "calls": len(points),
                "points": points,
            }
        )
    topics.sort(key=lambda t: abs(t["average_score"]), reverse=True)

    prices = [
        {"date": row.trading_date.isoformat(), "close": row.close, "volume": row.volume}
        for row in company.prices
    ]
    latest = None
    if history:
        last = history[-1]
        transcript = session.get(Transcript, last["transcript_id"])
        if transcript and transcript.result:
            summary = _loads(transcript.result.summary_json, {})
            latest = {
                **last,
                "counts": {
                    "positive": transcript.result.positive_count,
                    "neutral": transcript.result.neutral_count,
                    "negative": transcript.result.negative_count,
                },
                "findings": summary.get("findings", [])[:3],
                "outlook": summary.get("outlook", {}),
            }

    return {
        "company_id": company.id,
        "ticker": company.ticker,
        "company_name": company.company_name,
        "industry": company.industry,
        "exchange": company.exchange,
        "stats": {
            "calls_analyzed": len(history),
            "average_score": round(sum(h["score"] for h in history) / len(history), 3) if history else None,
            "latest_score": history[-1]["score"] if history else None,
            "latest_label": history[-1]["label"] if history else None,
            "latest_date": history[-1]["earnings_date"] if history else None,
            "delta": (
                round(history[-1]["score"] - history[-2]["score"], 3) if len(history) >= 2 else None
            ),
            "drift_direction": drift["direction"] if drift else "insufficient_data",
            "drift_slope": drift["slope"] if drift else None,
            "price_points": len(prices),
        },
        "history": history,
        "topics": topics,
        "prices": prices,
        "latest": latest,
        "drift": drift,
    }


def notification_payload(row: Notification) -> dict:
    return {
        "id": row.id,
        "type": row.notification_type,
        "severity": row.severity,
        "message": row.message,
        "link": row.link,
        "read": row.read_status,
        "company_id": row.company_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
