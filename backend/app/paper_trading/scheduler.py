"""Agent state machine and background loop.

States: STOPPED, STARTING, RUNNING, PAUSED, ERROR (persisted, so a backend restart resumes the previous state).
  RUNNING  full cycles every scan interval during market hours; hourly monitoring when the market is shut
  PAUSED   no new positions; exits, stop-losses and take-profits still execute
  ERROR    entered after 3 consecutive failed cycles; behaves like PAUSED until resumed
  STOPPED  nothing runs
Emergency stop: STOPPED + flag, every open order cancelled; cleared only by an explicit start.
One process-wide lock guarantees cycles never overlap, across all agents. Each agent (one row in paper_agent_settings)
has its own state, settings and account; agent #1 is the original agent. Aggressive agents run aggressive.py.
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
from .config import AGGRESSIVE_DEFAULTS, agent_row, agents, load
from .models import PaperOrder
from .trade_logger import activity, risk_event

log = logging.getLogger("paper_trading")
_locks: dict[int, threading.Lock] = {}
MAX_CONSECUTIVE_ERRORS = 3
TICK_SECONDS = 15
CLOSED_MARKET_INTERVAL = timedelta(hours=1)
_resumed_logged: set[int] = set()


class Busy(Exception):
    pass


def lock_for(agent_id: int) -> threading.Lock:
    """One lock per agent: agents run side by side, but one agent never runs two cycles at once."""
    return _locks.setdefault(agent_id, threading.Lock())


def _engine(session, agent_id: int):
    if (agent_row(session, agent_id).profile or "standard") == "aggressive":
        from . import aggressive
        return aggressive
    return engine


def status(session, agent_id: int = 1) -> dict:
    row = agent_row(session, agent_id)
    settings = load(session, agent_id)
    now = utcnow()
    return {"agent_id": row.id, "name": row.name, "profile": row.profile or "standard", "state": row.state, "emergency_stop": row.emergency_stop, "last_cycle_at": row.last_cycle_at.isoformat() + "Z" if row.last_cycle_at else None,
            "last_monitor_at": row.last_monitor_at.isoformat() + "Z" if row.last_monitor_at else None, "last_error": row.last_error,
            "consecutive_errors": row.consecutive_errors, "cycle_running": lock_for(agent_id).locked(),
            "market": ms.market_status(now, settings), "scan_interval_minutes": settings["scan_interval_minutes"]}


def _set_state(session, state: str, message: str, category: str = "agent", level: str = "info", agent_id: int = 1) -> None:
    row = agent_row(session, agent_id)
    row.state, row.updated_at = state, utcnow()
    session.commit()
    acct = pm.active_account(session, agent_id)
    activity(session, category, message, level=level, account_id=acct.id if acct else None)


def start(session, agent_id: int = 1) -> dict:
    row = agent_row(session, agent_id)
    if row.state in ("RUNNING", "STARTING"):
        return status(session, agent_id)
    _set_state(session, "STARTING", "Agent starting", agent_id=agent_id)
    acct = pm.ensure_account(session, agent_id)
    engine.ensure_strategies(session)
    row = agent_row(session, agent_id)
    if row.emergency_stop:
        row.emergency_stop = False
        activity(session, "agent", "Emergency stop cleared by an explicit start", account_id=acct.id)
    row.consecutive_errors, row.last_error, row.last_cycle_at = 0, None, None  # last_cycle_at=None: first cycle runs at the next tick
    session.commit()
    _set_state(session, "RUNNING", f"Agent started (account #{acct.id}, cash ${acct.cash:,.2f})", agent_id=agent_id)
    return status(session, agent_id)


def pause(session, agent_id: int = 1) -> dict:
    if agent_row(session, agent_id).state != "RUNNING":
        raise ValueError("Only a running agent can be paused")
    _set_state(session, "PAUSED", "Agent paused: no new positions; stops, take-profits and exits continue", agent_id=agent_id)
    return status(session, agent_id)


def resume(session, agent_id: int = 1) -> dict:
    row = agent_row(session, agent_id)
    if row.state not in ("PAUSED", "ERROR"):
        raise ValueError("Only a paused or errored agent can be resumed")
    if row.emergency_stop:
        raise ValueError("Emergency stop is active: use Start to clear it")
    row.consecutive_errors = 0
    session.commit()
    _set_state(session, "RUNNING", "Agent resumed", agent_id=agent_id)
    return status(session, agent_id)


def stop(session, agent_id: int = 1) -> dict:
    now = utcnow()
    acct = pm.active_account(session, agent_id)
    if acct:
        for o in ox.open_orders(session, acct, side="BUY"):
            ox.cancel(session, o, "Agent stopped", now)
        session.commit()
    _set_state(session, "STOPPED", "Agent stopped: pending entry orders cancelled; positions and protective orders kept (inactive while stopped)",
               agent_id=agent_id)
    return status(session, agent_id)


def emergency_stop(session, agent_id: int = 1) -> dict:
    now = utcnow()
    row = agent_row(session, agent_id)
    row.emergency_stop, row.state, row.updated_at = True, "STOPPED", now
    session.commit()
    acct = pm.active_account(session, agent_id)
    n = 0
    if acct:
        for o in session.scalars(select(PaperOrder).where(PaperOrder.account_id == acct.id, PaperOrder.status.in_(pm.OPEN_STATUSES))).all():
            ox.cancel(session, o, "Emergency stop", now)
            n += 1
        session.commit()
    risk_event(session, "emergency_stop", f"EMERGENCY STOP: agent halted, {n} open orders cancelled, no orders will be submitted until restarted",
               acct.id if acct else None, severity="critical")
    return status(session, agent_id)


def run_cycle_now(data=None, ai_review=None, now: datetime | None = None, monitor_only: bool = False, agent_id: int = 1) -> dict:
    """Run one cycle under the lock (used by the loop and the 'run now' endpoint)."""
    lock = lock_for(agent_id)
    if not lock.acquire(blocking=False):
        raise Busy("A cycle is already running")
    try:
        with SessionLocal() as session:
            return _run_locked(session, data or ms.LiveData(), ai_review, now or utcnow(), monitor_only, agent_id)
    finally:
        lock.release()


def _run_locked(session, data, ai_review, now: datetime, monitor_only: bool, agent_id: int = 1) -> dict:
    row = agent_row(session, agent_id)
    state, emergency = row.state, row.emergency_stop
    eng = _engine(session, agent_id)
    try:
        if monitor_only:
            result = eng.run_monitor(session, data, now, state, emergency, agent_id=agent_id)
            row = agent_row(session, agent_id)
            row.last_monitor_at = now
        else:
            result = eng.run_cycle(session, data, now, state, emergency, ai_review, agent_id=agent_id)
            row = agent_row(session, agent_id)
            row.last_cycle_at = row.last_monitor_at = now
        row.consecutive_errors = 0
        session.commit()
        return result
    except Exception as exc:
        session.rollback()
        log.exception("Paper trading cycle failed (agent #%s)", agent_id)
        row = agent_row(session, agent_id)
        row.consecutive_errors += 1
        row.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        if not monitor_only:
            row.last_cycle_at = now  # wait a full interval before retrying
        session.commit()
        acct = pm.active_account(session, agent_id)
        activity(session, "error", f"Cycle failed ({row.consecutive_errors}/{MAX_CONSECUTIVE_ERRORS}): {row.last_error}", level="error",
                 account_id=acct.id if acct else None)
        if row.consecutive_errors >= MAX_CONSECUTIVE_ERRORS and row.state == "RUNNING":
            _set_state(session, "ERROR", "Agent entered ERROR state after repeated failures: no new positions until resumed", "error", "error",
                       agent_id=agent_id)
        raise


def housekeeping(data=None, now: datetime | None = None) -> list[int]:
    """Shared work (daily summaries, weekly model retraining); returns the agent ids."""
    now = now or utcnow()
    with SessionLocal() as session:
        try:
            daily_summary.send_if_due(session, now)
        except Exception:
            session.rollback()
            log.exception("Paper trading daily summary failed")
        rows = agents(session)
        ids = [a.id for a in rows]
        wants_model = any((a.profile or "standard") == "aggressive" and a.state not in ("STOPPED", "STARTING") for a in rows)
    if wants_model and data is None:
        _retrain_if_stale(now)
    return ids


def tick(data=None, ai_review=None, now: datetime | None = None) -> str:
    """Run whatever is due for every agent, one after another. Returns what agent #1 did. (The loop runs agents in parallel.)"""
    now = now or utcnow()
    results = {aid: tick_agent(aid, data, ai_review, now) for aid in housekeeping(data, now)}
    return results.get(1, "idle")


