"""The trading cycle. Quantitative signals propose, the AI analyst reviews, the deterministic risk manager decides.

Database note: provider calls are made only when the session has no pending writes (everything is committed before
fetching), so SQLite never holds a write lock while waiting on the network.
"""
from __future__ import annotations

import json
import math
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import ai_analyst
from . import market_scanner as ms
from . import order_executor as ox
from . import portfolio_manager as pm
from .config import load
from .models import PaperAccount, PaperAgentSettings, PaperPosition, PaperStrategy, PaperStrategyPerformance, PaperTrade, PaperTradeDecision
from .risk_manager import daily_loss, daily_loss_breached, evaluate_entry
from .signal_generator import STRATEGIES, compute, snapshot
from .trade_logger import activity, risk_event

BENCH = "SPY"
MIN_TRADES_FOR_WEIGHT_CHANGE = 30
WEIGHT_STEP, WEIGHT_MIN, WEIGHT_MAX = 0.1, 0.5, 1.5


def ensure_strategies(session: Session) -> dict[str, PaperStrategy]:
    rows = {r.key: r for r in session.scalars(select(PaperStrategy)).all()}
    for key, s in STRATEGIES.items():
        if key not in rows:
            rows[key] = PaperStrategy(key=key, name=s.name, description=s.description, enabled=True, weight=1.0, params_json="{}")
            session.add(rows[key])
    session.commit()
    return rows


def params(row: PaperStrategy) -> dict:
    return {**STRATEGIES[row.key].params, **json.loads(row.params_json or "{}")}


def liquidity(data, ticker: str) -> dict:
    try:
        ind = compute(data.get_bars(ticker, "1y"))
    except Exception:
        return {}
    i = len(ind["close"]) - 1
    if i < 21:
        return {}
    val = lambda k: float(ind[k][i]) if math.isfinite(ind[k][i]) else None
    return {"avg_volume": val("avg_volume20"), "avg_dollar_volume": val("avg_dollar_volume20"), "volatility": val("volatility20")}


def _position_rows(session: Session, acct: PaperAccount) -> list[dict]:
    return [{"ticker": p.ticker, "sector": p.sector, "value": float(p.quantity * (p.last_price or p.avg_price))} for p in pm.positions(session, acct)]


def _pending_buys(session: Session, acct: PaperAccount) -> list[dict]:
    out = []
    for o in ox.open_orders(session, acct, side="BUY"):
        bracket = json.loads(o.bracket_json or "{}")
        out.append({"ticker": o.ticker, "sector": bracket.get("sector", "Unknown"),
                    "value": float((o.quantity - o.filled_quantity) * (o.limit_price or Decimal(0)))})
    return out


def live_permission(session: Session, agent_id: int = 1) -> tuple[str, bool]:
    """Re-read the agent state from the database, so a pause or emergency stop pressed mid-cycle takes effect at once."""
    row = session.get(PaperAgentSettings, agent_id)
    if row is None:
        return "STOPPED", False
    session.refresh(row)
    return row.state, row.emergency_stop


def _decision(session: Session, acct: PaperAccount, cycle_id: str, now: datetime, **kw) -> PaperTradeDecision:
    js = {k: json.dumps(kw.pop(k), default=str) for k in ("indicators", "fundamentals", "news", "ai", "risk", "market") if k in kw}
    d = PaperTradeDecision(account_id=acct.id, cycle_id=cycle_id, ts=now, **kw,
                           **{f"{k}_json": v for k, v in js.items()})
    session.add(d)
    session.commit()
    return d


# ------------------------------------------------------------------ monitor (positions, open orders, daily loss)

