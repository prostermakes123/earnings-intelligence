"""AI Paper Trading Agent API. Simulation only: no endpoint can reach a broker or move real money."""
from __future__ import annotations

import csv
import io
import json
import threading
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..fin_models import utcnow
from ..paper_trading import config as cfg
from ..paper_trading import aggressive, engine, performance_analyzer, scheduler
from ..paper_trading import market_scanner as ms
from ..paper_trading import portfolio_manager as pm
from ..paper_trading.models import (PaperAccount, PaperAgentLog, PaperOrder, PaperRiskEvent,
                                    PaperStrategyPerformance, PaperTrade, PaperTradeDecision)
from ..paper_trading.signal_generator import STRATEGIES
from ..paper_trading.trade_logger import CATEGORIES, activity

router = APIRouter(tags=["paper trading"])  # mounted twice in main.py: agent #1, and /a/{agent_id}
evaluation_state = {"running": False, "started_at": None, "finished_at": None, "error": None}
SIM_LABEL = "Simulated paper trading. No real orders, no real money."


def f(x):
    return float(x) if x is not None else None


def ts(x):
    return x.isoformat() + "Z" if x else None


def agent_dep(request: Request, session: Session = Depends(get_db)) -> int:
    """The agent a request is for: /api/paper-trading/a/{agent_id}/..., or agent #1 without the prefix."""
    raw = request.path_params.get("agent_id", "1")
    try:
        aid = int(raw)
        cfg.agent_row(session, aid)
    except (ValueError, cfg.UnknownAgent):
        raise HTTPException(404, f"No paper agent {raw}")
    return aid


def _account(session: Session, account_id: int | None, agent: int = 1) -> PaperAccount:
    if account_id is None:
        return pm.ensure_account(session, agent)
    acct = session.get(PaperAccount, account_id)
    if acct is None or acct.agent_id != agent:
        raise HTTPException(404, "Account not found for this agent")
    return acct


def _account_ids(session: Session, agent: int) -> list[int]:
    return list(session.scalars(select(PaperAccount.id).where(PaperAccount.agent_id == agent)).all())


# ------------------------------------------------------------------ account and state

