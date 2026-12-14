from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..deps import rate_limit
from ..market.predictor import run_predictor
from ..market.provider import ProviderError, fetch_daily

router = APIRouter(prefix="/api", tags=["predictor"])


class PredictorRequest(BaseModel):
    ticker: str = Field(pattern=r"^[A-Za-z0-9^][A-Za-z0-9.\-=]{0,11}$")  # goes into a Yahoo URL path
    period: str = Field(default="5y", pattern=r"^(2y|5y|10y)$")
    cost_bps: float = Field(default=5.0, ge=0, le=100)


# Sync def: FastAPI runs it in a worker thread, so the HTTP fetch and model fitting don't block the loop.
@router.post("/predictor/run", dependencies=[Depends(rate_limit("predictor", limit=10, window_seconds=60))])
def predictor_run(payload: PredictorRequest):
    ticker = payload.ticker.upper()
    try:
        rows = fetch_daily(ticker, payload.period)
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    try:
        result = run_predictor(rows, payload.cost_bps)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ticker": ticker, "period": payload.period, **result}
