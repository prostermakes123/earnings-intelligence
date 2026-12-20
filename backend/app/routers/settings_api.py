from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..analytics import get_settings, set_setting
from ..config import BENCHMARK_SYMBOL, DEFAULT_SETTINGS, MARKET_PROVIDER
from ..db import get_db
from ..deps import rate_limit
from ..market.event_study import recompute_all_event_studies
from ..market.provider import refresh_all_prices
from ..models import Company, EarningsCall, StockPrice, Transcript
from ..nlp.engine import engine_status
from ..seed import clear_demo_data, seed_demo_calls, seed_notifications

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/settings", tags=["settings"])


def _meta(session: Session) -> dict:
    last_price = session.scalar(select(func.max(StockPrice.trading_date)))
    return {
        "market_provider": MARKET_PROVIDER,
        "benchmark": BENCHMARK_SYMBOL,
        "demo_calls": session.scalar(
            select(func.count(Transcript.id)).where(Transcript.source_type == "demo_fixture")
        ) or 0,
        "transcripts": session.scalar(select(func.count(Transcript.id))) or 0,
        "earnings_calls": session.scalar(select(func.count(EarningsCall.id))) or 0,
        "companies": session.scalar(
            select(func.count(Company.id)).where(Company.is_benchmark.is_(False))
        ) or 0,
        "last_price_date": last_price.isoformat() if last_price else None,
        "engines": engine_status(),
    }


@router.get("")
def read_settings(session: Session = Depends(get_db)):
    return {"settings": get_settings(session), "meta": _meta(session)}


def _validate(key: str, value: Any):
    if key == "drift_threshold":
        value = float(value)
        if not 0.01 <= value <= 1.0:
            raise ValueError("drift_threshold must be between 0.01 and 1.0")
    elif key == "event_windows":
        value = sorted({int(v) for v in value})
        if not value or any(v < 1 or v > 60 for v in value):
            raise ValueError("event_windows must contain integers between 1 and 60")
    elif key == "transaction_cost_bps":
        value = float(value)
        if not 0 <= value <= 200:
            raise ValueError("transaction_cost_bps must be between 0 and 200")
    elif key == "min_backtest_samples":
        value = int(value)
        if not 2 <= value <= 100:
            raise ValueError("min_backtest_samples must be between 2 and 100")
    elif key in ("earnings_cap_floor_billion", "upcoming_cap_floor_billion"):
        value = float(value)
        if not 1 <= value <= 10000:
            raise ValueError(f"{key} must be between 1 and 10000 (USD billions)")
    elif key.startswith("notify_on_"):
        value = bool(value)
    elif key == "default_model":
        value = str(value)
        if value not in {"lexicon", "finbert"}:
            raise ValueError("default_model must be lexicon or finbert")
    return value


@router.put("")
def update_settings(payload: dict[str, Any], session: Session = Depends(get_db)):
    unknown = set(payload) - set(DEFAULT_SETTINGS)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown settings: {', '.join(sorted(unknown))}")
    for key, value in payload.items():
        try:
            set_setting(session, key, _validate(key, value))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"settings": get_settings(session), "meta": _meta(session)}


@router.post("/refresh-prices", dependencies=[Depends(rate_limit("prices", limit=3, window_seconds=120))])
def refresh_prices(session: Session = Depends(get_db)):
    summary = refresh_all_prices(session, period="2y")
    rows = recompute_all_event_studies(session)
    return {"prices": summary, "event_study_rows": rows, "meta": _meta(session)}


@router.post("/clear-demo")
def clear_demo(session: Session = Depends(get_db)):
    removed = clear_demo_data(session)
    return {**removed, "meta": _meta(session)}


@router.post("/reseed-demo")
def reseed_demo(session: Session = Depends(get_db)):
    created = seed_demo_calls(session)
    rows = recompute_all_event_studies(session)
    seed_notifications(session)
    return {"demo_calls_created": created, "event_study_rows": rows, "meta": _meta(session)}