@router.get("/account")
def account(account_id: int | None = None, agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    acct = _account(session, account_id, agent)
    settings = cfg.load(session, agent)
    v = pm.valuation(session, acct)
    today = ms.session_date(utcnow())
    start = pm.day_start_equity(session, acct, today)
    session.commit()
    rows = pm.positions(session, acct)
    sectors: dict[str, float] = {}
    for p in rows:
        sectors[p.sector] = sectors.get(p.sector, 0.0) + float(p.quantity * (p.last_price or p.avg_price))
    equity = float(v["equity"])
    weights = sorted((float(p.quantity * (p.last_price or p.avg_price)) / equity for p in rows), reverse=True) if equity else []
    return {
        "label": SIM_LABEL, "id": acct.id, "name": acct.name, "status": acct.status, "currency": acct.currency,
        "created_at": ts(acct.created_at), "archived_at": ts(acct.archived_at),
        "starting_balance": f(acct.starting_balance), "cash": f(acct.cash), "positions_value": f(v["positions_value"]),
        "invested_cost": f(v["invested_cost"]), "equity": equity, "unrealized_pl": f(v["unrealized_pl"]), "realized_pl": f(acct.realized_pl),
        "fees_paid": f(acct.fees_paid), "total_return": equity / float(acct.starting_balance) - 1,
        "day_start_equity": f(start), "daily_pl": equity - float(start), "daily_return": equity / float(start) - 1 if start else None,
        "buying_power": f(acct.cash), "deployable_under_limits": max(0.0, min(float(acct.cash), equity * settings["max_invested_pct"] - float(v["positions_value"]))),
        "open_positions": len(rows), "priced": v["priced"],
        "entries_blocked_today": acct.entries_blocked_date == today,
        "sector_exposure": [{"sector": k, "value": val, "weight": val / equity if equity else None} for k, val in sorted(sectors.items(), key=lambda kv: -kv[1])],
        "concentration": {"largest": weights[0] if weights else None, "top3": sum(weights[:3]) if weights else None,
                          "invested": float(v["positions_value"]) / equity if equity else None},
        "reconciliation": pm.reconcile(session, acct), "agent": scheduler.status(session, agent),
        "fixed": cfg.PROFILES[cfg.profile_of(session, agent)]["fixed"],
        "options_premium": sum(float(p.cost_basis) for p in rows if p.asset_type == "option"),
    }


@router.get("/accounts")
def accounts(agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    pm.ensure_account(session, agent)
    rows = session.scalars(select(PaperAccount).where(PaperAccount.agent_id == agent).order_by(PaperAccount.id.desc())).all()
    return {"accounts": [{"id": a.id, "status": a.status, "starting_balance": f(a.starting_balance), "cash": f(a.cash), "realized_pl": f(a.realized_pl),
                          "created_at": ts(a.created_at), "archived_at": ts(a.archived_at),
                          "trades": session.query(PaperTrade).filter(PaperTrade.account_id == a.id).count()} for a in rows]}


@router.get("/positions")
def positions(account_id: int | None = None, agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    acct = _account(session, account_id, agent)
    equity = float(pm.valuation(session, acct)["equity"])
    out = []
    for p in pm.positions(session, acct):
        price = p.last_price or p.avg_price
        value = float(p.quantity * price)
        out.append({"ticker": p.ticker, "name": p.name, "sector": p.sector, "quantity": f(p.quantity), "avg_price": f(p.avg_price),
                    "current_price": f(p.last_price), "price_as_of": ts(p.last_price_at), "market_value": value, "cost_basis": f(p.cost_basis),
                    "unrealized_pl": value - float(p.cost_basis), "return_pct": value / float(p.cost_basis) - 1 if p.cost_basis else None,
                    "weight": value / equity if equity else None, "stop_price": f(p.stop_price), "take_profit_price": f(p.take_profit_price),
                    "strategy": p.strategy, "entry_date": ts(p.opened_at), "entry_decision_id": p.entry_decision_id,
                    "asset_type": p.asset_type or "stock", "underlying": p.underlying, "option_right": p.option_right, "strike": f(p.strike),
                    "expiry": p.expiry.isoformat() if p.expiry else None,
                    "contracts": int(p.quantity) // 100 if p.asset_type == "option" else None})
    return {"positions": out, "label": SIM_LABEL}


@router.get("/orders")
def orders(status: str | None = None, ticker: str | None = None, limit: int = 200, account_id: int | None = None,
           agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    acct = _account(session, account_id, agent)
    stmt = select(PaperOrder).where(PaperOrder.account_id == acct.id)
    if status == "open":
        stmt = stmt.where(PaperOrder.status.in_(pm.OPEN_STATUSES))
    elif status:
        stmt = stmt.where(PaperOrder.status == status.upper())
    if ticker:
        stmt = stmt.where(PaperOrder.ticker == ticker.upper())
    rows = session.scalars(stmt.order_by(PaperOrder.id.desc()).limit(min(limit, 2000))).all()
    return {"orders": [{"id": o.id, "ticker": o.ticker, "side": o.side, "order_type": o.order_type, "time_in_force": o.time_in_force,
                        "quantity": f(o.quantity), "filled_quantity": f(o.filled_quantity), "limit_price": f(o.limit_price), "stop_price": f(o.stop_price),
                        "avg_fill_price": f(o.avg_fill_price), "status": o.status, "reject_reason": o.reject_reason, "strategy": o.strategy,
                        "reason": o.reason, "decision_id": o.decision_id, "created_at": ts(o.created_at), "updated_at": ts(o.updated_at)} for o in rows]}


# ------------------------------------------------------------------ history

def _trade_rows(session: Session, acct: PaperAccount, ticker, side, strategy, start, end, result, status, limit) -> list[dict]:
    stmt = select(PaperTrade).where(PaperTrade.account_id == acct.id)
    if ticker:
        stmt = stmt.where(PaperTrade.ticker == ticker.upper())
    if side:
        stmt = stmt.where(PaperTrade.side == side.upper())
    if strategy:
        stmt = stmt.where(PaperTrade.strategy == strategy)
    if start:
        stmt = stmt.where(PaperTrade.executed_at >= datetime.combine(start, datetime.min.time()))
    if end:
        stmt = stmt.where(PaperTrade.executed_at < datetime.combine(end + timedelta(days=1), datetime.min.time()))
    if result == "profit":
        stmt = stmt.where(PaperTrade.realized_pl > 0)
    elif result == "loss":
        stmt = stmt.where(PaperTrade.realized_pl < 0)
    if status:
        stmt = stmt.where(PaperTrade.status == status.upper())
    rows = session.scalars(stmt.order_by(PaperTrade.id.desc()).limit(min(limit, 20000))).all()
    order_status = {o.id: o.status for o in session.scalars(select(PaperOrder).where(PaperOrder.id.in_({t.order_id for t in rows}))).all()} if rows else {}
    return [{"trade_id": t.id, "ticker": t.ticker, "company": t.name, "side": t.side, "order_type": t.order_type, "quantity": f(t.quantity),
             "price": f(t.price), "reference_price": f(t.reference_price), "total_value": f(t.gross_value), "fees": f(t.fees),
             "slippage": f(t.slippage_cost), "realized_pl": f(t.realized_pl), "strategy": t.strategy, "entry_at": ts(t.entry_at), "exit_at": ts(t.exit_at),
             "executed_at": ts(t.executed_at), "reasoning": t.reasoning, "market_conditions": json.loads(t.market_conditions_json or "{}"),
             "fill_status": t.status, "order_id": t.order_id, "order_status": order_status.get(t.order_id), "decision_id": t.decision_id,
             "price_label": "simulated fill"} for t in rows]


@router.get("/trades")
def trades(ticker: str | None = None, side: str | None = None, strategy: str | None = None, start: date | None = None, end: date | None = None,
           result: str | None = None, status: str | None = None, limit: int = 500, format: str = "json", account_id: int | None = None,
           agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    acct = _account(session, account_id, agent)
    rows = _trade_rows(session, acct, ticker, side, strategy, start, end, result, status, limit)
    if format != "csv":
        return {"trades": rows, "label": SIM_LABEL}
    cols = ["trade_id", "executed_at", "ticker", "company", "side", "order_type", "quantity", "price", "reference_price", "total_value", "fees",
            "slippage", "realized_pl", "strategy", "entry_at", "exit_at", "order_status", "reasoning", "market_regime"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow([*(r[c] for c in cols[:-1]), (r["market_conditions"] or {}).get("state", "")])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="paper-trades-account-{acct.id}.csv"'})


@router.get("/decisions")
def decisions(ticker: str | None = None, action: str | None = None, outcome: str | None = None, strategy: str | None = None,
              limit: int = 200, offset: int = 0, account_id: int | None = None, agent: int = Depends(agent_dep),
              session: Session = Depends(get_db)):
    acct = _account(session, account_id, agent)
    stmt = select(PaperTradeDecision).where(PaperTradeDecision.account_id == acct.id)
    if ticker:
        stmt = stmt.where(PaperTradeDecision.ticker == ticker.upper())
    if action:
        stmt = stmt.where(PaperTradeDecision.action == action.upper())
    if outcome:
        stmt = stmt.where(PaperTradeDecision.outcome == outcome)
    if strategy:
        stmt = stmt.where(PaperTradeDecision.strategy == strategy)
    rows = session.scalars(stmt.order_by(PaperTradeDecision.id.desc()).offset(max(0, offset)).limit(min(limit, 1000))).all()
    return {"decisions": [{"id": d.id, "cycle_id": d.cycle_id, "ts": ts(d.ts), "ticker": d.ticker, "action": d.action, "outcome": d.outcome,
                           "strategy": d.strategy, "signal_strength": d.signal_strength, "price": f(d.price), "proposed_quantity": f(d.proposed_quantity),
                           "proposed_value": f(d.proposed_value), "indicators": json.loads(d.indicators_json), "fundamentals": json.loads(d.fundamentals_json),
                           "news": json.loads(d.news_json), "ai": json.loads(d.ai_json), "risk_checks": json.loads(d.risk_json),
                           "market": json.loads(d.market_json), "rationale": d.rationale, "exit_conditions": d.exit_conditions,
                           "rejection_reason": d.rejection_reason} for d in rows]}


@router.get("/activity")
def activity_log(category: str | None = None, after_id: int | None = None, limit: int = 200, agent: int = Depends(agent_dep),
                 session: Session = Depends(get_db)):
    ids = _account_ids(session, agent)
    mine = PaperAgentLog.account_id.in_(ids)
    stmt = select(PaperAgentLog).where(or_(mine, PaperAgentLog.account_id.is_(None)) if agent == 1 else mine)
    if category:
        stmt = stmt.where(PaperAgentLog.category == category)
    if after_id:
        stmt = stmt.where(PaperAgentLog.id > after_id)
    rows = session.scalars(stmt.order_by(PaperAgentLog.id.desc()).limit(min(limit, 2000))).all()
    return {"events": [{"id": r.id, "ts": ts(r.ts), "category": r.category, "level": r.level, "ticker": r.ticker, "message": r.message,
                        "account_id": r.account_id, "data": json.loads(r.data_json or "{}")} for r in rows], "categories": CATEGORIES}


@router.get("/risk-events")
def risk_events(limit: int = 200, agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    ids = _account_ids(session, agent)
    mine = PaperRiskEvent.account_id.in_(ids)
    stmt = select(PaperRiskEvent).where(or_(mine, PaperRiskEvent.account_id.is_(None)) if agent == 1 else mine)
    rows = session.scalars(stmt.order_by(PaperRiskEvent.id.desc()).limit(min(limit, 2000))).all()
    return {"events": [{"id": r.id, "ts": ts(r.ts), "kind": r.kind, "severity": r.severity, "ticker": r.ticker, "message": r.message,
                        "account_id": r.account_id} for r in rows]}


@router.get("/performance")
def performance(account_id: int | None = None, agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    acct = _account(session, account_id, agent)
    plays = aggressive.PLAY_NAMES if cfg.profile_of(session, agent) == "aggressive" else None
    return {**performance_analyzer.compute(session, acct, ms.LiveData(), plays=plays), "label": SIM_LABEL}


# ------------------------------------------------------------------ control

def _control(fn, session: Session, agent: int = 1):
    try:
        return fn(session, agent)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.post("/start")
def start(agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    return _control(scheduler.start, session, agent)


@router.post("/pause")
def pause(agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    return _control(scheduler.pause, session, agent)


@router.post("/resume")
def resume(agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    return _control(scheduler.resume, session, agent)


@router.post("/stop")
def stop(agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    return _control(scheduler.stop, session, agent)


@router.post("/emergency-stop")
def emergency_stop(agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    return _control(scheduler.emergency_stop, session, agent)


class ResetBody(BaseModel):
    confirm: str


@router.post("/reset")
def reset(body: ResetBody, agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    if body.confirm != "RESET":
        raise HTTPException(422, 'Type RESET to confirm. The current account and its history are archived, not deleted.')
    if cfg.agent_row(session, agent).state not in ("STOPPED",):
        raise HTTPException(409, "Stop the agent before resetting the account")
    if scheduler.lock_for(agent).locked():
        raise HTTPException(409, "A cycle is running; try again in a moment")
    new, old = pm.reset_account(session, utcnow(), agent)
    return {"archived_account_id": old.id if old else None, "new_account_id": new.id, "cash": f(new.cash)}


@router.post("/cycle")
def run_cycle(agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    """Run one full cycle now (normally the scheduler does this)."""
    if cfg.agent_row(session, agent).state == "STOPPED":
        raise HTTPException(409, "Start the agent first")
    session.close()
    try:
        return scheduler.run_cycle_now(agent_id=agent)
    except scheduler.Busy as exc:
        raise HTTPException(409, str(exc))
    except Exception as exc:
        raise HTTPException(500, f"Cycle failed: {exc}")


# ------------------------------------------------------------------ settings and strategies

@router.get("/settings")
def get_settings(agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    sch = cfg.PROFILES[cfg.profile_of(session, agent)]
    return {"settings": cfg.load(session, agent), "fixed": sch["fixed"], "defaults": sch["defaults"], "profile": cfg.profile_of(session, agent),
            "ranges": {k: {"min": v[1], "max": v[2]} for k, v in sch["numeric"].items()},
            "starting_balance": f(pm.ensure_account(session, agent).starting_balance)}


@router.post("/settings")
def post_settings(changes: dict = Body(...), agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    try:
        merged = cfg.save(session, changes, agent)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    acct = pm.active_account(session, agent)
    activity(session, "agent", f"Settings changed: {', '.join(f'{k}={v}' for k, v in changes.items())}", account_id=acct.id if acct else None)
    return {"settings": merged}


@router.get("/strategies")
def strategies(session: Session = Depends(get_db)):
    rows = engine.ensure_strategies(session)
    history = session.scalars(select(PaperStrategyPerformance).order_by(PaperStrategyPerformance.id.desc()).limit(100)).all()
    return {"strategies": [{"key": k, "name": r.name, "description": r.description, "enabled": r.enabled, "weight": r.weight,
                            "params": engine.params(r), "default_params": STRATEGIES[k].params, "backtestable": STRATEGIES[k].backtestable,
                            "weight_updated_at": ts(r.weight_updated_at)} for k, r in rows.items()],
            "evaluations": [{"id": h.id, "ts": ts(h.ts), "strategy": h.strategy, "source": h.source, "trades": h.trades, "win_rate": h.win_rate,
                             "profit_factor": h.profit_factor, "expectancy": h.expectancy, "weight_before": h.weight_before,
                             "weight_after": h.weight_after, "note": h.note, "details": json.loads(h.details_json or "{}")} for h in history],
            "evaluation_state": evaluation_state,
            "weight_policy": f"Weights rank competing signals. They change by at most {engine.WEIGHT_STEP} per week, only after "
                             f"{engine.MIN_TRADES_FOR_WEIGHT_CHANGE}+ closed trades, and stay within [{engine.WEIGHT_MIN}, {engine.WEIGHT_MAX}]."}


def _run_evaluation() -> None:
    try:
        with SessionLocal() as session:
            engine.evaluate_historical(session, ms.LiveData(), utcnow())
        evaluation_state["error"] = None
    except Exception as exc:
        evaluation_state["error"] = str(exc)
    finally:
        evaluation_state["running"], evaluation_state["finished_at"] = False, utcnow().isoformat() + "Z"


@router.post("/strategies/evaluate")
def evaluate_strategies():
    if not evaluation_state["running"]:
        evaluation_state.update(running=True, started_at=utcnow().isoformat() + "Z", error=None)
        threading.Thread(target=_run_evaluation, daemon=True).start()
    return evaluation_state


class StrategyBody(BaseModel):
    enabled: bool | None = None
    params: dict | None = None


@router.post("/strategies/{key}")
def update_strategy(key: str, body: StrategyBody, session: Session = Depends(get_db)):
    rows = engine.ensure_strategies(session)
    if key not in rows:
        raise HTTPException(404, "Unknown strategy")
    row = rows[key]
    if body.params is not None:
        defaults = STRATEGIES[key].params
        clean = {}
        for k, v in body.params.items():
            if k not in defaults:
                raise HTTPException(422, f"Unknown parameter {k} for {key}")
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 or v > 10_000:
                raise HTTPException(422, f"{k} must be a positive number")
            clean[k] = type(defaults[k])(v)
        row.params_json = json.dumps(clean)
    if body.enabled is not None:
        row.enabled = body.enabled
    row.updated_at = utcnow()
    session.commit()
    acct = pm.active_account(session)
    activity(session, "agent", f"Strategy {row.name} updated: enabled={row.enabled}, params={engine.params(row)}", account_id=acct.id if acct else None)
    return {"key": key, "enabled": row.enabled, "params": engine.params(row)}


# ------------------------------------------------------------------ agents

class NewAgentBody(BaseModel):
    name: str
    profile: str = "standard"
    starting_balance: float = 100_000


@router.get("/agents")
def list_agents(session: Session = Depends(get_db)):
    out = []
    for row in cfg.agents(session):
        acct = pm.ensure_account(session, row.id)
        v = pm.valuation(session, acct)
        out.append({"id": row.id, "name": row.name, "profile": row.profile or "standard", "state": row.state, "emergency_stop": row.emergency_stop,
                    "account_id": acct.id, "equity": f(v["equity"]), "starting_balance": f(acct.starting_balance),
                    "total_return": float(v["equity"]) / float(acct.starting_balance) - 1, "positions": v["positions"],
                    "last_cycle_at": ts(row.last_cycle_at)})
    return {"agents": out, "profiles": {k: v["label"] for k, v in cfg.PROFILES.items()}, "label": SIM_LABEL}


@router.get("/compare")
def compare_agents(session: Session = Depends(get_db)):
    """Every agent side by side: return curves since each one started, plus the S&P 500 over the same span."""
    data, out = ms.LiveData(), []
    for row in cfg.agents(session):
        acct = pm.active_account(session, row.id)
        if acct is None:
            continue
        p = performance_analyzer.compute(session, acct, data)
        spy = next((b for b in p["benchmarks"] if b["symbol"] == "SPY"), None)
        start = p["starting_balance"]
        out.append({"id": row.id, "name": row.name, "profile": row.profile or "standard", "state": row.state, "since": p["since"],
                    "equity": p["equity"], "total_return": p["total_return"], "max_drawdown": p["max_drawdown"], "sharpe": p["sharpe"],
                    "win_rate": p["trading"].get("win_rate"), "profit_factor": p["trading"].get("profit_factor"),
                    "closed_trades": p["trading"]["closed_trades"], "fills": p["trading"]["fills"],
                    "spy_return": spy.get("total_return") if spy else None,
                    "curve": [{"date": d["date"], "ret": d["equity"] / start - 1} for d in p["equity_curve"]],
                    "spy_curve": [{"date": d["date"], "ret": d["value"] / start - 1} for d in (spy or {}).get("curve", [])]})
    return {"agents": out, "label": SIM_LABEL}


@router.post("/agents")
def create_agent(body: NewAgentBody, session: Session = Depends(get_db)):
    if not 1_000 <= body.starting_balance <= 10_000_000:
        raise HTTPException(422, "Starting balance must be between $1,000 and $10,000,000 (virtual money)")
    try:
        row = cfg.create_agent(session, body.name, body.profile)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    acct = pm.ensure_account(session, row.id, pm.D(round(body.starting_balance, 2)), row.name)
    activity(session, "agent", f"Agent #{row.id} '{row.name}' created ({cfg.PROFILES[row.profile]['label']}), stopped until started", account_id=acct.id)
    return {"id": row.id, "name": row.name, "profile": row.profile, "account_id": acct.id, "cash": f(acct.cash)}


# ------------------------------------------------------------------ the quant model (aggressive agents)

def _train_now():
    from ..quant import model
    def tickers():
        with SessionLocal() as s2:
            return aggressive.universe(s2, cfg.AGGRESSIVE_DEFAULTS)
    return model.train_async(ms.LiveData, tickers, utcnow)


@router.get("/quant")
def quant_state(agent: int = Depends(agent_dep), session: Session = Depends(get_db)):
    from ..quant import model
    scan = aggressive.last_scan.get(agent)
    from ..quant import tracking
    return {"report": model.report(), "training": model.state, "scan": scan and {**scan, "signals": scan["signals"][:40]},
            "live": tracking.stats(session, {**cfg.AGGRESSIVE_DEFAULTS, **cfg.load(session, agent)}),
            "profile": cfg.profile_of(session, agent), "label": SIM_LABEL}


@router.post("/quant/train")
def quant_train():
    return _train_now()
