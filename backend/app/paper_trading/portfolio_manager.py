"""Paper account accounting. Cash account, long only. All money in Decimal.

Invariants (checked by reconcile()):
  cash = starting_balance + sum(SELL gross - fees) - sum(BUY gross + fees)
  realized_pl = sum(SELL realized_pl)
  position quantity per ticker = sum(BUY qty) - sum(SELL qty)
"""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import STARTING_BALANCE
from .models import PaperAccount, PaperAccountSnapshot, PaperOrder, PaperPosition, PaperTrade
from .trade_logger import activity

CENT4, CENT2, P6, Q8 = Decimal("0.0001"), Decimal("0.01"), Decimal("0.000001"), Decimal("0.00000001")
OPEN_STATUSES = ("PENDING", "PARTIALLY_FILLED")


class InsufficientCash(Exception):
    pass


class InsufficientShares(Exception):
    pass


def D(x) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x))


def money(x) -> Decimal:
    return D(x).quantize(CENT4)


def price6(x) -> Decimal:
    return D(x).quantize(P6)


def shares(x, fractional: bool) -> Decimal:
    return D(x).quantize(Q8 if fractional else Decimal(1), rounding=ROUND_DOWN)


# ------------------------------------------------------------------ account lifecycle

def active_account(session: Session, agent_id: int = 1) -> PaperAccount | None:
    return session.scalar(select(PaperAccount).where(PaperAccount.status == "active", PaperAccount.agent_id == agent_id)
                          .order_by(PaperAccount.id.desc()))


def ensure_account(session: Session, agent_id: int = 1, starting_balance: Decimal | None = None, name: str | None = None) -> PaperAccount:
    """Create the agent's virtual account once ($100,000 unless chosen at creation). Restarts reuse the stored account;
    nothing resets it automatically."""
    acct = active_account(session, agent_id)
    if acct is None:
        start = D(starting_balance) if starting_balance else STARTING_BALANCE
        acct = PaperAccount(agent_id=agent_id, starting_balance=start, cash=start, realized_pl=Decimal(0), fees_paid=Decimal(0),
                            **({"name": name} if name else {}))
        session.add(acct)
        session.commit()
        activity(session, "agent", f"Paper trading account #{acct.id} created for agent #{agent_id} with ${acct.starting_balance:,.2f} virtual cash",
                 account_id=acct.id)
    return acct


def reset_account(session: Session, now: datetime, agent_id: int = 1) -> tuple[PaperAccount, PaperAccount | None]:
    """Archive the agent's active account with all its history, then open a fresh one with the same starting balance."""
    old = active_account(session, agent_id)
    if old is not None:
        for order in session.scalars(select(PaperOrder).where(PaperOrder.account_id == old.id, PaperOrder.status.in_(OPEN_STATUSES))).all():
            order.status, order.reject_reason, order.updated_at = "CANCELLED", "Account archived by reset", now
        old.status, old.archived_at = "archived", now
        session.commit()
        activity(session, "agent", f"Account #{old.id} archived (positions frozen, history kept)", account_id=old.id)
    return ensure_account(session, agent_id, old.starting_balance if old else None, old.name if old else None), old


# ------------------------------------------------------------------ fills

def apply_fill(session: Session, acct: PaperAccount, order: PaperOrder, qty: Decimal, price: Decimal, reference: Decimal,
               fees: Decimal, now: datetime, name: str = "", sector: str = "Unknown", reasoning: str = "",
               market: dict | None = None) -> PaperTrade:
    """Book one fill against cash and positions. Does not commit: the caller commits with the order update."""
    qty, price, fees = D(qty), price6(price), D(fees).quantize(CENT2)
    if qty <= 0:
        raise ValueError("Fill quantity must be positive")
    gross = money(qty * price)
    pos = session.scalar(select(PaperPosition).where(PaperPosition.account_id == acct.id, PaperPosition.ticker == order.ticker))
    trade = PaperTrade(account_id=acct.id, order_id=order.id, ticker=order.ticker, name=name, side=order.side, order_type=order.order_type,
                       quantity=qty, price=price, reference_price=price6(reference), gross_value=gross, fees=fees,
                       slippage_cost=money(abs(price - D(reference)) * qty), strategy=order.strategy, executed_at=now,
                       reasoning=reasoning or order.reason, market_conditions_json=json.dumps(market or {}, default=str),
                       decision_id=order.decision_id, status="FILLED")
    if order.side == "BUY":
        total = gross + fees
        if total > acct.cash:
            raise InsufficientCash(f"Fill needs ${total:,.2f} but only ${acct.cash:,.2f} cash is available")
        acct.cash = money(acct.cash - total)
        if pos is None:
            bracket = json.loads(order.bracket_json or "{}")
            pos = PaperPosition(account_id=acct.id, ticker=order.ticker, name=name, sector=sector, quantity=Decimal(0), avg_price=Decimal(0),
                                cost_basis=Decimal(0), strategy=order.strategy, opened_at=now, entry_decision_id=order.decision_id,
                                stop_price=price6(bracket["stop"]) if bracket.get("stop") else None,
                                take_profit_price=price6(bracket["take_profit"]) if bracket.get("take_profit") else None)
            if bracket.get("asset_type") == "option":  # quantity is in units: 100 units = 1 contract, price = premium per share
                pos.asset_type, pos.underlying, pos.option_right = "option", bracket["underlying"], bracket["right"]
                pos.strike, pos.expiry = price6(bracket["strike"]), date.fromisoformat(bracket["expiry"])
            session.add(pos)
        pos.quantity = pos.quantity + qty
        pos.cost_basis = money(pos.cost_basis + total)
        pos.avg_price = price6(pos.cost_basis / pos.quantity)
        pos.last_price, pos.last_price_at = price, now
        trade.entry_at = pos.opened_at
    else:
        if pos is None or pos.quantity < qty:
            raise InsufficientShares(f"Cannot sell {qty} {order.ticker}: holding {pos.quantity if pos else 0}")
        proceeds = gross - fees
        basis_out = money(pos.cost_basis * qty / pos.quantity)
        realized = money(proceeds - basis_out)
        acct.cash = money(acct.cash + proceeds)
        acct.realized_pl = money(acct.realized_pl + realized)
        trade.realized_pl, trade.entry_at, trade.exit_at = realized, pos.opened_at, now
        pos.quantity = pos.quantity - qty
        pos.cost_basis = money(pos.cost_basis - basis_out)
        pos.last_price, pos.last_price_at = price, now
        if pos.quantity == 0:
            for other in session.scalars(select(PaperOrder).where(PaperOrder.account_id == acct.id, PaperOrder.ticker == order.ticker,
                                                                  PaperOrder.side == "SELL", PaperOrder.id != order.id,
                                                                  PaperOrder.status.in_(OPEN_STATUSES))).all():
                other.status, other.reject_reason, other.updated_at = "CANCELLED", "Position closed", now
            session.delete(pos)
    acct.fees_paid = money(acct.fees_paid + fees)
    session.add(trade)
    session.flush()
    return trade


