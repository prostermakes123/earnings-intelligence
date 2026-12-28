"""The aggressive paper agent: quant-model options, earnings plays and post-earnings drift. Simulation only.

Plays
  directional  the quant model's probability of a rise over 5 trading days, adjusted by headline sentiment, Congress
               trades and 13F changes, is >= long_threshold: buy a call; <= short_threshold: buy a put.
  earnings     earnings within earnings_lookahead_days: buy the at-the-money straddle when the stock's typical earnings
               move (median of its last 8 reactions) is at least straddle_edge x the move the options price in; with a
               strong model view, buy only that side instead. Closed in the first session after the release.
  pead         post-earnings drift: after a release with a positive EPS surprise and a strong reaction day, buy the
               stock (screened on growth) and hold up to pead_hold_days; after a miss with a sharp drop, buy a put.

Long options only, so the most any option trade can lose is its premium. No margin, no shorting, no option selling.
Every entry passes the deterministic checks in evaluate(), modelled on trader-risk and trader-budget; nothing the
model or a data source says can skip one. Option fills are simulated at the real quoted ask (buy) or bid (sell),
plus commission. An option still held after expiry is closed at its intrinsic value from the underlying's close.
"""
from __future__ import annotations

import json
import logging
import math
import statistics
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..quant import altdata, model, options, tracking
from . import engine
from . import market_scanner as ms
from . import order_executor as ox
from . import portfolio_manager as pm
from .config import load
from .models import PaperOrder, PaperPosition
from .risk_manager import daily_loss, daily_loss_breached
from .trade_logger import activity, risk_event

log = logging.getLogger("paper_trading")
PLAY_NAMES = {"directional": "Directional option", "earnings_straddle": "Earnings straddle", "earnings_directional": "Earnings directional option",
              "pead": "Post-earnings drift (stock)", "pead_put": "Post-earnings drift (put)"}
last_scan: dict[int, dict] = {}  # per agent, for the page


# ------------------------------------------------------------------ signal

def combined_probability(p: float, s: dict, news: dict | None, congress: dict | None, smart: dict | None) -> dict:
    """The model probability plus bounded, documented adjustments. Returns the parts so every trade can show them."""
    parts = {"model": round(p, 4)}
    adj = 0.0
    if news and news.get("score") is not None and s.get("use_news", True):
        a = s["news_weight"] * max(-1.0, min(1.0, news["score"] * 3))  # lexicon scores cluster near 0: x3 spreads them
        parts["news"] = round(a, 4)
        adj += a
    if congress and s.get("use_congress_trades", True):
        net = max(-2, min(2, len(congress.get("buyers", [])) - len(congress.get("sellers", []))))
        if net:
            parts["congress"] = round(net * s["congress_weight"], 4)
            adj += parts["congress"]
    if smart and s.get("use_13f", True):
        net = max(-3, min(3, len(smart.get("adding", [])) - len(smart.get("cutting", []))))
        if net:
            parts["smart_money"] = round(net * s["smart_money_weight"], 4)
            adj += parts["smart_money"]
    parts["final"] = round(min(0.99, max(0.01, p + adj)), 4)
    return parts


def earnings_moves(fr: dict, dates: list[date], last: int = 8) -> list[float]:
    """Absolute two-day reactions (close before the release day to the close after it) for the latest releases."""
    ds, c = fr["dates"], fr["close"]
    pos = {d: i for i, d in enumerate(ds)}
    out = []
    for d in dates:
        i = pos.get(d.isoformat())
        if i is None:
            later = [j for j, x in enumerate(ds) if x > d.isoformat()]
            i = later[0] if later else None
        if i is not None and 0 < i < len(c) - 1 and c[i - 1] > 0:
            out.append(abs(c[i + 1] / c[i - 1] - 1))
    return out[-last:]


# ------------------------------------------------------------------ option fills