def run_monitor(session: Session, data, now: datetime, state: str, emergency: bool, settings: dict | None = None,
                regime_info: dict | None = None, agent_id: int = 1) -> dict:
    settings = settings or load(session, agent_id)
    acct = pm.ensure_account(session, agent_id)
    market = ms.market_status(now, settings)
    today = ms.session_date(now)
    ox.expire_day_orders(session, acct, today, now)
    tickers = sorted({p.ticker for p in pm.positions(session, acct)} | {o.ticker for o in ox.open_orders(session, acct)})
    quotes, liq = {}, {}
    for t in tickers:  # network first, writes after
        try:
            quotes[t] = data.get_quote(t)
        except Exception as exc:
            quotes[t] = {"error": str(exc)}
        liq[t] = liquidity(data, t)
    for p in pm.positions(session, acct):
        q = quotes.get(p.ticker) or {}
        if ms.quote_problem(q, now, 60 * 24 * 5) is None:  # marks may use the last close when the market is shut
            p.last_price, p.last_price_at = pm.price6(q["price"]), now
    session.commit()

    v = pm.valuation(session, acct)
    start = pm.day_start_equity(session, acct, today)
    session.commit()
    if market["open"] and daily_loss_breached(v["equity"], start, settings["daily_loss_limit_pct"]) and acct.entries_blocked_date != today:
        acct.entries_blocked_date = today
        session.commit()
        risk_event(session, "daily_loss_limit", f"Daily loss {daily_loss(v['equity'], start):.2%} reached the {settings['daily_loss_limit_pct']:.0%} limit: "
                   "new positions paused for the rest of the session", acct.id, severity="critical",
                   data={"equity": str(v["equity"]), "day_start_equity": str(start)})

    results = {}
    if not emergency and state in ("RUNNING", "PAUSED", "ERROR"):
        for o in ox.open_orders(session, acct):
            if o.side == "BUY" and state != "RUNNING":
                continue  # paused/error: no new exposure; protective and exit orders still work
            sector, name = (json.loads(o.bracket_json or "{}").get("sector", "Unknown"), "")
            pos = session.scalar(select(PaperPosition).where(PaperPosition.account_id == acct.id, PaperPosition.ticker == o.ticker))
            if pos is not None:
                sector, name = pos.sector, pos.name
            results[o.id] = ox.execute(session, acct, o, quotes.get(o.ticker), liq.get(o.ticker, {}), settings, now, today, market["open"],
                                       name=name or json.loads(o.bracket_json or "{}").get("name", ""), sector=sector, market=regime_info)
    return {"market": market, "orders": results, "equity": str(pm.valuation(session, acct)["equity"])}


# ------------------------------------------------------------------ full cycle

