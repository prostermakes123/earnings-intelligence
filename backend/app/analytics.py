"""Read-model helpers: dashboard metrics, drift detection, company histories."""
from __future__ import annotations

import json
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import DEFAULT_SETTINGS
from .models import Company, EarningsCall, SentimentResult, Setting, Transcript


def get_settings(session: Session) -> dict:
    values = dict(DEFAULT_SETTINGS)
    for row in session.scalars(select(Setting)).all():
        try:
            values[row.key] = json.loads(row.value)
        except json.JSONDecodeError:
            values[row.key] = row.value
    return values


def set_setting(session: Session, key: str, value) -> None:
    row = session.get(Setting, key)
    payload = json.dumps(value)
    if row is None:
        session.add(Setting(key=key, value=payload))
    else:
        row.value = payload
    session.commit()


def company_history(session: Session, company_id: int) -> list[dict]:
    rows = _history_rows(session, company_id)
    return [
        {
            "call_id": call.id,
            "transcript_id": transcript.id,
            "period": f"{call.fiscal_quarter} {call.fiscal_year}",
            "earnings_date": call.earnings_date.isoformat(),
            "score": result.overall_score,
            "label": result.sentiment_label,
            "confidence": result.confidence,
            "management_score": result.management_score,
            "source_type": transcript.source_type,
        }
        for call, result, transcript in rows
    ]


def _history_rows(session: Session, company_id: int) -> list[tuple[EarningsCall, SentimentResult, Transcript]]:
    return session.execute(
        select(EarningsCall, SentimentResult, Transcript)
        .join(Transcript, Transcript.earnings_call_id == EarningsCall.id)
        .join(SentimentResult, SentimentResult.transcript_id == Transcript.id)
        .where(EarningsCall.company_id == company_id)
        .order_by(EarningsCall.earnings_date)
    ).all()


def _slope(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    xs = list(range(n))
    mx = sum(xs) / n
    my = sum(values) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, values)) / den


def _latest_evidence(result: SentimentResult, direction: str) -> str:
    try:
        summary = json.loads(result.summary_json or "{}")
    except json.JSONDecodeError:
        return ""
    findings = summary.get("findings") or []
    wanted = [f for f in findings if (f.get("sentiment_score", 0) > 0) == (direction == "improving")]
    pool = wanted or findings
    return pool[0].get("evidence", "") if pool else ""


def drift_summary(session: Session, company: Company, threshold: float = 0.15) -> dict | None:
    rows = _history_rows(session, company.id)
    if len(rows) < 2:
        return None
    scores = [result.overall_score for _, result, _ in rows]
    deltas = [round(scores[i + 1] - scores[i], 4) for i in range(len(scores) - 1)]
    slope = round(_slope(scores), 4)
    direction = "improving" if slope > 0.02 else "deteriorating" if slope < -0.02 else "stable"

    consecutive = 0
    for delta in reversed(deltas):
        if direction == "improving" and delta > 0:
            consecutive += 1
        elif direction == "deteriorating" and delta < 0:
            consecutive += 1
        elif direction == "stable":
            break
        else:
            break

    largest = max(deltas, key=abs) if deltas else 0.0
    sudden = abs(largest) >= threshold
    sustained = consecutive >= 2
    threshold_met = sudden or (direction != "stable" and abs(slope) >= threshold / 2)

    latest_call, latest_result, latest_transcript = rows[-1]
    evidence = _latest_evidence(latest_result, direction)
    company_name = company.company_name
    first, last = scores[0], scores[-1]

    topic_changes: list[dict] = []
    if len(rows) >= 2:
        previous_result = rows[-2][1]
        try:
            latest_topics = {
                row["topic"]: row["score"]
                for row in json.loads(latest_result.topics_json or "[]")
            }
            previous_topics = {
                row["topic"]: row["score"]
                for row in json.loads(previous_result.topics_json or "[]")
            }
        except json.JSONDecodeError:
            latest_topics, previous_topics = {}, {}
        for topic in set(latest_topics) & set(previous_topics):
            delta = latest_topics[topic] - previous_topics[topic]
            if abs(delta) < 0.05:
                continue
            topic_changes.append(
                {
                    "topic": topic,
                    "previous_score": round(previous_topics[topic], 3),
                    "latest_score": round(latest_topics[topic], 3),
                    "delta": round(delta, 3),
                }
            )
        topic_changes.sort(key=lambda row: abs(row["delta"]), reverse=True)

    if direction == "deteriorating" and threshold_met:
        message = (
            f"{company_name} sentiment deteriorated from {first:+.2f} to {last:+.2f} across "
            f"{len(scores)} analyzed calls"
            + (f", including {consecutive} consecutive declines" if sustained else "")
            + "."
        )
    elif direction == "improving" and threshold_met:
        message = (
            f"{company_name} sentiment improved from {first:+.2f} to {last:+.2f} across "
            f"{len(scores)} analyzed calls"
            + (f", including {consecutive} consecutive improvements" if sustained else "")
            + "."
        )
    elif sudden:
        message = (
            f"{company_name} showed a sudden sentiment shift of {largest:+.2f} in the most recent call "
            f"(now {last:+.2f})."
        )
    else:
        message = (
            f"{company_name} sentiment has been broadly stable at {last:+.2f} across "
            f"{len(scores)} analyzed calls."
        )

    return {
        "ticker": company.ticker,
        "company": company.company_name,
        "industry": company.industry,
        "direction": direction,
        "scores": [
            {
                "period": f"{call.fiscal_quarter} {call.fiscal_year}",
                "date": call.earnings_date.isoformat(),
                "score": result.overall_score,
            }
            for call, result, _ in rows
        ],
        "deltas": deltas,
        "slope": slope,
        "total_delta": round(last - first, 4),
        "consecutive": consecutive,
        "threshold_met": threshold_met,
        "sudden_change": sudden,
        "largest_change": largest,
        "message": message,
        "evidence": evidence,
        "topic_changes": topic_changes[:4],
        "latest_call_id": latest_call.id,
        "latest_transcript_id": latest_transcript.id,
        "latest_period": f"{latest_call.fiscal_quarter} {latest_call.fiscal_year}",
        "latest_date": latest_call.earnings_date.isoformat(),
        "latest_score": latest_result.overall_score,
        "calls_analyzed": len(rows),
    }