def simulate_option_fill(*, side: str, order_type: str, units: float, quote: dict, settings: dict, limit: float | None = None,
                         stop: float | None = None) -> dict:
    """Buy at the quoted ask, sell at the quoted bid. At most max(10 contracts, 10% of today's volume) per check."""
    bid, ask = quote.get("bid"), quote.get("ask")
    contracts = int(units // 100)
    if contracts <= 0:
        return {"filled": False, "reason": "Less than one contract left"}
    if side == "BUY":
        if not ask or ask <= 0:
            return {"filled": False, "reason": "No ask"}
        if order_type == "limit" and limit is not None and ask > limit + 1e-9:
            return {"filled": False, "reason": f"Ask {ask:.2f} above limit {limit:.2f}"}
        price = ask
    else:
        if not bid or bid <= 0:
            return {"filled": False, "reason": "No bid: the contract cannot be sold right now"}
        if order_type == "stop" and stop is not None and bid > stop:
            return {"filled": False, "reason": f"Bid {bid:.2f} above stop {stop:.2f}"}
        if order_type == "take_profit" and limit is not None and bid < limit:
            return {"filled": False, "reason": f"Bid {bid:.2f} below take-profit {limit:.2f}"}
        price = bid
    n = min(contracts, max(10, int(0.1 * (quote.get("volume") or 0))))
    return {"filled": True, "quantity": n * 100, "contracts": n, "price": price, "fees": round(n * settings["commission_per_contract"], 2),
            "reason": f"Simulated fill at the quoted {'ask' if side == 'BUY' else 'bid'}"}


def execute_option(session: Session, acct, order: PaperOrder, quote: dict | None, settings: dict, now: datetime, today: date,
                   market_open: bool, name: str = "", sector: str = "Options", market: dict | None = None) -> str:
    if order.status not in ox.OPEN:
        return order.status
    if not market_open:
        return "market closed"
    problem = ms.quote_problem(quote, now, settings["option_stale_minutes"])
    if problem:
        return f"not executed: {problem}"
    sim = simulate_option_fill(side=order.side, order_type=order.order_type, units=float(order.quantity - order.filled_quantity), quote=quote,
                               settings=settings, limit=float(order.limit_price) if order.limit_price else None,
                               stop=float(order.stop_price) if order.stop_price else None)
    if not sim["filled"]:
        return sim["reason"]
    if order.side == "SELL":
        pos = session.scalar(select(PaperPosition).where(PaperPosition.account_id == acct.id, PaperPosition.ticker == order.ticker))
        held = float(pos.quantity) if pos else 0.0
        sim["quantity"] = min(sim["quantity"], held)
        if sim["quantity"] <= 0:
            ox.cancel(session, order, "No contracts held", now)
            session.commit()
            return "cancelled: no contracts held"
    qty = Decimal(str(sim["quantity"]))
    try:
        trade = pm.apply_fill(session, acct, order, qty, Decimal(str(sim["price"])), Decimal(str(quote["price"])), Decimal(str(sim["fees"])),
                              now, name=name, sector=sector, market=market)
    except (pm.InsufficientCash, pm.InsufficientShares) as exc:
        session.rollback()
        ox.cancel(session, order, str(exc), now, "REJECTED")
        activity(session, "order", f"Order #{order.id} rejected: {exc}", order.ticker, "warning", acct.id)
        return "rejected"
    before = order.filled_quantity
    order.filled_quantity = before + qty
    order.avg_fill_price = pm.price6((Decimal(order.avg_fill_price or 0) * before + trade.price * qty) / order.filled_quantity)
    order.status = "FILLED" if order.filled_quantity >= order.quantity else "PARTIALLY_FILLED"
    order.updated_at = now
    session.commit()
    pnl = f"; realized P/L ${trade.realized_pl:,.2f}" if trade.realized_pl is not None else ""
    activity(session, "fill", f"Simulated option fill: {order.side} {int(qty) // 100} contract(s) {order.ticker} @ {trade.price:.2f} "
             f"(bid {quote.get('bid')}, ask {quote.get('ask')}, commission ${trade.fees:,.2f}){pnl} [{order.status}]",
             order.ticker, account_id=acct.id, data={"trade_id": trade.id, "order_id": order.id})
    if order.order_type == "stop":
        activity(session, "exit", f"Option stop-loss triggered at {order.stop_price:.2f}", order.ticker, "warning", acct.id)
    elif order.order_type == "take_profit":
        activity(session, "exit", f"Option take-profit reached at {order.limit_price:.2f}", order.ticker, account_id=acct.id)
    ox.sync_protective_orders(session, acct, order.ticker, today, now)
    return order.status


def _expiry_close(data, underlying: str, expiry: date) -> float | None:
    try:
        bars = [b for b in data.get_bars(underlying, "1y") if b["date"] <= expiry.isoformat()]
    except Exception:
        return None
    if not bars or (expiry - date.fromisoformat(bars[-1]["date"])).days > 4:
        return None
    return float(bars[-1]["close"])  # unadjusted: strikes are in unadjusted dollars


def settle_expired(session: Session, acct, data, today: date, now: datetime) -> int:
    """Close options still held after expiry at intrinsic value (as if sold at the final close; not exercised into shares)."""
    n = 0
    for pos in list(pm.positions(session, acct)):
        if pos.asset_type != "option" or pos.expiry is None or pos.expiry >= today:
            continue
        close = _expiry_close(data, pos.underlying, pos.expiry)
        if close is None:
            activity(session, "position", f"Expired {pos.expiry}: waiting for the underlying's closing price to settle", pos.ticker, "warning", acct.id)
            continue
        k = float(pos.strike)
        intrinsic = max(0.0, close - k) if pos.option_right == "call" else max(0.0, k - close)
        for o in ox.open_orders(session, acct, pos.ticker):
            ox.cancel(session, o, "Option expired", now)
        session.commit()
        why = f"Expired {pos.expiry}: settled at intrinsic value {intrinsic:.2f} (underlying close {close:.2f}, strike {k:.2f})"
        order = ox.submit(session, acct, key=f"{acct.id}:{pos.ticker}:{pos.opened_at.isoformat()}:expiry", ticker=pos.ticker, side="SELL",
                          order_type="expiry", quantity=float(pos.quantity), session_date=today, now=now, strategy=pos.strategy, reason=why,
                          position_id=pos.id)
        if order is None:
            continue
        qty = pos.quantity
        trade = pm.apply_fill(session, acct, order, qty, Decimal(str(intrinsic)), Decimal(str(intrinsic)), Decimal(0), now, name=pos.name, sector=pos.sector)
        order.filled_quantity, order.avg_fill_price, order.status, order.updated_at = qty, trade.price, "FILLED", now
        session.commit()
        activity(session, "exit", why + f"; realized P/L ${trade.realized_pl:,.2f}", pos.ticker, account_id=acct.id)
        n += 1
    return n


# ------------------------------------------------------------------ risk (trader-risk and trader-budget rules)

def evaluate(*, s: dict, equity: float, cash: float, positions: list[dict], pending: list[dict], underlying: str, legs: list[dict],
             cost: float, agent_state: str, emergency: bool, entries_blocked: bool, market: dict, calendar: dict, orders_today: int,
             needs_model: bool, model_validated: bool, veto: list[str], crosscheck: dict | None, blocked: set[str], now: datetime,
             today: date, direction: str = "neutral", sector: str = "Unknown", vol: dict | None = None, live: dict | None = None) -> dict:
    """Every check, pass or fail. legs: [{"symbol", "kind": option|stock, "quote", "contracts"|"shares"}]. cost includes fees."""
    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    running = agent_state == "RUNNING" and not emergency
    check("agent_state", running, "Agent running" if running else f"Agent is {'in emergency stop' if emergency else agent_state}: no new positions")
    check("market_hours", market.get("trading_window", False), market.get("reason", ""))
    check("calendar_cross_check", calendar.get("agrees", True), calendar.get("detail", ""))
    check("daily_loss_limit", not entries_blocked, "Within the daily loss limit" if not entries_blocked else "Daily loss limit reached: entries paused today")
    check("blocked_ticker", underlying not in blocked, "Not on the blocked list" if underlying not in blocked else f"{underlying} is on the blocked list")
    if needs_model and s["require_validated_model"]:
        check("model_validated", model_validated, "Quant model passed walk-forward validation" if model_validated
              else "Quant model has not passed walk-forward validation: no model-based trades")
    if needs_model and live is not None:
        check("model_live", not live.get("blocked"), live.get("reason", ""))
    check("filing_veto", not veto, "No veto-level 8-K items in the last 3 days" if not veto else f"Recent 8-K: {', '.join(veto)}")
    for leg in legs:
        q = leg["quote"]
        if leg["kind"] == "option":
            problem = ms.quote_problem(q, now, s["option_stale_minutes"])
            check(f"price_data:{leg['symbol']}", problem is None, problem or f"Bid {q.get('bid')} / ask {q.get('ask')}")
            why = options.liquid(q, s) if problem is None else "no fresh quote"
            check(f"liquidity:{leg['symbol']}", why is None, why or f"Spread {options.spread_pct(q):.0%}, open interest {q.get('open_interest')}, volume {q.get('volume')}")
            p = options.parse_occ(leg["symbol"])
            dte = (p["expiry"] - today).days if p else -1
            check(f"expiry:{leg['symbol']}", dte > s["option_exit_dte"], f"{dte} days to expiry (exits at {s['option_exit_dte']})")
        else:
            problem = ms.quote_problem(q, now, s["stale_price_minutes"])
            check("price_data", problem is None, problem or "Fresh quote")
    if crosscheck is not None:
        check("second_source_price", crosscheck["ok"], crosscheck["detail"])
    names = {p["underlying"] for p in positions} | {p["underlying"] for p in pending}
    check("no_duplicate", underlying not in names, "No position or order in this name" if underlying not in names else f"Already exposed to {underlying}")
    check("max_open_positions", len(names) < s["max_open_positions"], f"{len(names)} of {s['max_open_positions']} names used")
    check("daily_order_limit", orders_today + len(legs) <= s["max_orders_per_day"], f"{orders_today} entry orders today (limit {s['max_orders_per_day']})")
    exposure = _exposure(positions, pending)
    if direction != "neutral":
        same = sum(1 for e in exposure.values() if e["direction"] == direction)
        check("max_same_direction", same < s["max_same_direction"],
              f"{same} of {s['max_same_direction']} names already bet the stock goes {direction}")
    if sector and sector != "Unknown":
        sec = sum(e["value"] for e in exposure.values() if e["sector"] == sector)
        check("max_sector_exposure", sec + cost <= equity * s["max_sector_pct"] + 0.01,
              f"{sector}: ${sec + cost:,.2f} after this trade (limit ${equity * s['max_sector_pct']:,.2f})")
    if vol is not None:
        iv, rv = vol.get("iv"), vol.get("rv")
        if not iv or not rv:
            check("option_price_vs_volatility", True, "Implied or realized volatility unavailable: check skipped")
        else:
            check("option_price_vs_volatility", iv <= s["max_iv_to_rv"] * rv,
                  f"Implied volatility {iv:.0%} vs {rv:.0%} realized over 20 days ({iv / rv:.2f}x, limit {s['max_iv_to_rv']:.2f}x)")
    invested = sum(p["value"] for p in positions) + sum(p["value"] for p in pending)
    premium = sum(p["cost"] for p in positions if p["kind"] == "option") + sum(p["value"] for p in pending if p["kind"] == "option")
    reserved = sum(p["value"] for p in pending)
    is_option = any(leg["kind"] == "option" for leg in legs)
    check("min_order_value", cost >= s["min_order_value"], f"${cost:,.2f} (minimum ${s['min_order_value']:,.0f})")
    check("max_position_size", cost <= equity * s["max_position_pct"] + 0.01, f"${cost:,.2f} of ${equity * s['max_position_pct']:,.2f} allowed per position")
    if is_option:
        check("max_options_premium", premium + cost <= equity * s["max_options_premium_pct"] + 0.01,
              f"Premium at risk ${premium + cost:,.2f} after this trade (limit ${equity * s['max_options_premium_pct']:,.2f})")
    check("cash_buffer", cash - reserved - cost >= equity * s["cash_buffer_pct"],
          f"Cash left ${cash - reserved - cost:,.2f} (buffer ${equity * s['cash_buffer_pct']:,.2f})")
    check("max_total_invested", invested + cost <= equity * s["max_invested_pct"] + 0.01,
          f"Invested ${invested + cost:,.2f} after this trade (limit ${equity * s['max_invested_pct']:,.2f})")
    failed = [c for c in checks if not c["passed"]]
    return {"approved": not failed, "checks": checks, "reason": "; ".join(c["detail"] for c in failed) if failed else "All risk checks passed"}


def budget(s: dict, equity: float, cash: float, reserved: float, conviction: float) -> float:
    """trader-budget: the per-trade risk budget scaled by conviction, never above the position cap or into the cash buffer."""
    return max(0.0, min(equity * s["risk_per_trade_pct"] * conviction, equity * s["max_position_pct"],
                        cash - reserved - equity * s["cash_buffer_pct"]))


# ------------------------------------------------------------------ monitor

def _direction(right: str | None) -> str:
    return "down" if right == "put" else "up"  # calls and stock bet on a rise


def _rows(session: Session, acct) -> tuple[list[dict], list[dict]]:
    pos = [{"ticker": p.ticker, "underlying": p.underlying or p.ticker, "kind": p.asset_type or "stock", "cost": float(p.cost_basis),
            "value": float(p.quantity * (p.last_price or p.avg_price)), "direction": _direction(p.option_right), "sector": p.sector or "Unknown"}
           for p in pm.positions(session, acct)]
    pending = []
    for o in ox.open_orders(session, acct, side="BUY"):
        b = json.loads(o.bracket_json or "{}")
        pending.append({"ticker": o.ticker, "underlying": b.get("underlying") or o.ticker, "kind": b.get("asset_type", "stock"),
                        "value": float((o.quantity - o.filled_quantity) * (o.limit_price or Decimal(0))),
                        "direction": _direction(b.get("right")), "sector": b.get("sector") or "Unknown"})
    return pos, pending


def _exposure(positions: list[dict], pending: list[dict]) -> dict[str, dict]:
    """Per underlying: value, sector and the bet (up, down, or neutral when it holds both calls and puts, as a straddle does)."""
    out: dict[str, dict] = {}
    for x in positions + pending:
        e = out.setdefault(x["underlying"], {"value": 0.0, "sector": x.get("sector") or "Unknown", "dirs": set()})
        e["value"] += x["value"]
        e["dirs"].add(x.get("direction", "up"))
    for e in out.values():
        e["direction"] = e["dirs"].pop() if len(e["dirs"]) == 1 else "neutral"
    return out


def realized_vol(fr: dict, days: int = 20) -> float | None:
    r = np.asarray(fr["ret1"][-days:], dtype=float)
    r = r[np.isfinite(r)]
    return float(r.std(ddof=1) * math.sqrt(252)) if len(r) >= days // 2 else None


def run_monitor(session: Session, data, now: datetime, state: str, emergency: bool, settings: dict | None = None,
                regime_info: dict | None = None, agent_id: int = 1) -> dict:
    s = settings or load(session, agent_id)
    acct = pm.ensure_account(session, agent_id)
    market = ms.market_status(now, s)
    today = ms.session_date(now)
    ox.expire_day_orders(session, acct, today, now)
    settle_expired(session, acct, data, today, now)
    tickers = sorted({p.ticker for p in pm.positions(session, acct)} | {o.ticker for o in ox.open_orders(session, acct)})
    quotes, liq = {}, {}
    for t in tickers:
        if options.is_option(t):
            quotes[t] = options.quote(t)
        else:
            try:
                quotes[t] = data.get_quote(t)
            except Exception as exc:
                quotes[t] = {"error": str(exc)}
            liq[t] = engine.liquidity(data, t)
    for p in pm.positions(session, acct):
        q = quotes.get(p.ticker) or {}
        if ms.quote_problem(q, now, 60 * 24 * 5) is None:
            p.last_price, p.last_price_at = pm.price6(q["price"]), now
    session.commit()
    v = pm.valuation(session, acct)
    start = pm.day_start_equity(session, acct, today)
    session.commit()
    if market["open"] and daily_loss_breached(v["equity"], start, s["daily_loss_limit_pct"]) and acct.entries_blocked_date != today:
        acct.entries_blocked_date = today
        session.commit()
        risk_event(session, "daily_loss_limit", f"Daily loss {daily_loss(v['equity'], start):.2%} reached the {s['daily_loss_limit_pct']:.0%} limit: "
                   "new positions paused for the rest of the session", acct.id, severity="critical")
    results = {}
    if not emergency and state in ("RUNNING", "PAUSED", "ERROR"):
        for o in ox.open_orders(session, acct):
            if o.side == "BUY" and state != "RUNNING":
                continue
            b = json.loads(o.bracket_json or "{}")
            pos = session.scalar(select(PaperPosition).where(PaperPosition.account_id == acct.id, PaperPosition.ticker == o.ticker))
            name, sector = (pos.name, pos.sector) if pos else (b.get("name", ""), b.get("sector", "Unknown"))
            if options.is_option(o.ticker):
                results[o.id] = execute_option(session, acct, o, quotes.get(o.ticker), s, now, today, market["open"], name, sector, regime_info)
            else:
                results[o.id] = ox.execute(session, acct, o, quotes.get(o.ticker), liq.get(o.ticker, {}), s, now, today, market["open"],
                                           name=name, sector=sector, market=regime_info)
    return {"market": market, "orders": results, "equity": str(pm.valuation(session, acct)["equity"])}


# ------------------------------------------------------------------ scan

def universe(session: Session, s: dict) -> list[str]:
    blocked = {t.strip().upper() for t in (s.get("blocked_tickers") or "").replace(",", " ").split() if t.strip()}
    return [t for t in ms.universe(session, s) if t not in blocked]


def upcoming_earnings(data, today: date, days: int, tickers: set[str]) -> dict[str, dict]:
    from .. import providers as P
    try:
        rows = P.market.get_earnings_calendar(today, today + timedelta(days=days))
    except Exception:
        return {}
    out = {}
    for r in rows:
        t = (r.get("symbol") or "").upper()
        if t in tickers and r.get("date"):
            d = date.fromisoformat(r["date"])
            if t not in out or d < date.fromisoformat(out[t]["date"]):
                out[t] = {"date": r["date"], "hour": r.get("hour") or "", "eps_estimate": r.get("epsEstimate")}
    return out


def scan(session: Session, data, now: datetime, s: dict, held: set[str]) -> dict:
    """Score the universe on daily bars and list candidate plays. Live quotes are checked later, per candidate."""
    today = ms.session_date(now)
    tickers = universe(session, s)
    try:
        bench, vix = data.get_bars("SPY", "2y"), data.get_bars("^VIX", "2y")
    except Exception:
        bench, vix = None, None
    bundle = model.load()
    congress = altdata.congress_trades(now) if s["use_congress_trades"] else {"by_ticker": {}}
    smart = altdata.smart_money() if s["use_13f"] else {"by_ticker": {}}
    cal = upcoming_earnings(data, today, s["earnings_lookahead_days"], set(tickers)) if s["trade_earnings_options"] else {}
    signals, frames, failures = {}, {}, 0
    for t in sorted(set(tickers) | held):
        try:
            fr = model.ticker_frame(data, t, "2y", bench, vix)
        except Exception:
            failures += 1
            continue
        if len(fr["dates"]) < 210:
            continue
        frames[t] = fr
        pr = model.predict_frame(fr) if bundle else None
        parts = combined_probability(pr["p_up"], s, None, congress["by_ticker"].get(t), smart["by_ticker"].get(t)) if pr else None
        feats = pr["features"] if pr else {}
        signals[t] = {"ticker": t, "p_model": pr["p_up"] if pr else None, "p": parts["final"] if parts else None, "parts": parts,
                      "p_market": pr["p_market"] if pr else None, "p_selection": pr["p_selection"] if pr else None,
                      "as_of": fr["dates"][-1], "earnings": cal.get(t), "congress": congress["by_ticker"].get(t),
                      "smart_money": smart["by_ticker"].get(t), "days_since_earnings": feats.get("days_since_earnings"),
                      "earnings_reaction": feats.get("earnings_reaction"), "rsi14": feats.get("rsi14"), "r21": feats.get("r21")}
    live = None
    if bundle:
        try:
            tracking.record(session, signals, bundle["trained_at"])
            tracking.resolve(session, frames, today)
            live = tracking.stats(session, s)
        except Exception as exc:  # scorekeeping must never stop trading decisions; the live check then reports unknown
            session.rollback()
            log.exception("quant live tracking failed")
            live = {"blocked": False, "reason": f"Live tracking unavailable ({type(exc).__name__})", "error": True}
    cands = []
    for t, sig in signals.items():
        if t in held:
            continue
        p = sig["p"]
        if s["trade_earnings_options"] and sig["earnings"]:
            ev = date.fromisoformat(sig["earnings"]["date"])
            if ev > today or (ev == today and sig["earnings"]["hour"] == "amc"):
                cands.append({"ticker": t, "play": "earnings", "score": 0.5 + (abs(p - 0.5) if p is not None else 0)})
                continue
        dse, react = sig["days_since_earnings"], sig["earnings_reaction"]
        if s["trade_pead_stocks"] and dse is not None and react is not None and 1 <= dse <= 5 and abs(react) * 100 >= s["pead_min_reaction_pct"]:
            cands.append({"ticker": t, "play": "pead" if react > 0 else "pead_put", "score": 0.3 + abs(react)})
            continue
        if s["trade_directional_options"] and p is not None and (p >= s["long_threshold"] or p <= s["short_threshold"]):
            cands.append({"ticker": t, "play": "directional", "score": abs(p - 0.5)})
    cands.sort(key=lambda c: -c["score"])
    out = {"ts": now.isoformat() + "Z", "model": {"loaded": bundle is not None, "validated": bool(bundle and bundle["validated"]),
                                                  "trained_at": bundle["trained_at"] if bundle else None},
           "live": live, "scanned": len(signals), "failures": failures, "candidates": cands[: s["max_candidates_per_cycle"]],
           "signals": sorted(signals.values(), key=lambda x: -(abs((x["p"] or 0.5) - 0.5))),
           "congress": {k: congress.get(k) for k in ("filings", "read", "unreadable", "since", "error")},
           "smart_money": {"funds": len(smart.get("funds", [])), "problems": smart.get("problems", [])[:3]}}
    return {**out, "_frames": frames}


# ------------------------------------------------------------------ cycle

def _entry_bracket(session: Session, acct, pos: PaperPosition) -> dict:
    o = session.scalar(select(PaperOrder).where(PaperOrder.account_id == acct.id, PaperOrder.ticker == pos.ticker, PaperOrder.side == "BUY",
                                                PaperOrder.decision_id == pos.entry_decision_id).order_by(PaperOrder.id.desc()))
    return json.loads(o.bracket_json or "{}") if o else {}


def _crosscheck(s: dict, ticker: str, price: float) -> dict | None:
    if not s["price_crosscheck"]:
        return None
    q2 = altdata.second_source_price(ticker)
    if q2 is None:
        return {"ok": True, "detail": "Second source (Finnhub) unavailable: check skipped"}
    gap = abs(q2["price"] / price - 1)
    return {"ok": gap <= s["price_crosscheck_pct"], "detail": f"Yahoo {price:.2f} vs Finnhub {q2['price']:.2f} ({gap:.1%} apart, limit {s['price_crosscheck_pct']:.0%})"}


def run_cycle(session: Session, data, now: datetime, state: str, emergency: bool, ai_review=None, agent_id: int = 1) -> dict:
    s = load(session, agent_id)
    acct = pm.ensure_account(session, agent_id)
    cycle_id = now.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    market = ms.market_status(now, s)
    today = ms.session_date(now)
    activity(session, "scan", f"Aggressive cycle {cycle_id} started ({market['reason']})", account_id=acct.id, data={"market": market})
    regime = ms.regime(data, now, s) if market["open"] else {"state": "unknown", "reasons": ["Market closed"], "problems": []}
    summary = {"cycle_id": cycle_id, "market": market, "regime": regime.get("state"), "exits": 0, "candidates": 0, "orders": 0, "rejected": 0}
    run_monitor(session, data, now, state, emergency, s, regime, agent_id=agent_id)

    held = {p.underlying or p.ticker for p in pm.positions(session, acct)} | {json.loads(o.bracket_json or "{}").get("underlying") or o.ticker
                                                                                for o in ox.open_orders(session, acct, side="BUY")}
    sc = scan(session, data, now, s, held)
    frames = sc.pop("_frames")
    last_scan[agent_id] = sc
    signals = {x["ticker"]: x for x in sc["signals"]}

    # ---- exits: deterministic, allowed while paused
    if market["open"] and not emergency and state in ("RUNNING", "PAUSED", "ERROR"):
        v = pm.valuation(session, acct)
        equity = float(v["equity"])
        for pos in list(pm.positions(session, acct)):
            reason, is_opt = None, pos.asset_type == "option"
            if is_opt:
                quote = options.quote(pos.ticker)
                dte = (pos.expiry - today).days if pos.expiry else 0
                b = _entry_bracket(session, acct, pos)
                ex = b.get("exit_after")
                sig = signals.get(pos.underlying or "")
                if dte <= s["option_exit_dte"]:
                    reason = f"{dte} days to expiry: closing before expiry"
                elif ex and (today > date.fromisoformat(ex) or (today == date.fromisoformat(ex) and b.get("event_hour") == "bmo")):
                    reason = "Earnings released: closing the event trade"
                elif pos.strategy == "directional" and sig and sig.get("p") is not None and (
                        (pos.option_right == "call" and sig["p"] < 0.5) or (pos.option_right == "put" and sig["p"] > 0.5)):
                    reason = f"Model view flipped (probability of a rise now {sig['p']:.2f})"
                qty, stale = float(pos.quantity), s["option_stale_minutes"]
            else:
                try:
                    quote = data.get_quote(pos.ticker)
                except Exception as exc:
                    quote = {"error": str(exc)}
                days = (now - pos.opened_at).days
                value = float(pos.quantity * (pos.last_price or pos.avg_price))
                qty = float(pos.quantity)
                if days >= s["pead_hold_days"]:
                    reason = f"Holding period limit reached ({days} days)"
                elif equity and value / equity > s["max_position_pct"] + 0.05 and quote.get("price"):
                    excess = value - equity * s["max_position_pct"]  # trader-rebalance: trim back to the cap past a 5-point band
                    qty = math.floor(excess / float(quote["price"]) * 1e8) / 1e8
                    reason = f"Rebalance: {value / equity:.1%} of equity is past the {s['max_position_pct']:.0%} cap plus a 5-point band" if qty > 0 else None
                stale = s["stale_price_minutes"]
            if reason is None:
                continue
            problem = ms.quote_problem(quote, now, stale)
            d = engine._decision(session, acct, cycle_id, now, ticker=pos.ticker, action="SELL", outcome="rejected" if problem else "submitted",
                                 strategy=pos.strategy, price=pm.price6(quote["price"]) if quote.get("price") else None, proposed_quantity=Decimal(str(qty)),
                                 market=regime, rationale=reason, rejection_reason=problem)
            if problem:
                activity(session, "exit", f"Exit signal ({reason}) but not executed: {problem}", pos.ticker, "warning", acct.id)
                continue
            live_state, live_emergency = engine.live_permission(session, agent_id)
            if live_emergency or live_state == "STOPPED":
                break
            full = qty >= float(pos.quantity)
            if full:
                for o in ox.open_orders(session, acct, pos.ticker, "SELL"):
                    ox.cancel(session, o, "Replaced by strategy exit", now)
                session.commit()
            activity(session, "signal", f"Sell signal: {reason}", pos.ticker, account_id=acct.id)
            order = ox.submit(session, acct, key=f"{acct.id}:{pos.ticker}:{pos.opened_at.isoformat()}:exit:{today}:{'all' if full else 'trim'}",
                              ticker=pos.ticker, side="SELL", order_type="market", quantity=qty, session_date=today, now=now, strategy=pos.strategy,
                              reason=reason, decision_id=d.id, position_id=pos.id)
            if order:
                summary["exits"] += 1
                if is_opt:
                    execute_option(session, acct, order, quote, s, now, today, True, pos.name, pos.sector, regime)
                else:
                    ox.execute(session, acct, order, quote, engine.liquidity(data, pos.ticker), s, now, today, True, pos.name, pos.sector, regime)

    # ---- entries
    acct = pm.active_account(session, agent_id)
    blocked_today = acct.entries_blocked_date == today
    calendar = altdata.calendar_check(now, market["open"])
    if state != "RUNNING" or emergency or not market["trading_window"] or blocked_today or not calendar["agrees"]:
        why = ("emergency stop" if emergency else f"agent {state}" if state != "RUNNING" else "daily loss limit reached" if blocked_today
               else calendar["detail"] if not calendar["agrees"] else market["reason"])
        engine._finish(session, acct, now, today, summary, f"No new entries ({why})")
        return summary
    if s["regime_filter"] and regime.get("state") == "risk_off":
        engine._finish(session, acct, now, today, summary, f"No new entries (market regime risk-off: {', '.join(regime.get('reasons', []))})")
        return summary

    summary["candidates"] = len(sc["candidates"])
    activity(session, "scan", f"Scored {sc['scanned']} tickers with the quant model "
             f"({'validated' if sc['model']['validated'] else 'NOT validated' if sc['model']['loaded'] else 'no model trained yet'}): "
             f"{len(sc['candidates'])} candidate plays", account_id=acct.id, data={"top": sc["candidates"][:10]})
    blocked = {t.strip().upper() for t in (s.get("blocked_tickers") or "").replace(",", " ").split() if t.strip()}
    placed = 0
    orders_today = session.scalar(select(func.count(PaperOrder.id)).where(PaperOrder.account_id == acct.id, PaperOrder.side == "BUY",
                                                                          PaperOrder.session_date == today)) or 0
    for cand in sc["candidates"]:
        if placed >= s["max_new_orders_per_cycle"]:
            break
        t, play = cand["ticker"], cand["play"]
        sig = signals[t]
        try:
            uq = data.get_quote(t)
        except Exception as exc:
            uq = {"error": str(exc)}
        uproblem = ms.quote_problem(uq, now, s["stale_price_minutes"])
        news = altdata.news_signal(t, now) if s["use_news"] else None
        pr = None
        if not uproblem and model.load():
            try:
                pr = model.predict(data, t, uq, today)
            except Exception:
                pr = None
        parts = combined_probability(pr["p_up"], s, news, sig["congress"], sig["smart_money"]) if pr else sig["parts"]
        p = parts["final"] if parts else None
        sector, name = ms.sector_of(session, t, data)
        legs, needs_model, conviction, rationale, bracket_extra, kind = [], False, 1.0, "", {}, "option"
        exit_text = ""
        why_not = uproblem
        if not why_not and play == "directional":
            needs_model = True
            if p is None or not (p >= s["long_threshold"] or p <= s["short_threshold"]):
                why_not = f"Signal faded at the live price (probability {p if p is None else round(p, 3)})"
            else:
                right = "call" if p >= s["long_threshold"] else "put"
                c, why = options.pick_contract(t, right, today, s)
                why_not = why or None
                if c:
                    legs = [{"symbol": c["symbol"], "kind": "option", "quote": {**c, "price": (c["bid"] + c["ask"]) / 2}, "right": right, "c": c}]
                    conviction = max(0.5, min(1.5, abs(p - 0.5) / 0.1))
                    rationale = f"Quant model: {p:.0%} chance {t} is higher in 5 trading days ({_parts_text(parts)}): buy a {right}"
        elif not why_not and play == "earnings":
            ev = date.fromisoformat(sig["earnings"]["date"])
            im = options.implied_move(t, ev, today, s)
            moves = earnings_moves(frames[t], altdata.earnings_dates(t))
            typical = statistics.median(moves) if len(moves) >= 4 else None
            bracket_extra = {"exit_after": ev.isoformat(), "event_hour": sig["earnings"]["hour"]}
            if im is None or typical is None:
                why_not = "No implied move" if im is None else f"Only {len(moves)} past earnings reactions on record"
            elif typical >= s["straddle_edge"] * im["implied_move"]:
                play = "earnings_straddle"
                legs = [{"symbol": im["call"]["symbol"], "kind": "option", "quote": {**im["call"], "price": _mid(im["call"])}, "right": "call", "c": im["call"]},
                        {"symbol": im["put"]["symbol"], "kind": "option", "quote": {**im["put"], "price": _mid(im["put"])}, "right": "put", "c": im["put"]}]
                rationale = (f"Earnings {ev} ({sig['earnings']['hour'] or 'time unknown'}): typical move {typical:.1%} (median of {len(moves)}) vs "
                             f"{im['implied_move']:.1%} priced in: buy the {im['strike']:g} straddle expiring {im['expiry']}")
            elif p is not None and (p >= s["long_threshold"] or p <= s["short_threshold"]):
                needs_model, play = True, "earnings_directional"
                right = "call" if p >= s["long_threshold"] else "put"
                c, why = options.pick_contract(t, right, today, s, on_or_after=ev + timedelta(days=1))
                why_not = why or None
                if c:
                    legs = [{"symbol": c["symbol"], "kind": "option", "quote": {**c, "price": _mid(c)}, "right": right, "c": c}]
                    rationale = f"Earnings {ev}: options price in {im['implied_move']:.1%} vs typical {typical:.1%}; model {p:.0%} ({_parts_text(parts)}): buy a {right}"
            else:
                why_not = f"No edge: typical move {typical:.1%} vs {im['implied_move']:.1%} priced in, and no strong model view"
        elif not why_not and play in ("pead", "pead_put"):
            last = ms.latest_earnings(data, t, now)
            surprise = last.get("surprise_pct") if last else None
            react = sig["earnings_reaction"]
            bracket_extra = {"surprise_pct": surprise, "reaction": react}
            if surprise is None:
                why_not = "No EPS surprise on record for the latest quarter"
            elif play == "pead" and surprise < s["pead_min_surprise_pct"]:
                why_not = f"EPS surprise {surprise:.1f}% below {s['pead_min_surprise_pct']:.0f}%"
            elif play == "pead_put" and surprise > -s["pead_min_surprise_pct"]:
                why_not = f"EPS surprise {surprise:.1f}% is not a miss of {s['pead_min_surprise_pct']:.0f}% or more"
            elif pr and sig and p is not None and ((play == "pead" and p < 0.5) or (play == "pead_put" and p > 0.5)):
                why_not = f"Quant model disagrees (probability of a rise {p:.2f})"
            elif play == "pead":
                scr = altdata.screen_company(t)
                if not scr["passed"]:
                    why_not = "Screen failed: " + "; ".join(scr["fails"])
                else:
                    kind = "stock"
                    legs = [{"symbol": t, "kind": "stock", "quote": uq}]
                    rationale = f"Post-earnings drift: EPS surprise {surprise:+.1f}%, reaction {react:+.1%}; screen passed ({'; '.join(scr['passes']) or 'no data'})"
            else:
                c, why = options.pick_contract(t, "put", today, s)
                why_not = why or None
                if c:
                    legs = [{"symbol": c["symbol"], "kind": "option", "quote": {**c, "price": _mid(c)}, "right": "put", "c": c}]
                    rationale = f"Post-earnings drift after a miss: EPS surprise {surprise:+.1f}%, reaction {react:+.1%}: buy a put"
        # ---- size, check, decide
        v = pm.valuation(session, acct)
        equity, cash = float(v["equity"]), float(acct.cash)
        positions, pending = _rows(session, acct)
        reserved = sum(x["value"] for x in pending)
        room = budget(s, equity, cash, reserved, conviction)
        cost, qty = 0.0, 0
        if legs and kind == "option":
            unit = sum(leg["quote"]["ask"] * 100 + s["commission_per_contract"] for leg in legs)
            qty = int(room // unit) if unit > 0 else 0
            cost = qty * unit
            for leg in legs:
                leg["contracts"] = qty
            exit_text = (f"Stop-loss at -{s['option_stop_loss_pct']:.0%} of premium, take-profit at +{s['option_take_profit_pct']:.0%}, "
                         f"closed {s['option_exit_dte']} days before expiry" + (f", or after earnings on {bracket_extra['exit_after']}" if bracket_extra.get("exit_after") else "")
                         + (", or when the model view flips" if play == "directional" else ""))
        elif legs:
            price = float(uq["price"])
            atr = (frames[t]["X"][-1][list(model.FEATURES).index("atr_pct")] * price) if t in frames else None
            stop = price - s["stop_atr_multiple"] * atr if atr and math.isfinite(atr) else price * 0.92
            take = price + s["take_profit_atr_multiple"] * atr if atr and math.isfinite(atr) else price * 1.16
            value = min(room, equity * s["risk_per_trade_pct"] * price / max(price - stop, price * 0.01))
            qty = math.floor(value / price * 1e8) / 1e8 if s["fractional_shares"] else math.floor(value / price)
            cost = qty * price
            bracket_extra.update(stop=round(stop, 4), take_profit=round(take, 4))
            exit_text = f"Stop-loss {stop:.2f}, take-profit {take:.2f}, time limit {s['pead_hold_days']} days"
        direction = "neutral" if play == "earnings_straddle" else _direction(legs[0].get("right") if legs else None)
        vol = None
        if legs and kind == "option" and play in ("directional", "pead_put"):  # earnings options are priced against the event instead
            vol = {"iv": legs[0]["quote"].get("iv"), "rv": realized_vol(frames[t]) if t in frames else None}
        news_veto = (news or {}).get("veto") or []
        cross = _crosscheck(s, t, float(uq["price"])) if legs and not uproblem else None
        risk = evaluate(s=s, equity=equity, cash=cash, positions=positions, pending=pending, underlying=t, legs=legs, cost=cost, agent_state=state,
                        emergency=emergency, entries_blocked=acct.entries_blocked_date == today, market=market, calendar=calendar,
                        orders_today=orders_today, needs_model=needs_model, model_validated=bool(sc["model"]["validated"]), veto=news_veto,
                        crosscheck=cross, blocked=blocked, now=now, today=today, direction=direction, sector=sector, vol=vol,
                        live=sc.get("live")) if legs else None
        approved = bool(risk and risk["approved"] and qty > 0)
        reason = why_not or (risk["reason"] if risk and not risk["approved"] else "Budget too small for one contract or share" if qty <= 0 else None)
        dec_ticker = legs[0]["symbol"] if legs else t
        d = engine._decision(session, acct, cycle_id, now, ticker=dec_ticker, action="BUY", outcome="submitted" if approved else "rejected",
                             strategy=play, signal_strength=p, price=pm.price6(legs[0]["quote"]["price"]) if legs and legs[0]["quote"].get("price") else None,
                             proposed_quantity=Decimal(str(qty * (100 if kind == "option" else 1))) if legs else None,
                             proposed_value=Decimal(str(round(cost, 2))) if legs else None,
                             indicators={"signal": parts, "underlying": t, "underlying_price": uq.get("price"), "legs": [
                                 {k: leg["quote"].get(k) for k in ("symbol", "strike", "expiry", "bid", "ask", "volume", "open_interest", "iv")} for leg in legs],
                                 "realized_vol": vol.get("rv") if vol else None,
                                 "rsi14": sig.get("rsi14"), "r21": sig.get("r21"), "earnings": sig.get("earnings"),
                                 "congress": sig.get("congress"), "smart_money": sig.get("smart_money")},
                             fundamentals=altdata.screen_metrics(t), news=(news or {}).get("top", []), risk=risk["checks"] if risk else [],
                             market=regime, rationale=rationale or f"{PLAY_NAMES.get(play, play)} candidate for {t}", exit_conditions=exit_text,
                             rejection_reason=None if approved else reason)
        if not approved:
            summary["rejected"] += 1
            activity(session, "risk", f"{PLAY_NAMES.get(play, play)} for {t} not taken: {reason}", t, "warning" if risk else "info", acct.id,
                     data={"decision_id": d.id})
            continue
        now_state, now_emergency = engine.live_permission(session, agent_id)
        if now_state != "RUNNING" or now_emergency:
            activity(session, "agent", f"Entry for {t} abandoned: agent is now {'in emergency stop' if now_emergency else now_state}", t, "warning", acct.id)
            break
        for leg in legs:
            if leg["kind"] == "option":
                c = leg["c"]
                ask = leg["quote"]["ask"]
                bracket = {"asset_type": "option", "underlying": t, "right": leg["right"], "strike": c["strike"], "expiry": c["expiry"],
                           "stop": round(ask * (1 - s["option_stop_loss_pct"]), 4), "take_profit": round(ask * (1 + s["option_take_profit_pct"]), 4),
                           "sector": sector, "name": f"{name} {c['strike']:g} {leg['right']} {c['expiry']}", "play": play, **bracket_extra}
                if bracket["stop"] <= 0.01:
                    bracket.pop("stop")
                order = ox.submit(session, acct, key=f"{acct.id}:{today}:{leg['symbol']}:BUY", ticker=leg["symbol"], side="BUY", order_type="limit",
                                  quantity=leg["contracts"] * 100, session_date=today, now=now, strategy=play, reason=rationale, decision_id=d.id,
                                  limit=ask, bracket=bracket)
                if order:
                    orders_today += 1
                    execute_option(session, acct, order, leg["quote"], s, now, today, True, bracket["name"], sector, regime)
            else:
                limit = float(uq["price"]) * (1 + s["entry_limit_offset_bps"] / 1e4)
                order = ox.submit(session, acct, key=f"{acct.id}:{today}:{t}:BUY", ticker=t, side="BUY", order_type="limit", quantity=qty,
                                  session_date=today, now=now, strategy=play, reason=rationale, decision_id=d.id, limit=limit,
                                  bracket={"stop": bracket_extra["stop"], "take_profit": bracket_extra["take_profit"], "sector": sector, "name": name,
                                           "underlying": t, "asset_type": "stock", "play": play})
                if order:
                    orders_today += 1
                    ox.execute(session, acct, order, uq, engine.liquidity(data, t), s, now, today, True, name, sector, regime)
        placed += 1
        summary["orders"] += len(legs)
        activity(session, "position", f"{PLAY_NAMES.get(play, play)} opened in {t}: {rationale}", t, account_id=acct.id)
    engine._finish(session, acct, now, today, summary, f"{summary['orders']} orders placed, {summary['rejected']} candidates rejected")
    return summary


def _mid(c: dict) -> float:
    return (c["bid"] + c["ask"]) / 2 if c.get("bid") else c["ask"] / 2


def _parts_text(parts: dict | None) -> str:
    if not parts:
        return "no model"
    names = {"model": "model", "news": "news", "congress": "Congress trades", "smart_money": "13F funds"}
    return ", ".join(f"{names[k]} {v:+.2f}" if k != "model" else f"model {v:.2f}" for k, v in parts.items() if k != "final")