def run_cycle(session: Session, data, now: datetime, state: str, emergency: bool, ai_review=None, agent_id: int = 1) -> dict:
    ai_review = ai_review or ai_analyst.review
    settings = load(session, agent_id)
    acct = pm.ensure_account(session, agent_id)
    strategies = ensure_strategies(session)
    cycle_id = now.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    market = ms.market_status(now, settings)
    today = ms.session_date(now)
    activity(session, "scan", f"Cycle {cycle_id} started ({market['reason']})", account_id=acct.id, data={"market": market})

    regime = ms.regime(data, now, settings) if market["open"] else {"state": "unknown", "reasons": ["Market closed"], "problems": []}
    if market["open"]:
        spx, vix = regime.get("sp500") or {}, regime.get("vix")
        activity(session, "analysis", f"Market regime {regime['state']}: S&P 500 {'above' if spx.get('above_sma200') else 'below' if spx.get('above_sma200') is False else '?'} 200-day, "
                 f"VIX {vix if vix is not None else 'n/a'}" + (f"; {', '.join(regime['reasons'])}" if regime["reasons"] else ""), account_id=acct.id, data=regime)
    summary = {"cycle_id": cycle_id, "market": market, "regime": regime.get("state"), "exits": 0, "candidates": 0, "orders": 0, "rejected": 0}

    run_monitor(session, data, now, state, emergency, settings, regime, agent_id=agent_id)

    try:
        bench = data.get_bars(BENCH, "2y")
    except Exception as exc:
        bench = None
        activity(session, "error", f"Benchmark data unavailable ({exc}); relative-strength signals disabled this cycle", BENCH, "warning", acct.id)

    # ---- review open positions: exits are deterministic and allowed while paused
    if market["open"] and not emergency and state in ("RUNNING", "PAUSED", "ERROR"):
        for pos in list(pm.positions(session, acct)):
            row = strategies.get(pos.strategy)
            strat = STRATEGIES.get(pos.strategy)
            try:
                quote = data.get_quote(pos.ticker)
                bars = ms.with_live_price(data.get_bars(pos.ticker, "2y"), quote, today)
            except Exception as exc:
                activity(session, "error", f"Position review skipped: data unavailable ({exc})", pos.ticker, "warning", acct.id)
                continue
            ind = compute(bars, bench)
            i = len(bars) - 1
            days = (now - pos.opened_at).days
            ctx = {"fundamentals": ms.fundamentals(session, pos.ticker)}
            reason = strat.exit(ind, i, ctx, params(row), days) if strat and row else None
            if reason is None and strat and row and days >= params(row).get("max_hold_days", 10 ** 6):
                reason = f"Holding period limit reached ({days} days)"
            ind_snap = snapshot(ind, i)
            if reason is None:
                held_today = session.scalar(select(PaperTradeDecision.id).where(
                    PaperTradeDecision.account_id == acct.id, PaperTradeDecision.ticker == pos.ticker, PaperTradeDecision.action == "HOLD",
                    PaperTradeDecision.ts >= now - timedelta(hours=12)))
                if not held_today:
                    _decision(session, acct, cycle_id, now, ticker=pos.ticker, action="HOLD", outcome="hold", strategy=pos.strategy,
                              price=pm.price6(quote["price"]) if quote.get("price") else None, indicators=ind_snap, market=regime,
                              rationale="Exit rules not met; position kept", exit_conditions=_exit_text(pos, strat, row))
                continue
            problem = ms.quote_problem(quote, now, settings["stale_price_minutes"])
            d = _decision(session, acct, cycle_id, now, ticker=pos.ticker, action="SELL", outcome="rejected" if problem else "submitted",
                          strategy=pos.strategy, price=pm.price6(quote["price"]) if quote.get("price") else None, proposed_quantity=pos.quantity,
                          indicators=ind_snap, market=regime, rationale=reason, rejection_reason=problem)
            if problem:
                activity(session, "exit", f"Exit signal ({reason}) but not executed: {problem}", pos.ticker, "warning", acct.id)
                continue
            live_state, live_emergency = live_permission(session, agent_id)
            if live_emergency or live_state == "STOPPED":
                break
            for o in ox.open_orders(session, acct, pos.ticker, "SELL"):
                ox.cancel(session, o, "Replaced by strategy exit", now)
            session.commit()
            activity(session, "signal", f"Sell signal: {reason}", pos.ticker, account_id=acct.id)
            order = ox.submit(session, acct, key=f"{acct.id}:{pos.ticker}:{pos.opened_at.isoformat()}:exit:{today}", ticker=pos.ticker, side="SELL",
                              order_type="market", quantity=float(pos.quantity), session_date=today, now=now, strategy=pos.strategy, reason=reason,
                              decision_id=d.id, position_id=pos.id)
            if order:
                summary["exits"] += 1
                ox.execute(session, acct, order, quote, liquidity(data, pos.ticker), settings, now, today, True, pos.name, pos.sector, regime)

    # ---- entries
    acct = pm.active_account(session, agent_id)
    blocked = acct.entries_blocked_date == today
    if state != "RUNNING" or emergency or not market["trading_window"] or blocked:
        why = ("emergency stop" if emergency else f"agent {state}" if state != "RUNNING" else
               "daily loss limit reached" if blocked else market["reason"])
        _finish(session, acct, now, today, summary, f"No new entries ({why})")
        return summary

    held = {p.ticker for p in pm.positions(session, acct)}
    open_tickers = {o.ticker for o in ox.open_orders(session, acct)}
    cooldown = now - timedelta(minutes=settings["rejection_cooldown_minutes"])
    recently_rejected = set(session.scalars(select(PaperTradeDecision.ticker).where(
        PaperTradeDecision.account_id == acct.id, PaperTradeDecision.action == "BUY", PaperTradeDecision.outcome == "rejected",
        PaperTradeDecision.ts >= cooldown)).all())
    enabled = [r for r in strategies.values() if r.enabled]
    candidates, failures = [], 0
    tickers = ms.universe(session, settings)
    for t in tickers:
        if t in held or t in open_tickers or t in recently_rejected:
            continue
        try:
            bars = data.get_bars(t, "2y")
        except Exception:
            failures += 1
            continue
        if len(bars) < 210:
            continue
        ind = compute(bars, bench)
        i = len(bars) - 1
        fund = ms.fundamentals(session, t)
        best = None
        for row in enabled:
            strat = STRATEGIES[row.key]
            ctx = {"fundamentals": fund}
            if "earnings" in strat.needs:
                c, s50, r21 = ind["close"][i], ind["sma50"][i], ind["ret21"][i]
                if not (math.isfinite(s50) and c > s50 and math.isfinite(r21) and r21 > 0):
                    continue  # cheap pre-filter before an earnings request
                ctx["earnings"] = ms.latest_earnings(data, t, now)
            if "fundamentals" in strat.needs and not fund:
                continue
            hit = strat.entry(ind, i, ctx, params(row))
            if hit:
                score = hit[0] * row.weight
                if best is None or score > best["score"]:
                    best = {"ticker": t, "strategy": row.key, "strength": hit[0], "score": score, "rationale": hit[1], "bars": bars, "ctx": ctx}
        if best:
            candidates.append(best)
    candidates.sort(key=lambda c: -c["score"])
    summary["candidates"] = len(candidates)
    activity(session, "scan", f"Scanned {len(tickers) - failures} of {len(tickers)} tickers: {len(candidates)} entry signals"
             + (f" ({failures} without price data)" if failures else ""), account_id=acct.id,
             data={"top": [{k: c[k] for k in ("ticker", "strategy", "score")} for c in candidates[:10]]})

    ai_used = session.scalar(select(func.count(PaperTradeDecision.id)).where(
        PaperTradeDecision.account_id == acct.id, PaperTradeDecision.ai_json != "null",
        PaperTradeDecision.ts >= now - timedelta(hours=24))) or 0
    placed = 0
    for cand in candidates[: max(1, settings["max_new_orders_per_cycle"]) * 3]:
        if placed >= settings["max_new_orders_per_cycle"]:
            break
        t, row = cand["ticker"], strategies[cand["strategy"]]
        strat = STRATEGIES[row.key]
        activity(session, "signal", f"Buy signal from {strat.name} (strength {cand['strength']:.2f}): {cand['rationale']}", t, account_id=acct.id)
        try:
            quote = data.get_quote(t)
        except Exception as exc:
            quote = {"error": str(exc)}
        problem = ms.quote_problem(quote, now, settings["stale_price_minutes"])
        live = ms.with_live_price(cand["bars"], quote if not problem else None, today)
        ind = compute(live, bench)
        i = len(live) - 1
        confirmed = strat.entry(ind, i, cand["ctx"], params(row)) if not problem else None
        ind_snap = snapshot(ind, i)
        sector, name = ms.sector_of(session, t, data)
        price = float(quote["price"]) if not problem else None
        base = dict(ticker=t, action="BUY", strategy=row.key, signal_strength=round(cand["strength"], 4), indicators=ind_snap,
                    fundamentals=cand["ctx"].get("fundamentals") or {}, market=regime,
                    price=pm.price6(price) if price else None)
        if not problem and not confirmed:
            _decision(session, acct, cycle_id, now, **base, outcome="rejected", rationale=cand["rationale"],
                      rejection_reason="Signal not confirmed at the live price")
            summary["rejected"] += 1
            continue
        v = pm.valuation(session, acct)
        common = dict(settings=settings, equity=float(v["equity"]), cash=float(acct.cash), positions=_position_rows(session, acct),
                      pending_buys=_pending_buys(session, acct), ticker=t, sector=sector, price=price, atr=ind_snap.get("atr14"),
                      avg_volume=ind_snap.get("avg_volume20"), avg_dollar_volume=ind_snap.get("avg_dollar_volume20"), quote_problem=problem,
                      agent_state=state, emergency=emergency, entries_blocked=acct.entries_blocked_date == today, market=market,
                      regime_state=regime.get("state", "unknown"), open_order_tickers={o.ticker for o in ox.open_orders(session, acct)})
        # Run the deterministic checks first so the AI is only consulted for trades that could actually be placed.
        pre = evaluate_entry(**common, ai={"valid": True, "verdict": "support", "confidence": 1.0})
        news, ai = [], None
        if pre["approved"] and settings.get("require_ai_review", True):
            news = ms.recent_news(session, t, data, now)
            if ai_used >= settings["max_ai_calls_per_day"]:
                ai = {"valid": False, "error": f"Daily AI review budget ({settings['max_ai_calls_per_day']}) used"}
            else:
                ai_used += 1
                context = {"ticker": t, "company": name, "sector": sector, "strategy": strat.name, "signal": confirmed[1],
                           "signal_strength": round(confirmed[0], 3), "price": price, "indicators": ind_snap,
                           "fundamentals": cand["ctx"].get("fundamentals") or "not available", "earnings": cand["ctx"].get("earnings") or "not available",
                           "news": news or "no recent news found", "market": {k: regime.get(k) for k in ("state", "reasons", "sp500", "nasdaq", "vix", "us10y_yield_pct", "sector_returns_20d")},
                           "proposed_exit": f"stop {pre['sizing'].get('stop')}, take-profit {pre['sizing'].get('take_profit')}, or strategy exit: {strat.description}"}
                ai = ai_review(context)
                activity(session, "ai", f"AI review: {ai.get('verdict', 'invalid')} ({ai.get('confidence', 0):.2f})" if ai.get("valid")
                         else f"AI review failed: {ai.get('error')}", t, "info" if ai.get("valid") else "warning", acct.id)
        risk = evaluate_entry(**common, ai=ai) if pre["approved"] else pre
        sizing = risk["sizing"]
        exit_text = (f"Stop-loss {sizing.get('stop')} ({settings['stop_atr_multiple']}x ATR), take-profit {sizing.get('take_profit')} "
                     f"({settings['take_profit_atr_multiple']}x ATR), strategy exit: {strat.description.split(';')[-1].strip()}, "
                     f"time limit {params(row).get('max_hold_days')} days") if sizing else ""
        d = _decision(session, acct, cycle_id, now, **base, outcome="submitted" if risk["approved"] else "rejected",
                      proposed_quantity=Decimal(str(sizing.get("quantity", 0))) if sizing else None,
                      proposed_value=Decimal(str(sizing.get("value", 0))) if sizing else None, news=news, ai=ai, risk=risk["checks"],
                      rationale=confirmed[1] if confirmed else cand["rationale"], exit_conditions=exit_text,
                      rejection_reason=None if risk["approved"] else risk["reason"])
        if not risk["approved"]:
            summary["rejected"] += 1
            activity(session, "risk", f"Evaluated {t}: {strat.name} signal rejected — {risk['reason']}", t, "warning", acct.id, data={"decision_id": d.id})
            if any(c["check"] == "position_sizing" and not c["passed"] and "sector" in c["detail"] for c in risk["checks"]):
                risk_event(session, "sector_limit", f"{t} entry rejected: sector exposure limit for {sector}", acct.id, t, data=sizing)
            continue
        activity(session, "risk", f"Risk checks passed: {sizing['quantity']:g} shares (${sizing['value']:,.2f}), limited by {sizing['binding_constraint'].replace('_', ' ')}",
                 t, account_id=acct.id)
        now_state, now_emergency = live_permission(session, agent_id)
        if now_state != "RUNNING" or now_emergency:
            activity(session, "agent", f"Entry for {t} abandoned: agent is now {'in emergency stop' if now_emergency else now_state}", t, "warning", acct.id)
            break
        limit = price * (1 + settings["entry_limit_offset_bps"] / 1e4)
        order = ox.submit(session, acct, key=f"{acct.id}:{today}:{t}:BUY", ticker=t, side="BUY", order_type="limit", quantity=sizing["quantity"],
                          session_date=today, now=now, strategy=row.key, reason=confirmed[1], decision_id=d.id, limit=limit,
                          bracket={"stop": sizing["stop"], "take_profit": sizing["take_profit"], "sector": sector, "name": name})
        if order is None:
            continue
        placed += 1
        summary["orders"] += 1
        status = ox.execute(session, acct, order, quote, liquidity(data, t), settings, now, today, True, name, sector, regime)
        if status in ("FILLED", "PARTIALLY_FILLED"):
            activity(session, "position", f"Position opened with {strat.name}; stop {sizing['stop']:.2f}, take-profit {sizing['take_profit']:.2f}", t, account_id=acct.id)
    if agent_id == 1:
        update_strategy_weights(session, now)  # shortcut: strategy rows are shared, so only agent #1's trades move the weights
    _finish(session, acct, now, today, summary, f"{summary['orders']} orders placed, {summary['rejected']} candidates rejected")
    return summary