def drift_all(session: Session, threshold: float = 0.15) -> list[dict]:
    companies = session.scalars(
        select(Company).where(Company.is_benchmark.is_(False)).order_by(Company.ticker)
    ).all()
    results = []
    for company in companies:
        summary = drift_summary(session, company, threshold)
        if summary:
            results.append(summary)
    results.sort(key=lambda r: abs(r["slope"]), reverse=True)
    return results


def company_table(session: Session, threshold: float | None = None) -> list[dict]:
    settings = get_settings(session)
    threshold = settings["drift_threshold"] if threshold is None else threshold
    companies = session.scalars(
        select(Company).where(Company.is_benchmark.is_(False)).order_by(Company.ticker)
    ).all()
    rows = []
    for company in companies:
        history = _history_rows(session, company.id)
        if not history:
            rows.append(
                {
                    "ticker": company.ticker,
                    "company": company.company_name,
                    "industry": company.industry,
                    "earnings_date": None,
                    "period": None,
                    "score": None,
                    "label": "unrated",
                    "confidence": None,
                    "delta": None,
                    "key_finding": "No analyzed transcript yet.",
                    "call_id": None,
                    "transcript_id": None,
                    "is_demo": False,
                    "calls_analyzed": 0,
                }
            )
            continue
        latest_call, latest_result, latest_transcript = history[-1]
        delta = None
        if len(history) >= 2:
            delta = round(latest_result.overall_score - history[-2][1].overall_score, 4)
        try:
            summary = json.loads(latest_result.summary_json or "{}")
        except json.JSONDecodeError:
            summary = {}
        findings = summary.get("findings") or []
        key_finding = findings[0]["description"] if findings else "No material findings extracted."
        rows.append(
            {
                "ticker": company.ticker,
                "company": company.company_name,
                "industry": company.industry,
                "earnings_date": latest_call.earnings_date.isoformat(),
                "period": f"{latest_call.fiscal_quarter} {latest_call.fiscal_year}",
                "score": latest_result.overall_score,
                "label": latest_result.sentiment_label,
                "confidence": latest_result.confidence,
                "delta": delta,
                "delta_flag": "significant" if delta is not None and abs(delta) >= threshold else "normal",
                "key_finding": key_finding,
                "call_id": latest_call.id,
                "transcript_id": latest_transcript.id,
                "is_demo": latest_transcript.source_type == "demo_fixture",
                "calls_analyzed": len(history),
            }
        )
    return rows


def dashboard_metrics(session: Session) -> dict:
    settings = get_settings(session)
    rows = company_table(session, settings["drift_threshold"])
    rated = [r for r in rows if r["score"] is not None]
    companies_tracked = len(rows)
    calls_analyzed = session.scalar(
        select(func.count(EarningsCall.id)).where(EarningsCall.transcript_status == "analyzed")
    ) or 0
    avg = round(sum(r["score"] for r in rated) / len(rated), 4) if rated else None
    positive = sum(1 for r in rated if r["label"] == "positive")
    negative = sum(1 for r in rated if r["label"] == "negative")
    changes = sum(
        1 for r in rated if r["delta"] is not None and abs(r["delta"]) >= settings["drift_threshold"]
    )
    demo_calls = session.scalar(
        select(func.count(Transcript.id)).where(Transcript.source_type == "demo_fixture")
    ) or 0
    latest_date = session.scalar(select(func.max(EarningsCall.earnings_date)))
    return {
        "companies_tracked": companies_tracked,
        "calls_analyzed": calls_analyzed,
        "average_sentiment": avg,
        "positive_pct": round(100 * positive / len(rated), 1) if rated else None,
        "negative_pct": round(100 * negative / len(rated), 1) if rated else None,
        "sentiment_changes": changes,
        "latest_earnings_date": latest_date.isoformat() if isinstance(latest_date, date) else None,
        "demo_calls": demo_calls,
        "rated_companies": len(rated),
        "drift_threshold": settings["drift_threshold"],
    }
