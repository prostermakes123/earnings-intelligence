from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analytics import get_settings
from ..db import get_db
from ..deps import rate_limit
from ..market.event_study import (
    WINDOWS,
    _base_index,
    _series,
    compute_call_event_studies,
    recompute_all_event_studies,
    run_backtest,
)
from ..models import BacktestRun, Company, EarningsCall, EventStudy, StockPrice, Transcript

router = APIRouter(prefix="/api", tags=["backtesting"])


class BacktestRequest(BaseModel):
    window: int = Field(default=5, ge=1, le=60)
    min_samples: int = Field(default=5, ge=2, le=100)
    cost_bps: float = Field(default=5.0, ge=0, le=200)


def _run_payload(run: BacktestRun) -> dict:
    return {
        "id": run.id,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "params": json.loads(run.params_json or "{}"),
        "results": json.loads(run.results_json or "{}"),
    }


@router.post("/backtest/run", dependencies=[Depends(rate_limit("backtest", limit=10, window_seconds=60))])
def create_backtest(payload: BacktestRequest, session: Session = Depends(get_db)):
    results = run_backtest(
        session, window=payload.window, min_samples=payload.min_samples, cost_bps=payload.cost_bps
    )
    run = BacktestRun(
        params_json=json.dumps(results["params"]),
        results_json=json.dumps(
            {key: value for key, value in results.items() if key != "params"}
        ),
    )
    session.add(run)
    session.commit()
    return {"id": run.id, "created_at": run.created_at.isoformat(), **results}


@router.get("/backtest/results")
def backtest_results(session: Session = Depends(get_db)):
    runs = session.scalars(select(BacktestRun).order_by(BacktestRun.created_at.desc())).all()
    return {
        "latest": _run_payload(runs[0]) if runs else None,
        "history": [
            {
                "id": run.id,
                "created_at": run.created_at.isoformat() if run.created_at else None,
                "params": json.loads(run.params_json or "{}"),
            }
            for run in runs[:20]
        ],
    }


@router.get("/backtest/{run_id}")
def get_backtest(run_id: int, session: Session = Depends(get_db)):
    run = session.get(BacktestRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Backtest run not found")
    return _run_payload(run)


@router.get("/event-study/{ticker}")
def company_event_study(
    ticker: str,
    window: int | None = Query(default=None),
    session: Session = Depends(get_db),
):
    company = session.scalar(select(Company).where(Company.ticker == ticker.upper()))
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    stmt = (
        select(EventStudy, EarningsCall)
        .join(EarningsCall, EarningsCall.id == EventStudy.earnings_call_id)
        .where(EarningsCall.company_id == company.id)
        .order_by(EarningsCall.earnings_date)
    )
    if window:
        stmt = stmt.where(EventStudy.event_window == window)
    rows = session.execute(stmt).all()

    windows = sorted({row[0].event_window for row in rows}) or WINDOWS
    transcript_ids = dict(
        session.execute(
            select(EarningsCall.id, Transcript.id).where(EarningsCall.company_id == company.id)
        ).all()
    )
    by_window = {}
    for size in windows:
        values = [row[0].return_percentage for row in rows if row[0].event_window == size]
        bench = [
            row[0].benchmark_return
            for row in rows
            if row[0].event_window == size and row[0].benchmark_return is not None
        ]
        abnormal = [
            row[0].abnormal_return
            for row in rows
            if row[0].event_window == size and row[0].abnormal_return is not None
        ]
        by_window[size] = {
            "n": len(values),
            "average_return": round(sum(values) / len(values), 3) if values else None,
            "average_benchmark": round(sum(bench) / len(bench), 3) if bench else None,
            "average_abnormal": round(sum(abnormal) / len(abnormal), 3) if abnormal else None,
            "win_rate": round(sum(1 for v in values if v > 0) / len(values), 3) if values else None,
        }

    series = _series(session, company.id)
    events = []
    for row, call in rows:
        idx = _base_index(series, call.earnings_date)
        base_close = end_close = None
        volume_change = None
        if idx is not None and idx + row.event_window < len(series):
            base_close = series[idx][1]
            end_close = series[idx + row.event_window][1]
            base_volume = session.execute(
                select(StockPrice.volume)
                .where(StockPrice.company_id == company.id, StockPrice.trading_date == series[idx][0])
            ).scalar()
            prior = session.execute(
                select(StockPrice.volume)
                .where(StockPrice.company_id == company.id, StockPrice.trading_date < series[idx][0])
                .order_by(StockPrice.trading_date.desc())
                .limit(20)
            ).scalars().all()
            if base_volume and prior:
                avg = sum(prior) / len(prior)
                if avg:
                    volume_change = round((base_volume / avg - 1.0) * 100.0, 2)
        events.append(
            {
                "call_id": call.id,
                "transcript_id": transcript_ids.get(call.id),
                "period": f"{call.fiscal_quarter} {call.fiscal_year}",
                "earnings_date": call.earnings_date.isoformat(),
                "window": row.event_window,
                "return_pct": row.return_percentage,
                "benchmark_return": row.benchmark_return,
                "abnormal_return": row.abnormal_return,
                "base_close": base_close,
                "end_close": end_close,
                "price_change": round(end_close - base_close, 4) if base_close is not None and end_close is not None else None,
                "volume_change_pct": volume_change,
            }
        )

    return {
        "ticker": company.ticker,
        "company_name": company.company_name,
        "windows": by_window,
        "events": events,
    }


@router.post("/event-study/recompute")
def recompute(session: Session = Depends(get_db)):
    settings = get_settings(session)
    count = recompute_all_event_studies(session)
    return {"computed_rows": count, "windows": settings["event_windows"]}


@router.post("/event-study/{call_id}/compute")
def compute_single(call_id: int, session: Session = Depends(get_db)):
    call = session.get(EarningsCall, call_id)
    if call is None:
        raise HTTPException(status_code=404, detail="Earnings call not found")
    return {"rows": compute_call_event_studies(session, call)}
