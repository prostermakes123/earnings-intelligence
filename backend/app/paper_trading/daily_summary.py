"""End-of-day summary: one Notification (plus an email when SMTP is configured) per trading session, 15 minutes after the close.
The Notification row doubles as the "already sent" marker, so restarts never send twice."""
from __future__ import annotations

import logging
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import or_, select

from ..fin_models import utcnow
from ..models import Notification
from ..pipeline import get_local_user
from . import market_scanner as ms, portfolio_manager as pm
from .config import agent_row, agents
from .models import PaperRiskEvent, PaperTrade, PaperTradeDecision
from .trade_logger import activity

log = logging.getLogger("paper_trading")
DELAY_AFTER_CLOSE = timedelta(minutes=15)


def _utc_bounds(day: date) -> tuple[datetime, datetime]:
    """The US/Eastern calendar day as naive-UTC [start, end)."""
    to_utc = lambda d: datetime.combine(d, time(0), ms.ET).astimezone(timezone.utc).replace(tzinfo=None)  # noqa: E731
    return to_utc(day), to_utc(day + timedelta(days=1))


def _kind(day: date, agent_id: int = 1) -> str:
    return f"paper_daily_summary:{day.isoformat()}" + (f":a{agent_id}" if agent_id != 1 else "")


def build(session, acct, day: date, agent_id: int = 1, name: str = "") -> dict:
    start, end = _utc_bounds(day)
    fills = session.scalars(select(PaperTrade).where(PaperTrade.account_id == acct.id, PaperTrade.executed_at >= start,
                                                     PaperTrade.executed_at < end).order_by(PaperTrade.executed_at)).all()
    decisions = session.scalars(select(PaperTradeDecision).where(PaperTradeDecision.account_id == acct.id, PaperTradeDecision.ts >= start,
                                                                 PaperTradeDecision.ts < end)).all()
    mine = PaperRiskEvent.account_id == acct.id
    if agent_id == 1:  # agent #1 also owns the older events recorded without an account
        mine = or_(mine, PaperRiskEvent.account_id.is_(None))
    risks = session.scalars(select(PaperRiskEvent).where(mine, PaperRiskEvent.ts >= start, PaperRiskEvent.ts < end).order_by(PaperRiskEvent.ts)).all()
    v = pm.valuation(session, acct)
    equity, day_start = float(v["equity"]), float(pm.day_start_equity(session, acct, day))
    day_pl = equity - day_start
    realized = sum(float(t.realized_pl or 0) for t in fills if t.side == "SELL")
    rejected = [d for d in decisions if d.outcome == "rejected"]
    # first clause of each reason, so "Stale price: 3960 minutes..." groups with other stale-price rejections
    reasons = Counter((d.rejection_reason or "unspecified").split(";")[0].split(":")[0].strip() for d in rejected)

    label = f"{name} " if agent_id != 1 and name else ""
    lines = [f"Paper trading summary for {label}{day.isoformat()} (simulated: no real orders, no real money)", "",
             f"Equity ${equity:,.2f}  |  day P/L {'+' if day_pl >= 0 else '-'}${abs(day_pl):,.2f} ({day_pl / day_start:+.2%})"
             f"  |  total return {equity / float(acct.starting_balance) - 1:+.2%}",
             f"Cash ${float(acct.cash):,.2f}  |  open positions {len(pm.positions(session, acct))}  |  agent {agent_row(session, agent_id).state}", ""]
    if fills:
        lines.append(f"Fills ({len(fills)}), realized P/L today ${realized:,.2f}:")
        for t in fills:
            pl = f", P/L ${float(t.realized_pl):,.2f}" if t.side == "SELL" and t.realized_pl is not None else ""
            lines.append(f"  {t.side} {float(t.quantity):g} {t.ticker} @ ${float(t.price):,.2f} ({t.order_type}, {t.strategy or 'n/a'}){pl}")
    else:
        lines.append("No fills today.")
    lines += ["", f"Decisions: {len(decisions)} evaluated, {sum(d.outcome == 'submitted' for d in decisions)} submitted, {len(rejected)} rejected."]
    lines += [f"  {n} x {r}" for r, n in reasons.most_common(5)]
    if risks:
        lines += ["", f"Risk events ({len(risks)}):"] + [f"  [{r.severity}] {r.message}" for r in risks[:10]]
    headline = (f"Paper trading {label}{day.isoformat()}: {len(fills)} fill{'s' if len(fills) != 1 else ''}, day P/L "
                f"{'+' if day_pl >= 0 else '-'}${abs(day_pl):,.2f}, equity ${equity:,.2f}" + (f", {len(risks)} risk event(s)" if risks else ""))
    return {"subject": headline, "text": "\n".join(lines), "fills": len(fills), "decisions": len(decisions), "risk_events": len(risks),
            "severity": "warning" if any(r.severity in ("critical", "warning") for r in risks) else "info"}


def send_if_due(session, now: datetime | None = None, email: bool = True) -> dict | None:
    """Create today's summary for each agent once the session has closed. Returns the first summary created, if any."""
    now = now or utcnow()
    market = ms.market_status(now)
    if market.get("reason") != "After the close" or now.replace(tzinfo=timezone.utc) < datetime.fromisoformat(market["closes_at"]) + DELAY_AFTER_CLOSE:
        return None
    day = date.fromisoformat(market["session_date"])
    first = None
    for agent in agents(session):
        made = _send_one(session, agent, day, email)
        first = first or made
    return first


def _send_one(session, agent, day: date, email: bool) -> dict | None:
    kind = _kind(day, agent.id)
    if session.scalar(select(Notification.id).where(Notification.notification_type == kind)):
        return None
    acct = pm.active_account(session, agent.id)
    if acct is None:
        return None
    summary = build(session, acct, day, agent.id, agent.name)
    if agent.state == "STOPPED" and not summary["fills"] and not summary["risk_events"]:
        return None  # agent idle all day: nothing worth reporting
    session.add(Notification(user_id=get_local_user(session).id, notification_type=kind, severity=summary["severity"],
                             message=summary["subject"], link="/paper/history"))
    session.commit()
    activity(session, "performance", f"Daily summary created: {summary['subject']}", account_id=acct.id)
    if email:
        from ..routers.automation import email_configured, send_email  # lazy: avoid importing the router at module load
        if email_configured():
            try:
                send_email(f"Finance Intelligence: {summary['subject']}", summary["text"])
            except Exception as exc:
                activity(session, "error", f"Daily summary email failed: {exc}", level="warning", account_id=acct.id)
    return summary
