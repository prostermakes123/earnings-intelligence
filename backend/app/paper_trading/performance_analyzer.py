"""Account performance. Definitions:
- Daily equity = last snapshot of each US/Eastern session date; the series starts at the starting balance.
- Total return = equity / starting balance - 1. Annualized only after 365 calendar days.
- Sharpe / Sortino: annualized from daily returns in excess of the 3-month T-bill (needs 20+ daily returns).
- Max drawdown: from every snapshot (intraday included).
- Trade statistics use closing (SELL) fills: P/L net of fees; holding period from position open to the fill.
"""
from __future__ import annotations

import json
from datetime import datetime

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..fin_models import utcnow
from ..finance.quant import performance as perf_metrics
from .engine import MIN_TRADES_FOR_WEIGHT_CHANGE, closed_trade_returns, trade_stats
from .models import PaperAccount, PaperAccountSnapshot, PaperPosition, PaperStrategy, PaperStrategyPerformance, PaperTrade

BENCHMARKS = (("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq Composite"), ("SPY", "Buy & hold SPY (dividends reinvested)"))


def equity_series(session: Session, acct: PaperAccount) -> tuple[list[dict], list[dict]]:
    snaps = session.scalars(select(PaperAccountSnapshot).where(PaperAccountSnapshot.account_id == acct.id).order_by(PaperAccountSnapshot.ts)).all()
    start = {"date": acct.created_at.date().isoformat(), "equity": float(acct.starting_balance)}
    daily: dict[str, float] = {}
    for s in snaps:
        daily[s.session_date.isoformat()] = float(s.equity)
    days = [start] + [{"date": d, "equity": e} for d, e in sorted(daily.items()) if d >= start["date"]]
    if len(days) > 1 and days[1]["date"] == start["date"]:
        days = days[1:]  # the first session's close replaces the opening point when they share a date
    peak, intraday = float(acct.starting_balance), []
    for s in snaps:
        e = float(s.equity)
        peak = max(peak, e)
        intraday.append({"ts": s.ts.isoformat() + "Z", "equity": e, "drawdown": e / peak - 1})
    return days, intraday


def compute(session: Session, acct: PaperAccount, data=None, now: datetime | None = None, plays: dict | None = None) -> dict:
    now = now or utcnow()
    days, intraday = equity_series(session, acct)
    start_eq = float(acct.starting_balance)
    end_eq = days[-1]["equity"] if days else start_eq
    out = {"starting_balance": start_eq, "equity": end_eq, "total_return": end_eq / start_eq - 1, "since": acct.created_at.isoformat() + "Z",
           "equity_curve": days, "drawdown_curve": intraday[-2000:], "notes": []}
    eq = np.array([d["equity"] for d in days], dtype=float)
    rets = eq[1:] / eq[:-1] - 1 if len(eq) > 1 else np.array([])
    out["max_drawdown"] = min((p["drawdown"] for p in intraday), default=0.0)
    elapsed = (now - acct.created_at).days
    out["annualized_return"] = (end_eq / start_eq) ** (365 / elapsed) - 1 if elapsed >= 365 else None
    if elapsed < 365:
        out["notes"].append("Annualized return is shown after one year of history.")
    if len(rets) >= 20:
        rf = np.zeros(len(rets))
        try:
            from ..routers.quant import risk_free_daily
            rf, rf_note = risk_free_daily([d["date"] for d in days[1:]])
            out["notes"].append(rf_note)
        except Exception:
            out["notes"].append("Risk-free rate unavailable; 0% used.")
        m = perf_metrics(rets, rf)
        out["sharpe"], out["sortino"], out["volatility"] = m.get("sharpe"), m.get("sortino"), m.get("volatility")
    else:
        out["sharpe"] = out["sortino"] = out["volatility"] = None
        out["notes"].append(f"Sharpe, Sortino and volatility need at least 20 daily returns ({len(rets)} so far).")

    trades = closed_trade_returns(session, acct.id)
    stats = trade_stats(trades)
    n_fills = session.query(PaperTrade).filter(PaperTrade.account_id == acct.id).count()
    weeks = max(elapsed / 7, 1 / 7)
    out["trading"] = {**stats, "fills": n_fills, "closed_trades": stats["trades"], "fills_per_week": n_fills / weeks}
    if stats["trades"] < MIN_TRADES_FOR_WEIGHT_CHANGE:
        out["notes"].append(f"Only {stats['trades']} closed trades: too few to judge whether the agent has an edge (30+ needed for any conclusion).")

    # per strategy
    strategies = {r.key: r for r in session.scalars(select(PaperStrategy)).all()}
    open_by = {}
    for p in session.scalars(select(PaperPosition).where(PaperPosition.account_id == acct.id)).all():
        open_by[p.strategy] = open_by.get(p.strategy, 0) + 1
    latest_hist = {}
    for r in session.scalars(select(PaperStrategyPerformance).where(PaperStrategyPerformance.source == "historical")
                             .order_by(PaperStrategyPerformance.ts)).all():
        latest_hist[r.strategy] = {"ts": r.ts.isoformat() + "Z", "trades": r.trades, "win_rate": r.win_rate, "profit_factor": r.profit_factor,
                                   "expectancy": r.expectancy, "note": r.note, "details": json.loads(r.details_json or "{}")}
    out["strategies"] = [{"key": k, "name": r.name, "enabled": r.enabled, "weight": r.weight, "open_positions": open_by.get(k, 0),
                          "live": trade_stats(closed_trade_returns(session, acct.id, k)), "historical": latest_hist.get(k)}
                         for k, r in strategies.items()]
    if plays is not None:  # an aggressive agent: its plays instead of the shared stock strategies
        out["strategies"] = [{"key": k, "name": name, "enabled": True, "weight": 1.0, "open_positions": open_by.get(k, 0),
                              "live": trade_stats(closed_trade_returns(session, acct.id, k)), "historical": None} for k, name in plays.items()]

    # benchmarks over the same period
    out["benchmarks"] = []
    if data is not None and len(days) > 1:
        first = days[0]["date"]
        for symbol, label in BENCHMARKS:
            try:
                bars = {b["date"]: b["adj_close"] for b in data.get_bars(symbol, "2y" if elapsed < 700 else "5y")}
            except Exception as exc:
                out["benchmarks"].append({"symbol": symbol, "label": label, "error": str(exc)})
                continue
            dates = sorted(bars)
            base = next((bars[d] for d in reversed(dates) if d <= first), None) or (bars[dates[0]] if dates else None)
            curve, last = [], None
            for d in days:
                last = next((bars[x] for x in reversed(dates) if x <= d["date"]), last)
                if base and last:
                    curve.append({"date": d["date"], "value": start_eq * last / base})
            out["benchmarks"].append({"symbol": symbol, "label": label, "total_return": curve[-1]["value"] / start_eq - 1 if curve else None, "curve": curve})
    return out