# ------------------------------------------------------------------ state

def positions(session: Session, acct: PaperAccount) -> list[PaperPosition]:
    return session.scalars(select(PaperPosition).where(PaperPosition.account_id == acct.id).order_by(PaperPosition.ticker)).all()


def valuation(session: Session, acct: PaperAccount) -> dict:
    rows = positions(session, acct)
    value = sum((money(p.quantity * (p.last_price or p.avg_price)) for p in rows), Decimal(0))
    cost = sum((p.cost_basis for p in rows), Decimal(0))
    equity = acct.cash + value
    return {"cash": acct.cash, "positions_value": value, "invested_cost": cost, "equity": equity, "unrealized_pl": value - cost,
            "priced": all(p.last_price is not None for p in rows), "positions": len(rows)}


def day_start_equity(session: Session, acct: PaperAccount, session_date: date) -> Decimal:
    """Equity at the end of the previous session (last snapshot before today), else the starting balance."""
    if acct.day_start_date == session_date and acct.day_start_equity is not None:
        return acct.day_start_equity
    prev = session.scalar(select(PaperAccountSnapshot.equity).where(PaperAccountSnapshot.account_id == acct.id,
                                                                    PaperAccountSnapshot.session_date < session_date)
                          .order_by(PaperAccountSnapshot.ts.desc()))
    acct.day_start_date, acct.day_start_equity = session_date, prev if prev is not None else acct.starting_balance
    return acct.day_start_equity


def snapshot(session: Session, acct: PaperAccount, now: datetime, session_date: date) -> PaperAccountSnapshot:
    v = valuation(session, acct)
    row = PaperAccountSnapshot(account_id=acct.id, ts=now, session_date=session_date, cash=acct.cash,
                               positions_value=v["positions_value"], equity=v["equity"], priced=v["priced"])
    session.add(row)
    return row


def reconcile(session: Session, acct: PaperAccount) -> dict:
    def total(side, col):
        return session.scalar(select(func.coalesce(func.sum(col), 0)).where(PaperTrade.account_id == acct.id, PaperTrade.side == side))
    buys, buy_fees = D(total("BUY", PaperTrade.gross_value)), D(total("BUY", PaperTrade.fees))
    sells, sell_fees = D(total("SELL", PaperTrade.gross_value)), D(total("SELL", PaperTrade.fees))
    expected_cash = money(acct.starting_balance + sells - sell_fees - buys - buy_fees)
    realized = D(total("SELL", PaperTrade.realized_pl))
    held = {p.ticker: p.quantity for p in positions(session, acct)}
    net: dict[str, Decimal] = {}
    for t in session.scalars(select(PaperTrade).where(PaperTrade.account_id == acct.id)).all():
        net[t.ticker] = net.get(t.ticker, Decimal(0)) + (t.quantity if t.side == "BUY" else -t.quantity)
    qty_mismatch = {k: {"trades": str(v), "position": str(held.get(k, 0))} for k, v in net.items() if v != held.get(k, Decimal(0))}
    qty_mismatch.update({k: {"trades": "0", "position": str(v)} for k, v in held.items() if k not in net})
    ok = abs(expected_cash - acct.cash) < CENT2 and abs(money(realized) - acct.realized_pl) < CENT2 and not qty_mismatch
    return {"ok": ok, "cash": str(acct.cash), "expected_cash": str(expected_cash), "realized_pl": str(acct.realized_pl),
            "expected_realized_pl": str(money(realized)), "quantity_mismatches": qty_mismatch}