def _exit_text(pos: PaperPosition, strat, row) -> str:
    parts = []
    if pos.stop_price:
        parts.append(f"stop-loss {pos.stop_price:.2f}")
    if pos.take_profit_price:
        parts.append(f"take-profit {pos.take_profit_price:.2f}")
    if strat:
        parts.append("strategy exit: " + strat.description.split(";")[-1].strip())
    return ", ".join(parts)


def _finish(session: Session, acct: PaperAccount, now: datetime, today, summary: dict, message: str) -> None:
    pm.snapshot(session, acct, now, today)
    session.commit()
    rec = pm.reconcile(session, acct)
    summary["reconciled"] = rec["ok"]
    if not rec["ok"]:
        risk_event(session, "reconciliation", "Account does not reconcile with its trade history", acct.id, severity="critical", data=rec)
    v = pm.valuation(session, acct)
    activity(session, "agent", f"Cycle complete: {message}. Equity ${v['equity']:,.2f}, cash ${v['cash']:,.2f}, {v['positions']} positions",
             account_id=acct.id, data=summary)


# ------------------------------------------------------------------ learning: bounded weight updates

def closed_trade_returns(session: Session, acct_id: int, strategy: str | None = None, since: datetime | None = None) -> list[dict]:
    stmt = select(PaperTrade).where(PaperTrade.account_id == acct_id, PaperTrade.side == "SELL")
    if strategy:
        stmt = stmt.where(PaperTrade.strategy == strategy)
    if since:
        stmt = stmt.where(PaperTrade.executed_at >= since)
    out = []
    for t in session.scalars(stmt).all():
        basis = t.gross_value - t.fees - t.realized_pl
        out.append({"pnl": float(t.realized_pl), "return": float(t.realized_pl / basis) if basis else 0.0,
                    "days": (t.exit_at - t.entry_at).total_seconds() / 86400 if t.exit_at and t.entry_at else None})
    return out


