"""Agent configuration: defaults, validation, persistence in paper_agent_settings (row id=1)."""
from __future__ import annotations

import json
from decimal import Decimal

from sqlalchemy.orm import Session

from ..fin_models import utcnow
from .models import PaperAgentSettings

STARTING_BALANCE = Decimal("100000")

# Fixed by design: this is a cash-only, long-only equity simulator.
FIXED = {"margin": False, "short_selling": False, "options_trading": False, "execution": "simulated", "currency": "USD"}

# key: (default, min, max)   numbers are fractions unless the name says otherwise
NUMERIC = {
    "scan_interval_minutes": (5, 1, 120),
    "monitor_interval_seconds": (60, 15, 3600),
    "max_position_pct": (0.10, 0.01, 0.5),
    "max_sector_pct": (0.25, 0.05, 1.0),
    "max_invested_pct": (0.80, 0.05, 1.0),
    "risk_per_trade_pct": (0.01, 0.001, 0.05),
    "daily_loss_limit_pct": (0.03, 0.005, 0.2),
    "max_open_positions": (10, 1, 50),
    "stop_atr_multiple": (2.0, 0.5, 10),
    "take_profit_atr_multiple": (4.0, 0.5, 20),
    "commission_per_share": (0.0, 0, 0.05),
    "commission_min": (0.0, 0, 20),
    "half_spread_bps": (2.0, 0, 100),
    "slippage_bps": (3.0, 0, 100),
    "max_participation": (0.01, 0.0001, 0.2),       # max fill per check as a fraction of 20-day average volume
    "stale_price_minutes": (20, 1, 240),
    "min_avg_dollar_volume": (20_000_000, 0, 1e11),
    "min_order_value": (200, 1, 100_000),
    "max_new_orders_per_cycle": (3, 0, 20),
    "max_ai_calls_per_day": (40, 0, 1000),
    "ai_min_confidence": (0.55, 0, 1),
    "vix_risk_off": (30, 10, 90),
    "entry_limit_offset_bps": (15, 0, 200),
    "rejection_cooldown_minutes": (60, 0, 1440),
    "trade_start_minutes_after_open": (15, 0, 180),
    "trade_stop_minutes_before_close": (15, 0, 180),
}
BOOLEAN = {"fractional_shares": False, "require_ai_review": True, "regime_filter": True, "include_watchlists": True, "include_etfs": True}
TEXT = {"extra_tickers": ""}
INTEGERS = {"scan_interval_minutes", "monitor_interval_seconds", "max_open_positions", "max_new_orders_per_cycle", "max_ai_calls_per_day",
            "rejection_cooldown_minutes", "trade_start_minutes_after_open", "trade_stop_minutes_before_close", "stale_price_minutes"}

DEFAULTS = {**{k: v[0] for k, v in NUMERIC.items()}, **BOOLEAN, **TEXT}


def validate(changes: dict) -> dict:
    out = {}
    for key, value in changes.items():
        if key in NUMERIC:
            _, lo, hi = NUMERIC[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{key} must be a number")
            if not lo <= value <= hi:
                raise ValueError(f"{key} must be between {lo} and {hi}")
            out[key] = int(value) if key in INTEGERS else float(value)
        elif key in BOOLEAN:
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be true or false")
            out[key] = value
        elif key in TEXT:
            if not isinstance(value, str) or len(value) > 2000:
                raise ValueError(f"{key} must be text (max 2000 characters)")
            out[key] = value
        elif key in FIXED:
            raise ValueError(f"{key} is fixed: margin, short selling and options are disabled in this simulator")
        else:
            raise ValueError(f"Unknown setting {key}")
    return out


def agent_row(session: Session) -> PaperAgentSettings:
    row = session.get(PaperAgentSettings, 1)
    if row is None:
        row = PaperAgentSettings(id=1, state="STOPPED", settings_json=json.dumps(DEFAULTS))
        session.add(row)
        session.commit()
    return row


def load(session: Session) -> dict:
    stored = json.loads(agent_row(session).settings_json or "{}")
    return {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}


def save(session: Session, changes: dict) -> dict:
    row = agent_row(session)
    merged = {**load(session), **validate(changes)}
    if merged["take_profit_atr_multiple"] <= 0 or merged["stop_atr_multiple"] <= 0:
        raise ValueError("Stop and take-profit multiples must be positive")
    row.settings_json, row.updated_at = json.dumps(merged), utcnow()
    session.commit()
    return merged
