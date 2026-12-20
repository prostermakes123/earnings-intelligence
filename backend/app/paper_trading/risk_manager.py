"""Deterministic risk controls. Pure functions: no I/O, no AI. Every check is reported, pass or fail."""
from __future__ import annotations

import math
from decimal import Decimal


def daily_loss(equity: Decimal, day_start: Decimal) -> float:
    return float((equity - day_start) / day_start) if day_start else 0.0


def daily_loss_breached(equity: Decimal, day_start: Decimal, limit: float) -> bool:
    return daily_loss(equity, day_start) <= -limit


def evaluate_entry(*, settings: dict, equity: float, cash: float, positions: list[dict], pending_buys: list[dict], ticker: str, sector: str,
                   price: float | None, atr: float | None, avg_volume: float | None, avg_dollar_volume: float | None,
                   quote_problem: str | None, agent_state: str, emergency: bool, entries_blocked: bool, market: dict,
                   regime_state: str, ai: dict | None, open_order_tickers: set[str]) -> dict:
    """Decide whether a BUY may be placed and how large. positions / pending_buys: [{ticker, sector, value}]."""
    s = settings
    checks: list[dict] = []

    def check(name: str, passed: bool, detail: str) -> bool:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})
        return passed

    check("agent_state", agent_state == "RUNNING" and not emergency,
          "Agent running" if agent_state == "RUNNING" and not emergency else f"Agent is {'in emergency stop' if emergency else agent_state}: no new positions")
    check("market_hours", market.get("trading_window", False), market.get("reason", ""))
    check("daily_loss_limit", not entries_blocked, "Within the daily loss limit" if not entries_blocked else "Daily loss limit reached: entries paused for this session")
    check("price_data", quote_problem is None, quote_problem or "Fresh quote")
    held = {p["ticker"] for p in positions}
    check("no_duplicate_position", ticker not in held, "No existing position" if ticker not in held else "Already holding this ticker")
    check("no_duplicate_order", ticker not in open_order_tickers, "No open order" if ticker not in open_order_tickers else "An order for this ticker is already open")
    n_open = len(held | {p["ticker"] for p in pending_buys})
    check("max_open_positions", n_open < s["max_open_positions"], f"{n_open} of {s['max_open_positions']} positions used")
    if s.get("regime_filter", True):
        check("market_regime", regime_state != "risk_off", f"Market regime: {regime_state}")
    liquid = avg_dollar_volume is not None and avg_dollar_volume >= s["min_avg_dollar_volume"]
    check("liquidity", liquid, f"20-day average dollar volume ${avg_dollar_volume or 0:,.0f} (minimum ${s['min_avg_dollar_volume']:,.0f})")
    if s.get("require_ai_review", True):
        approved = bool(ai and ai.get("valid") and ai.get("verdict") == "support" and ai.get("confidence", 0) >= s["ai_min_confidence"])
        detail = ("AI review supports the entry" if approved else
                  "AI review unavailable or invalid: no trade on incomplete reasoning" if not ai or not ai.get("valid") else
                  f"AI review verdict '{ai.get('verdict')}' at confidence {ai.get('confidence', 0):.2f} (needs 'support' >= {s['ai_min_confidence']})")
        check("ai_review", approved, detail)

    sizing: dict = {}
    if price and atr and math.isfinite(atr) and atr > 0 and equity > 0:
        stop = price - s["stop_atr_multiple"] * atr
        take_profit = price + s["take_profit_atr_multiple"] * atr
        per_share_risk = price - stop
        invested = sum(p["value"] for p in positions) + sum(p["value"] for p in pending_buys)
        sector_value = sum(p["value"] for p in positions + pending_buys if p["sector"] == sector)
        reserved = sum(p["value"] for p in pending_buys)
        cost_buffer = 1 + (s["half_spread_bps"] + s["slippage_bps"] + s["entry_limit_offset_bps"]) / 1e4
        caps = {
            "risk_per_trade": equity * s["risk_per_trade_pct"] / per_share_risk,
            "max_position_size": equity * s["max_position_pct"] / price,
            "max_total_invested": (equity * s["max_invested_pct"] - invested) / price,
            "max_sector_exposure": (equity * s["max_sector_pct"] - sector_value) / price,
            "available_cash": (cash - reserved) / (price * cost_buffer),
            "liquidity_cap": 0.05 * (avg_volume or 0),
        }
        qty = max(0.0, min(caps.values()))
        qty = math.floor(qty * 1e8) / 1e8 if s.get("fractional_shares") else math.floor(qty)
        binding = min(caps, key=caps.get)
        value = qty * price
        sizing = {"quantity": qty, "value": round(value, 2), "stop": round(stop, 4), "take_profit": round(take_profit, 4),
                  "binding_constraint": binding, "caps": {k: round(v, 4) for k, v in caps.items()}, "sector": sector,
                  "sector_exposure_after": round((sector_value + value) / equity, 4), "invested_after": round((invested + value) / equity, 4)}
        messages = {"max_sector_exposure": f"the proposed position would exceed the maximum sector exposure ({s['max_sector_pct']:.0%} for {sector})",
                    "max_total_invested": f"total invested capital would exceed {s['max_invested_pct']:.0%} of equity",
                    "available_cash": "available cash is insufficient", "max_position_size": "the position size limit leaves too little room",
                    "risk_per_trade": "the stop distance is too wide for the per-trade risk budget", "liquidity_cap": "average volume is too low"}
        check("position_sizing", value >= s["min_order_value"],
              f"{qty:g} shares (${value:,.2f}); limited by {binding.replace('_', ' ')}" if value >= s["min_order_value"]
              else f"Order below ${s['min_order_value']:,.0f} because {messages[binding]}")
    else:
        check("position_sizing", False, "Cannot size: price or ATR unavailable")
    failed = [c for c in checks if not c["passed"]]
    return {"approved": not failed, "checks": checks, "sizing": sizing,
            "reason": "; ".join(c["detail"] for c in failed) if failed else "All risk checks passed"}
