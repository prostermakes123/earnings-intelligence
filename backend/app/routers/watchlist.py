from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analytics import company_table
from ..db import get_db
from ..models import Company, WatchlistItem
from ..pipeline import get_local_user

router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


class WatchRequest(BaseModel):
    ticker: str


@router.get("")
def list_watchlist(session: Session = Depends(get_db)):
    user = get_local_user(session)
    items = session.scalars(
        select(WatchlistItem).where(WatchlistItem.user_id == user.id).order_by(WatchlistItem.created_at)
    ).all()
    rows = {row["ticker"]: row for row in company_table(session)}
    return {
        "watchlist": [
            {
                "company_id": item.company_id,
                "ticker": item.company.ticker,
                "company_name": item.company.company_name,
                "industry": item.company.industry,
                "added_at": item.created_at.isoformat() if item.created_at else None,
                **{k: v for k, v in rows.get(item.company.ticker, {}).items() if k not in {"ticker", "company"}},
            }
            for item in items
        ]
    }


@router.post("")
def add_watchlist(payload: WatchRequest, session: Session = Depends(get_db)):
    user = get_local_user(session)
    company = session.scalar(select(Company).where(Company.ticker == payload.ticker.upper()))
    if company is None:
        raise HTTPException(status_code=404, detail="Company is not tracked")
    exists = session.scalar(
        select(WatchlistItem).where(
            WatchlistItem.user_id == user.id, WatchlistItem.company_id == company.id
        )
    )
    if exists:
        return {"added": False, "ticker": company.ticker}
    session.add(WatchlistItem(user_id=user.id, company_id=company.id))
    session.commit()
    return {"added": True, "ticker": company.ticker}


@router.delete("/{company_id}")
def remove_watchlist(company_id: int, session: Session = Depends(get_db)):
    user = get_local_user(session)
    item = session.scalar(
        select(WatchlistItem).where(
            WatchlistItem.user_id == user.id, WatchlistItem.company_id == company_id
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Watchlist entry not found")
    session.delete(item)
    session.commit()
    return {"removed": company_id}