def trade_stats(trades: list[dict]) -> dict:
    n = len(trades)
    if not n:
        return {"trades": 0}
    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [t["pnl"] for t in trades if t["pnl"] < 0]
    gross_loss = -sum(losses)
    return {"trades": n, "win_rate": len(wins) / n, "avg_win": sum(wins) / len(wins) if wins else None,
            "avg_loss": sum(losses) / len(losses) if losses else None,
            "profit_factor": (sum(wins) / gross_loss) if gross_loss > 0 else None,
            "expectancy": sum(t["return"] for t in trades) / n, "total_pnl": sum(t["pnl"] for t in trades),
            "avg_holding_days": (sum(t["days"] for t in trades if t["days"] is not None) / max(1, sum(1 for t in trades if t["days"] is not None))),
            "sufficient_sample": n >= MIN_TRADES_FOR_WEIGHT_CHANGE}


def update_strategy_weights(session: Session, now: datetime) -> None:
    """At most one change of +/-0.1 per strategy per week, only with 30+ closed trades in 180 days; weights stay in [0.5, 1.5]."""
    acct = pm.active_account(session)
    if acct is None:
        return
    for row in session.scalars(select(PaperStrategy)).all():
        if row.weight_updated_at and now - row.weight_updated_at < timedelta(days=7):
            continue
        stats = trade_stats(closed_trade_returns(session, acct.id, row.key, now - timedelta(days=180)))
        before = row.weight
        if stats["trades"] < MIN_TRADES_FOR_WEIGHT_CHANGE:
            note = f"{stats['trades']} closed trades in 180 days (< {MIN_TRADES_FOR_WEIGHT_CHANGE}): sample too small, weight unchanged"
        else:
            pf, exp = stats.get("profit_factor"), stats["expectancy"]
            if pf is not None and pf >= 1.2 and exp > 0:
                row.weight = min(WEIGHT_MAX, round(before + WEIGHT_STEP, 2))
            elif (pf is not None and pf < 0.9) or exp < 0:
                row.weight = max(WEIGHT_MIN, round(before - WEIGHT_STEP, 2))
            note = f"Profit factor {pf if pf is None else round(pf, 2)}, expectancy {exp:.2%}: weight {before:.2f} -> {row.weight:.2f}"
        row.weight_updated_at = now
        session.add(PaperStrategyPerformance(ts=now, strategy=row.key, source="live", trades=stats["trades"], win_rate=stats.get("win_rate"),
                                             profit_factor=stats.get("profit_factor"), expectancy=stats.get("expectancy"), weight_before=before,
                                             weight_after=row.weight, note=note, details_json=json.dumps(stats, default=str)))
        session.commit()
        if row.weight != before:
            activity(session, "performance", f"Strategy weight updated: {row.name} {before:.2f} -> {row.weight:.2f} ({note})", account_id=acct.id)


