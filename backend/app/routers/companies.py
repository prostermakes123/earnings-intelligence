from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analytics import company_history, company_table, drift_summary, get_settings
from ..db import get_db
from ..models import Company, EarningsCall, Transcript
from ..services import company_payload, result_payload
from ..market.provider import price_series

router = APIRouter(prefix="/api/companies", tags=["companies"])


def _get_company(session: Session, ticker: str) -> Company:
    company = session.scalar(select(Company).where(Company.ticker == ticker.upper()))
    if company is None:
        raise HTTPException(status_code=404, detail=f"Company '{ticker.upper()}' is not tracked")
    return company


@router.get("")
def list_companies(q: str | None = Query(default=None), session: Session = Depends(get_db)):
    rows = company_table(session)
    if q:
        needle = q.lower()
        rows = [r for r in rows if needle in r["ticker"].lower() or needle in r["company"].lower()]
    return {"companies": rows, "count": len(rows)}


@router.get("/{ticker}")
def get_company(ticker: str, session: Session = Depends(get_db)):
    return company_payload(session, _get_company(session, ticker))


@router.get("/{ticker}/sentiment")
def get_company_sentiment(ticker: str, session: Session = Depends(get_db)):
    company = _get_company(session, ticker)
    settings = get_settings(session)
    return {
        "ticker": company.ticker,
        "company_name": company.company_name,
        "history": company_history(session, company.id),
        "drift": drift_summary(session, company, settings["drift_threshold"]),
    }


@router.get("/{ticker}/earnings")
def get_company_earnings(ticker: str, session: Session = Depends(get_db)):
    company = _get_company(session, ticker)
    rows = session.execute(
        select(EarningsCall, Transcript)
        .join(Transcript, Transcript.earnings_call_id == EarningsCall.id)
        .where(EarningsCall.company_id == company.id)
        .order_by(EarningsCall.earnings_date.desc())
    ).all()
    return {
        "ticker": company.ticker,
        "earnings": [
            {
                "call_id": call.id,
                "transcript_id": transcript.id,
                "period": f"{call.fiscal_quarter} {call.fiscal_year}",
                "earnings_date": call.earnings_date.isoformat(),
                "status": call.transcript_status,
                "source_type": transcript.source_type,
                "is_demo": transcript.source_type == "demo_fixture",
                "score": transcript.result.overall_score if transcript.result else None,
                "label": transcript.result.sentiment_label if transcript.result else None,
                "confidence": transcript.result.confidence if transcript.result else None,
            }
            for call, transcript in rows
        ],
    }


@router.get("/{ticker}/prices")
def get_company_prices(
    ticker: str,
    start: str | None = Query(default=None),
    session: Session = Depends(get_db),
):
    company = _get_company(session, ticker)
    from datetime import date as date_cls

    start_date = None
    if start:
        try:
            start_date = date_cls.fromisoformat(start)
        except ValueError:
            raise HTTPException(status_code=400, detail="start must be YYYY-MM-DD")
    return {"ticker": company.ticker, "prices": price_series(session, company.id, start_date)}


def _topic_map(payload: dict) -> dict[str, dict]:
    return {row["topic"]: row for row in payload.get("topics", [])}


@router.get("/{ticker}/compare")
def compare_calls(
    ticker: str,
    left: int = Query(...),
    right: int = Query(...),
    session: Session = Depends(get_db),
):
    company = _get_company(session, ticker)
    transcripts = session.scalars(
        select(Transcript)
        .join(EarningsCall, EarningsCall.id == Transcript.earnings_call_id)
        .where(EarningsCall.company_id == company.id, Transcript.id.in_([left, right]))
    ).all()
    if len(transcripts) != 2:
        raise HTTPException(status_code=404, detail="Both transcripts must belong to this company")

    payloads = {t.id: result_payload(session, t) for t in transcripts}
    left_payload = payloads[left]
    right_payload = payloads[right]
    left_topics = _topic_map(left_payload)
    right_topics = _topic_map(right_payload)
    all_topics = sorted(set(left_topics) | set(right_topics))

    changes = []
    for topic in all_topics:
        a = left_topics.get(topic, {}).get("score")
        b = right_topics.get(topic, {}).get("score")
        if a is None or b is None:
            changes.append(
                {
                    "topic": topic,
                    "left_score": a,
                    "right_score": b,
                    "delta": None,
                    "note": "Topic only present in one call",
                }
            )
        else:
            changes.append(
                {
                    "topic": topic,
                    "left_score": a,
                    "right_score": b,
                    "delta": round(b - a, 3),
                    "note": "Improved" if b - a > 0.05 else "Deteriorated" if b - a < -0.05 else "Stable",
                }
            )
    changes.sort(key=lambda c: abs(c["delta"]) if c["delta"] is not None else -1, reverse=True)

    def brief(payload: dict) -> dict:
        return {
            "transcript_id": payload["transcript_id"],
            "period": payload["call"]["period"],
            "earnings_date": payload["call"]["earnings_date"],
            "score": payload["result"]["overall_score"],
            "label": payload["result"]["sentiment_label"],
            "confidence": payload["result"]["confidence"],
            "management_score": payload["result"]["management_score"],
            "topics": payload["topics"],
            "findings": payload["findings"],
            "outlook": payload["outlook"],
        }

    return {
        "ticker": company.ticker,
        "company_name": company.company_name,
        "left": brief(left_payload),
        "right": brief(right_payload),
        "topic_changes": changes,
        "score_delta": round(
            right_payload["result"]["overall_score"] - left_payload["result"]["overall_score"], 3
        ),
    }
