"""Agent state machine and background loop.

States: STOPPED, STARTING, RUNNING, PAUSED, ERROR (persisted, so a backend restart resumes the previous state).
  RUNNING  full cycles every scan interval during market hours; hourly monitoring when the market is shut
  PAUSED   no new positions; exits, stop-losses and take-profits still execute
  ERROR    entered after 3 consecutive failed cycles; behaves like PAUSED until resumed
  STOPPED  nothing runs
Emergency stop: STOPPED + flag, every open order cancelled; cleared only by an explicit start.
One process-wide lock guarantees cycles never overlap.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from datetime import datetime, timedelta

from sqlalchemy import select

from ..db import SessionLocal
from ..fin_models import utcnow
from . import daily_summary, engine, market_scanner as ms, order_executor as ox, portfolio_manager as pm
from .config import agent_row, load
from .models import PaperOrder
from .trade_logger import activity, risk_event

log = logging.getLogger("paper_trading")
cycle_lock = threading.Lock()
MAX_CONSECUTIVE_ERRORS = 3
TICK_SECONDS = 15
CLOSED_MARKET_INTERVAL = timedelta(hours=1)
_resumed_logged = False


class Busy(Exception):
    pass


def status(session) -> dict:
    row = agent_row(session)
    settings = load(session)
    now = utcnow()
    return {"state": row.state, "emergency_stop": row.emergency_stop, "last_cycle_at": row.last_cycle_at.isoformat() + "Z" if row.last_cycle_at else None,
            "last_monitor_at": row.last_monitor_at.isoformat() + "Z" if row.last_monitor_at else None, "last_error": row.last_error,
            "consecutive_errors": row.consecutive_errors, "cycle_running": cycle_lock.locked(),
            "market": ms.market_status(now, settings), "scan_interval_minutes": settings["scan_interval_minutes"]}


def _set_state(session, state: str, message: str, category: str = "agent", level: str = "info") -> None:
    row = agent_row(session)
    row.state, row.updated_at = state, utcnow()
    session.commit()
    acct = pm.active_account(session)
    activity(session, category, message, level=level, account_id=acct.id if acct else None)


def start(session) -> dict:
    row = agent_row(session)
    if row.state in ("RUNNING", "STARTING"):
        return status(session)
    _set_state(session, "STARTING", "Agent starting")
    acct = pm.ensure_account(session)
    engine.ensure_strategies(session)
    row = agent_row(session)
    if row.emergency_stop:
        row.emergency_stop = False
        activity(session, "agent", "Emergency stop cleared by an explicit start", account_id=acct.id)
    row.consecutive_errors, row.last_error, row.last_cycle_at = 0, None, None  # last_cycle_at=None: first cycle runs at the next tick
    session.commit()
    _set_state(session, "RUNNING", f"Agent started (account #{acct.id}, cash ${acct.cash:,.2f})")
    return status(session)


def pause(session) -> dict:
    if agent_row(session).state != "RUNNING":
        raise ValueError("Only a running agent can be paused")
    _set_state(session, "PAUSED", "Agent paused: no new positions; stops, take-profits and exits continue")
    return status(session)


def resume(session) -> dict:
    row = agent_row(session)
    if row.state not in ("PAUSED", "ERROR"):
        raise ValueError("Only a paused or errored agent can be resumed")
    if row.emergency_stop:
        raise ValueError("Emergency stop is active: use Start to clear it")
    row.consecutive_errors = 0
    session.commit()
    _set_state(session, "RUNNING", "Agent resumed")
    return status(session)


def stop(session) -> dict:
    now = utcnow()
    acct = pm.active_account(session)
    if acct:
        for o in ox.open_orders(session, acct, side="BUY"):
            ox.cancel(session, o, "Agent stopped", now)
        session.commit()
    _set_state(session, "STOPPED", "Agent stopped: pending entry orders cancelled; positions and protective orders kept (inactive while stopped)")
    return status(session)


def emergency_stop(session) -> dict:
    now = utcnow()
    row = agent_row(session)
    row.emergency_stop, row.state, row.updated_at = True, "STOPPED", now
    session.commit()
    acct = pm.active_account(session)
    n = 0
    if acct:
        for o in session.scalars(select(PaperOrder).where(PaperOrder.account_id == acct.id, PaperOrder.status.in_(pm.OPEN_STATUSES))).all():
            ox.cancel(session, o, "Emergency stop", now)
            n += 1
        session.commit()
    risk_event(session, "emergency_stop", f"EMERGENCY STOP: agent halted, {n} open orders cancelled, no orders will be submitted until restarted",
               acct.id if acct else None, severity="critical")
    return status(session)


def run_cycle_now(data=None, ai_review=None, now: datetime | None = None, monitor_only: bool = False) -> dict:
    """Run one cycle under the lock (used by the loop and the 'run now' endpoint)."""
    if not cycle_lock.acquire(blocking=False):
        raise Busy("A cycle is already running")
    try:
        with SessionLocal() as session:
            return _run_locked(session, data or ms.LiveData(), ai_review, now or utcnow(), monitor_only)
    finally:
        cycle_lock.release()


def _run_locked(session, data, ai_review, now: datetime, monitor_only: bool) -> dict:
    row = agent_row(session)
    state, emergency = row.state, row.emergency_stop
    try:
        if monitor_only:
            result = engine.run_monitor(session, data, now, state, emergency)
            row = agent_row(session)
            row.last_monitor_at = now
        else:
            result = engine.run_cycle(session, data, now, state, emergency, ai_review)
            row = agent_row(session)
            row.last_cycle_at = row.last_monitor_at = now
        row.consecutive_errors = 0
        session.commit()
        return result
    except Exception as exc:
        session.rollback()
        log.exception("Paper trading cycle failed")
        row = agent_row(session)
        row.consecutive_errors += 1
        row.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        if not monitor_only:
            row.last_cycle_at = now  # wait a full interval before retrying
        session.commit()
        acct = pm.active_account(session)
        activity(session, "error", f"Cycle failed ({row.consecutive_errors}/{MAX_CONSECUTIVE_ERRORS}): {row.last_error}", level="error",
                 account_id=acct.id if acct else None)
        if row.consecutive_errors >= MAX_CONSECUTIVE_ERRORS and row.state == "RUNNING":
            _set_state(session, "ERROR", "Agent entered ERROR state after repeated failures: no new positions until resumed", "error", "error")
        raise


def tick(data=None, ai_review=None, now: datetime | None = None) -> str:
    """Decide what (if anything) is due and run it. Returns what was done."""
    global _resumed_logged
    now = now or utcnow()
    with SessionLocal() as session:
        try:
            daily_summary.send_if_due(session, now)
        except Exception:
            session.rollback()
            log.exception("Paper trading daily summary failed")
        row = agent_row(session)
        if row.state in ("STOPPED", "STARTING"):
            return "idle"
        if not _resumed_logged:
            _resumed_logged = True
            acct = pm.active_account(session)
            activity(session, "agent", f"Agent loop active in state {row.state}", account_id=acct.id if acct else None)
        settings = load(session)
        market = ms.market_status(now, settings)
        interval = timedelta(minutes=settings["scan_interval_minutes"]) if market["open"] else CLOSED_MARKET_INTERVAL
        cycle_due = row.last_cycle_at is None or now - row.last_cycle_at >= interval
        monitor_due = market["open"] and (row.last_monitor_at is None or now - row.last_monitor_at >= timedelta(seconds=settings["monitor_interval_seconds"]))
    if not (cycle_due or monitor_due):
        return "waiting"
    try:
        run_cycle_now(data, ai_review, now, monitor_only=not cycle_due)
    except Busy:
        return "busy"
    except Exception:
        return "error"
    return "cycle" if cycle_due else "monitor"


async def agent_loop() -> None:
    await asyncio.sleep(10)
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            log.exception("Paper trading loop tick failed")
        await asyncio.sleep(TICK_SECONDS)