# ------------------------------------------------------------------ historical evaluation

def simulate_strategy(bars: list[dict], bench: list[dict] | None, key: str, p: dict, settings: dict) -> list[dict]:
    """Walk forward through history: signal at close i, enter at close i+1, exits by stop/take-profit (intraday high/low)
    or strategy exit at the next close. Costs: half spread + slippage each way. No look-ahead."""
    strat = STRATEGIES[key]
    ind = compute(bars, bench)
    close, high, low, atr_ = ind["close"], ind["high"], ind["low"], ind["atr14"]
    cost = (settings["half_spread_bps"] + settings["slippage_bps"]) / 1e4
    trades, i, n = [], 200, len(bars)
    while i < n - 2:
        hit = strat.entry(ind, i, {}, p)
        if not hit or not math.isfinite(atr_[i]):
            i += 1
            continue
        e = i + 1
        entry = close[e] * (1 + cost)
        stop, tp = close[e] - settings["stop_atr_multiple"] * atr_[i], close[e] + settings["take_profit_atr_multiple"] * atr_[i]
        exit_px, j, why = None, e + 1, ""
        while j < n:
            if low[j] <= stop:  # conservative: if both levels are touched the same day, assume the stop came first
                exit_px, why = stop * (1 - cost), "stop"
                break
            if high[j] >= tp:
                exit_px, why = tp * (1 - cost), "take_profit"
                break
            reason = strat.exit(ind, j, {}, p, j - e)
            if (reason or j - e >= p.get("max_hold_days", 10 ** 6)) and j + 1 < n:
                exit_px, why, j = close[j + 1] * (1 - cost), "signal" if reason else "time", j + 1
                break
            j += 1
        if exit_px is None:
            break  # still open at the end of the data: not counted
        trades.append({"entry_date": ind["dates"][e], "exit_date": ind["dates"][j], "return": exit_px / entry - 1, "exit": why, "days": j - e})
        i = j + 1
    return trades