def _retrain_if_stale(now: datetime) -> None:
    """Weekly retraining of the quant model while an aggressive agent runs (in its own thread, outside the cycle lock)."""
    from ..quant import model
    age = model.age_days(now)
    if model.state["running"] or (age is not None and age < 7):
        return
    if model.state.get("finished_at") and model.state.get("error") and now - datetime.fromisoformat(model.state["finished_at"].rstrip("Z")) < timedelta(hours=6):
        return  # a failed run waits six hours before trying again
    from . import aggressive

    def tickers():
        with SessionLocal() as s2:
            return aggressive.universe(s2, AGGRESSIVE_DEFAULTS)
    model.train_async(ms.LiveData, tickers, utcnow)


def tick_agent(agent_id: int, data=None, ai_review=None, now: datetime | None = None) -> str:
    now = now or utcnow()
    with SessionLocal() as session:
        row = agent_row(session, agent_id)
        if row.state in ("STOPPED", "STARTING"):
            return "idle"
        if agent_id not in _resumed_logged:
            _resumed_logged.add(agent_id)
            acct = pm.active_account(session, agent_id)
            activity(session, "agent", f"Agent loop active in state {row.state}", account_id=acct.id if acct else None)
        settings = load(session, agent_id)
        market = ms.market_status(now, settings)
        interval = timedelta(minutes=settings["scan_interval_minutes"]) if market["open"] else CLOSED_MARKET_INTERVAL
        cycle_due = row.last_cycle_at is None or now - row.last_cycle_at >= interval
        monitor_due = market["open"] and (row.last_monitor_at is None or now - row.last_monitor_at >= timedelta(seconds=settings["monitor_interval_seconds"]))
    if not (cycle_due or monitor_due):
        return "waiting"
    try:
        run_cycle_now(data, ai_review, now, monitor_only=not cycle_due, agent_id=agent_id)
    except Busy:
        return "busy"
    except Exception:
        return "error"
    return "cycle" if cycle_due else "monitor"


def _safe_tick(agent_id: int) -> str:
    try:
        return tick_agent(agent_id)
    except Exception:
        log.exception("Paper trading tick failed (agent #%s)", agent_id)
        return "error"


async def agent_loop() -> None:
    """Every agent on its own timer: a slow cycle in one agent never delays another agent's stop checks."""
    await asyncio.sleep(10)
    running: dict[int, asyncio.Task] = {}
    while True:
        try:
            for aid in await asyncio.to_thread(housekeeping):
                task = running.get(aid)
                if task is None or task.done():
                    running[aid] = asyncio.create_task(asyncio.to_thread(_safe_tick, aid))
        except Exception:
            log.exception("Paper trading loop tick failed")
        await asyncio.sleep(TICK_SECONDS)
