from __future__ import annotations

import json
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analytics import company_history, dashboard_metrics, drift_all, drift_summary, get_settings
from ..db import get_db
from ..models import Company, SentimentResult, Transcript
from ..services import result_payload

router = APIRouter(prefix="/api/sentiment", tags=["sentiment"])


@router.get("/overview")
def overview(session: Session = Depends(get_db)):
    settings = get_settings(session)
    drift = drift_all(session, settings["drift_threshold"])
    return {
        "metrics": dashboard_metrics(session),
        "drift": drift,
        "significant_changes": sum(1 for d in drift if d["threshold_met"]),
    }


@router.get("/trends")
def trends(
    tickers: str | None = Query(default=None, description="Comma separated tickers"),
    mode: str = Query(default="company", pattern="^(company|average|transcript)$"),
    transcript_id: int | None = Query(default=None),
    session: Session = Depends(get_db),
):
    if mode == "transcript":
        if not transcript_id:
            raise HTTPException(status_code=400, detail="transcript_id is required for transcript mode")
        transcript = session.get(Transcript, transcript_id)
        if transcript is None:
            raise HTTPException(status_code=404, detail="Transcript not found")
        payload = result_payload(session, transcript)
        return {
            "mode": mode,
            "ticker": payload["company"]["ticker"],
            "period": payload["call"]["period"],
            "timeline": payload["timeline"],
            "segments": [
                {
                    "ordinal": s["ordinal"],
                    "score": s["score"],
                    "label": s["label"],
                    "section": s["section"],
                    "speaker": s["speaker"],
                }
                for s in payload["segments"]
            ],
        }

    wanted = [t.strip().upper() for t in (tickers or "").split(",") if t.strip()]
    stmt = select(Company).where(Company.is_benchmark.is_(False)).order_by(Company.ticker)
    if wanted:
        stmt = stmt.where(Company.ticker.in_(wanted))
    companies = session.scalars(stmt).all()

    series = []
    for company in companies:
        history = company_history(session, company.id)
        if not history:
            continue
        series.append(
            {
                "ticker": company.ticker,
                "company_name": company.company_name,
                "points": [
                    {
                        "date": row["earnings_date"],
                        "period": row["period"],
                        "score": row["score"],
                        "label": row["label"],
                        "confidence": row["confidence"],
                        "transcript_id": row["transcript_id"],
                    }
                    for row in history
                ],
            }
        )

    average = []
    if mode == "average":
        buckets: dict[str, list[float]] = defaultdict(list)
        dates: dict[str, str] = {}
        for item in series:
            for point in item["points"]:
                buckets[point["period"]].append(point["score"])
                dates[point["period"]] = point["date"]
        for period, values in buckets.items():
            average.append(
                {
                    "period": period,
                    "date": dates[period],
                    "score": round(sum(values) / len(values), 4),
                    "n": len(values),
                }
            )
        average.sort(key=lambda row: row["date"])

    return {"mode": mode, "series": series, "average": average}


@router.get("/drift")
def drift(
    threshold: float | None = Query(default=None, ge=0.01, le=1.0),
    session: Session = Depends(get_db),
):
    settings = get_settings(session)
    value = threshold if threshold is not None else float(settings["drift_threshold"])
    rows = drift_all(session, value)
    return {
        "threshold": value,
        "drift": rows,
        "alerts": [row for row in rows if row["threshold_met"]],
    }


@router.get("/compare")
def compare(
    left: int = Query(..., description="Company id or ticker"),
    right: int = Query(..., description="Company id or ticker"),
    session: Session = Depends(get_db),
):
    from ..models import Company as CompanyModel

    def resolve(value: int):
        company = session.get(CompanyModel, value)
        if company is None:
            raise HTTPException(status_code=404, detail=f"Company {value} not found")
        return company

    a, b = resolve(left), resolve(right)
    return {
        "left": {
            "ticker": a.ticker,
            "company_name": a.company_name,
            "history": company_history(session, a.id),
            "drift": drift_summary(session, a),
        },
        "right": {
            "ticker": b.ticker,
            "company_name": b.company_name,
            "history": company_history(session, b.id),
            "drift": drift_summary(session, b),
        },
    }


@router.get("/topics")
def topics(session: Session = Depends(get_db)):
    companies = session.scalars(select(Company).where(Company.is_benchmark.is_(False))).all()
    aggregate: dict[str, dict] = {}
    for company in companies:
        history = company_history(session, company.id)
        if not history:
            continue
        transcript = session.get(Transcript, history[-1]["transcript_id"])
        if not transcript or not transcript.result:
            continue
        try:
            topic_rows = json.loads(transcript.result.topics_json or "[]")
        except json.JSONDecodeError:
            continue
        for row in topic_rows:
            entry = aggregate.setdefault(
                row["topic"],
                {"topic": row["topic"], "weighted": 0.0, "count": 0, "companies": 0},
            )
            entry["weighted"] += row["score"] * row["count"]
            entry["count"] += row["count"]
            entry["companies"] += 1
    result = []
    for entry in aggregate.values():
        score = entry["weighted"] / entry["count"] if entry["count"] else 0.0
        result.append(
            {
                "topic": entry["topic"],
                "score": round(score, 3),
                "segments": entry["count"],
                "companies": entry["companies"],
            }
        )
    result.sort(key=lambda row: row["segments"], reverse=True)
    return {"topics": result}