def evaluate_historical(session: Session, data, now: datetime, tickers: list[str] | None = None, limit: int = 60) -> dict:
    settings = load(session)
    tickers = (tickers or ms.universe(session, settings))[:limit]
    try:
        bench = data.get_bars(BENCH, "5y")
    except Exception:
        bench = None
    per = {k: [] for k, s in STRATEGIES.items() if s.backtestable}
    rows = ensure_strategies(session)
    used = 0
    for t in tickers:
        try:
            bars = data.get_bars(t, "5y")
        except Exception:
            continue
        if len(bars) < 260:
            continue
        used += 1
        for k in per:
            for tr in simulate_strategy(bars, bench, k, params(rows[k]), settings):
                per[k].append({**tr, "ticker": t})
    out = {}
    for k, trades in per.items():
        trades.sort(key=lambda r: r["entry_date"])
        cut = int(len(trades) * 0.7)
        def stats(ts):
            if not ts:
                return {"trades": 0}
            wins = [r["return"] for r in ts if r["return"] > 0]
            losses = [-r["return"] for r in ts if r["return"] < 0]
            return {"trades": len(ts), "win_rate": len(wins) / len(ts), "expectancy": sum(r["return"] for r in ts) / len(ts),
                    "profit_factor": sum(wins) / sum(losses) if losses else None, "avg_holding_days": sum(r["days"] for r in ts) / len(ts)}
        full, ins, oos = stats(trades), stats(trades[:cut]), stats(trades[cut:])
        out[k] = {"full": full, "in_sample": ins, "out_of_sample": oos, "split_date": trades[cut]["entry_date"] if trades and cut < len(trades) else None}
        session.add(PaperStrategyPerformance(ts=now, strategy=k, source="historical", trades=full["trades"], win_rate=full.get("win_rate"),
                                             profit_factor=full.get("profit_factor"), expectancy=full.get("expectancy"),
                                             note=f"{used} tickers, 5 years of daily bars; first 70% of trades in-sample, last 30% out-of-sample. "
                                                  "Tickers chosen today (survivorship bias); stop fills ignore gaps.",
                                             details_json=json.dumps(out[k], default=str)))
    session.commit()
    acct = pm.active_account(session)
    activity(session, "performance", f"Historical strategy evaluation finished on {used} tickers", account_id=acct.id if acct else None,
             data={k: v["full"] for k, v in out.items()})
    return {"tickers": used, "strategies": out,
            "not_evaluated": {k: "Needs point-in-time earnings dates or AI review, which are not available historically"
                              for k, s in STRATEGIES.items() if not s.backtestable}}
