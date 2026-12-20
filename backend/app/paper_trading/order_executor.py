"""Simulated order execution. Nothing here can reach a broker: fills are computed from quotes and written to the database.

Fill model (all prices labelled as simulated fills):
  half spread  = half_spread_bps x clip(sqrt($1bn / average dollar volume), 1, 10)   wider for less liquid names
  impact       = daily volatility (bps) x sqrt(order shares / average daily shares)   square-root market impact
  BUY  market  = quote x (1 + half spread) x (1 + slippage_bps + impact)
  SELL market  = quote x (1 - half spread) x (1 - slippage_bps - impact)
  limit BUY fills only if the simulated ask <= limit (price capped at the limit); take-profit SELL only if bid >= limit;
  stop SELL triggers when the bid <= stop and then fills like a market order (gaps fill below the stop).
  Per check, at most max_participation x average daily volume fills; the rest stays open (PARTIALLY_FILLED).
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import portfolio_manager as pm
from .market_scanner import quote_problem
from .models import PaperAccount, PaperOrder, PaperPosition
from .trade_logger import activity

OPEN = pm.OPEN_STATUSES


def simulate_fill(*, side: str, order_type: str, remaining: float, reference: float, adv_shares: float | None, adv_dollars: float | None,
                  daily_vol: float | None, settings: dict, limit: float | None = None, stop: float | None = None, fractional: bool = False) -> dict:
    """Pure fill simulation. Returns {filled: bool, quantity, price, fees, reason}."""
    hs = settings["half_spread_bps"] * min(10.0, max(1.0, math.sqrt(1e9 / adv_dollars))) if adv_dollars else settings["half_spread_bps"] * 10
    bid, ask = reference * (1 - hs / 1e4), reference * (1 + hs / 1e4)
    if order_type == "limit" and side == "BUY" and ask > limit:
        return {"filled": False, "reason": f"Limit {limit:.4f} below simulated ask {ask:.4f}"}
    if order_type == "take_profit" and bid < limit:
        return {"filled": False, "reason": f"Bid {bid:.4f} below take-profit {limit:.4f}"}
    if order_type == "stop" and bid > stop:
        return {"filled": False, "reason": f"Bid {bid:.4f} above stop {stop:.4f}"}
    qty = remaining
    if adv_shares:
        qty = min(remaining, settings["max_participation"] * adv_shares)
    qty = math.floor(qty * 1e8) / 1e8 if fractional else math.floor(qty)
    if qty <= 0:
        return {"filled": False, "reason": "Liquidity cap allows no shares this check"}
    vol_bps = (daily_vol if daily_vol and math.isfinite(daily_vol) and daily_vol > 0 else 0.02) * 1e4
    impact = vol_bps * math.sqrt(qty / adv_shares) if adv_shares else 0.0
    slip = (settings["slippage_bps"] + impact) / 1e4
    if side == "BUY":
        price = ask * (1 + slip)
        if order_type == "limit":
            price = min(price, limit)
    else:
        price = bid * (1 - slip)
        if order_type == "take_profit":
            price = max(price, limit)
    per_share, minimum = settings["commission_per_share"], settings["commission_min"]
    fees = max(minimum, per_share * qty) if (per_share or minimum) else 0.0
    return {"filled": True, "quantity": qty, "price": price, "fees": round(fees, 2), "half_spread_bps": round(hs, 3),
            "slippage_bps": round(slip * 1e4, 3), "reason": "Simulated fill"}


def submit(session: Session, acct: PaperAccount, *, key: str, ticker: str, side: str, order_type: str, quantity: float, session_date: date,
           now: datetime, strategy: str = "", reason: str = "", decision_id: int | None = None, limit: float | None = None,
           stop: float | None = None, tif: str = "day", bracket: dict | None = None, position_id: int | None = None) -> PaperOrder | None:
    """Insert an order. The unique idempotency key makes a repeated cycle unable to place the same order twice."""
    order = PaperOrder(account_id=acct.id, idempotency_key=key, ticker=ticker, side=side, order_type=order_type, time_in_force=tif,
                       quantity=Decimal(str(quantity)), filled_quantity=Decimal(0), limit_price=pm.price6(limit) if limit else None,
                       stop_price=pm.price6(stop) if stop else None, status="PENDING", strategy=strategy, reason=reason, decision_id=decision_id,
                       position_id=position_id, bracket_json=json.dumps(bracket or {}), session_date=session_date, created_at=now, updated_at=now)
    session.add(order)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        activity(session, "order", f"Duplicate {side} {order_type} order prevented (idempotency key {key})", ticker, "warning", acct.id)
        return None
    label = f"{side} {order_type} {quantity:g} {ticker}" + (f" limit {limit:.2f}" if limit else "") + (f" stop {stop:.2f}" if stop else "")
    activity(session, "order", f"Order #{order.id} submitted: {label}", ticker, account_id=acct.id, data={"order_id": order.id, "reason": reason})
    return order


def cancel(session: Session, order: PaperOrder, reason: str, now: datetime, status: str = "CANCELLED") -> None:
    order.status, order.reject_reason, order.updated_at = status, reason, now


def open_orders(session: Session, acct: PaperAccount, ticker: str | None = None, side: str | None = None) -> list[PaperOrder]:
    stmt = select(PaperOrder).where(PaperOrder.account_id == acct.id, PaperOrder.status.in_(OPEN))
    if ticker:
        stmt = stmt.where(PaperOrder.ticker == ticker)
    if side:
        stmt = stmt.where(PaperOrder.side == side)
    return session.scalars(stmt.order_by(PaperOrder.id)).all()


def expire_day_orders(session: Session, acct: PaperAccount, today: date, now: datetime) -> int:
    n = 0
    for o in open_orders(session, acct):
        if o.time_in_force == "day" and o.session_date < today:
            cancel(session, o, f"Day order expired unfilled at the {o.session_date} close", now, "EXPIRED")
            activity(session, "order", f"Order #{o.id} expired ({o.filled_quantity:g} of {o.quantity:g} filled)", o.ticker, account_id=acct.id, commit=False)
            n += 1
    session.commit()
    return n


def protective_keys(acct: PaperAccount, pos: PaperPosition) -> tuple[str, str]:
    base = f"{acct.id}:{pos.ticker}:{pos.opened_at.isoformat()}"
    return base + ":stop", base + ":take_profit"


def sync_protective_orders(session: Session, acct: PaperAccount, ticker: str, today: date, now: datetime) -> None:
    """Keep one GTC stop-loss and one take-profit order sized to the open position."""
    pos = session.scalar(select(PaperPosition).where(PaperPosition.account_id == acct.id, PaperPosition.ticker == ticker))
    if pos is None:
        return
    stop_key, tp_key = protective_keys(acct, pos)
    existing = {o.idempotency_key: o for o in session.scalars(select(PaperOrder).where(PaperOrder.idempotency_key.in_([stop_key, tp_key]))).all()}
    for key, kind, level in ((stop_key, "stop", pos.stop_price), (tp_key, "take_profit", pos.take_profit_price)):
        if level is None:
            continue
        o = existing.get(key)
        if o is None:
            submit(session, acct, key=key, ticker=ticker, side="SELL", order_type=kind, quantity=float(pos.quantity), session_date=today, now=now,
                   strategy=pos.strategy, reason=f"Protective {kind.replace('_', '-')} for the {pos.strategy} position", tif="gtc",
                   stop=float(level) if kind == "stop" else None, limit=float(level) if kind == "take_profit" else None, position_id=pos.id)
        elif o.status in OPEN and o.quantity - o.filled_quantity != pos.quantity:
            o.quantity, o.updated_at = o.filled_quantity + pos.quantity, now
    session.commit()


def execute(session: Session, acct: PaperAccount, order: PaperOrder, quote: dict | None, liquidity: dict, settings: dict, now: datetime,
            today: date, market_open: bool, name: str = "", sector: str = "Unknown", market: dict | None = None) -> str:
    """Try to (partially) fill one open order. Returns a short status string. Commits on success."""
    if order.status not in OPEN:
        return order.status
    if not market_open:
        return "market closed"
    problem = quote_problem(quote, now, settings["stale_price_minutes"])
    if problem:
        return f"not executed: {problem}"
    remaining = float(order.quantity - order.filled_quantity)
    sim = simulate_fill(side=order.side, order_type=order.order_type, remaining=remaining, reference=float(quote["price"]),
                        adv_shares=liquidity.get("avg_volume"), adv_dollars=liquidity.get("avg_dollar_volume"), daily_vol=liquidity.get("volatility"),
                        settings=settings, limit=float(order.limit_price) if order.limit_price else None,
                        stop=float(order.stop_price) if order.stop_price else None, fractional=settings.get("fractional_shares", False))
    if not sim["filled"]:
        return sim["reason"]
    if order.side == "SELL":
        pos = session.scalar(select(PaperPosition).where(PaperPosition.account_id == acct.id, PaperPosition.ticker == order.ticker))
        held = float(pos.quantity) if pos else 0.0
        sim["quantity"] = min(sim["quantity"], held)
        if sim["quantity"] <= 0:
            cancel(session, order, "No shares held", now)
            session.commit()
            return "cancelled: no shares held"
    qty = Decimal(str(sim["quantity"]))
    try:
        trade = pm.apply_fill(session, acct, order, qty, Decimal(str(sim["price"])), Decimal(str(quote["price"])), Decimal(str(sim["fees"])),
                              now, name=name, sector=sector, market=market)
    except pm.InsufficientCash as exc:
        session.rollback()
        cancel(session, order, str(exc), now, "REJECTED")
        activity(session, "order", f"Order #{order.id} rejected: {exc}", order.ticker, "warning", acct.id)
        return "rejected"
    except pm.InsufficientShares as exc:
        session.rollback()
        cancel(session, order, str(exc), now, "REJECTED")
        activity(session, "order", f"Order #{order.id} rejected: {exc}", order.ticker, "warning", acct.id)
        return "rejected"
    filled_before = order.filled_quantity
    order.filled_quantity = filled_before + qty
    order.avg_fill_price = pm.price6((Decimal(order.avg_fill_price or 0) * filled_before + trade.price * qty) / order.filled_quantity)
    order.status = "FILLED" if order.filled_quantity >= order.quantity else "PARTIALLY_FILLED"
    order.updated_at = now
    session.commit()
    pnl = f"; realized P/L ${trade.realized_pl:,.2f}" if trade.realized_pl is not None else ""
    activity(session, "fill", f"Simulated fill: {order.side} {qty:g} {order.ticker} @ {trade.price:.4f} (quote {trade.reference_price:.4f}, "
             f"spread+slippage ${trade.slippage_cost:,.2f}, fees ${trade.fees:,.2f}){pnl} [{order.status}]",
             order.ticker, account_id=acct.id, data={"trade_id": trade.id, "order_id": order.id, **{k: sim[k] for k in ("half_spread_bps", "slippage_bps")}})
    if order.order_type == "stop":
        activity(session, "exit", f"Stop-loss triggered at {order.stop_price:.2f}", order.ticker, "warning", acct.id)
    elif order.order_type == "take_profit":
        activity(session, "exit", f"Take-profit reached at {order.limit_price:.2f}", order.ticker, account_id=acct.id)
    sync_protective_orders(session, acct, order.ticker, today, now)
    return order.status
