"""Agent configuration: defaults, validation, persistence in paper_agent_settings (row id=1)."""
from __future__ import annotations

import json
from decimal import Decimal

from sqlalchemy import select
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

# ---- the aggressive profile: long calls and puts, earnings plays, post-earnings drift stocks
AGGRESSIVE_FIXED = {"margin": False, "short_selling": False, "options_trading": "long calls and puts only (the most a trade can lose is its premium)",
                    "selling_options": False, "execution": "simulated", "currency": "USD"}
AGGRESSIVE_NUMERIC = {
    "scan_interval_minutes": (1, 1, 120),                 # every minute: the scheduler ticks every 15 s
    "monitor_interval_seconds": (15, 15, 3600),
    "risk_per_trade_pct": (0.03, 0.005, 0.10),          # option premium paid per trade, as a fraction of equity
    "max_position_pct": (0.08, 0.01, 0.30),             # largest single position at entry
    "max_options_premium_pct": (0.40, 0.05, 0.90),      # total premium at risk across open options
    "max_invested_pct": (0.85, 0.10, 0.95),
    "cash_buffer_pct": (0.10, 0.0, 0.50),               # trader-budget: always keep this much cash
    "daily_loss_limit_pct": (0.08, 0.01, 0.30),
    "max_open_positions": (12, 1, 40),
    "max_orders_per_day": (12, 1, 100),                 # trader-risk: daily order limit
    "max_same_direction": (5, 1, 40),                   # names betting the same way (calls and stock = up, puts = down; straddles neither)
    "max_sector_pct": (0.30, 0.05, 1.0),                # exposure to one sector, by value
    "max_iv_to_rv": (1.5, 0.5, 5.0),                    # skip calls/puts whose implied volatility is above this x the 20-day realized
    "live_min_days": (20, 5, 250),                      # trading days of resolved live forecasts before the live check can block
    "live_min_auc": (0.50, 0.40, 0.60),                 # block model trades when the live AUC falls below this
    "max_new_orders_per_cycle": (4, 0, 20),
    "min_order_value": (50, 1, 100_000),
    "long_threshold": (0.60, 0.50, 0.90),               # model probability of a rise needed for calls / stock
    "short_threshold": (0.40, 0.10, 0.50),              # ... and at most this for puts
    "option_min_dte": (7, 1, 120),
    "option_target_dte": (21, 2, 180),
    "option_max_dte": (45, 2, 365),
    "option_max_otm_pct": (0.05, 0.0, 0.30),
    "option_max_spread_pct": (0.20, 0.01, 1.0),         # (ask - bid) / mid
    "option_min_open_interest": (100, 0, 1_000_000),
    "option_min_volume": (10, 0, 1_000_000),
    "option_take_profit_pct": (1.0, 0.1, 10.0),         # +100% on the premium
    "option_stop_loss_pct": (0.5, 0.1, 1.0),            # -50% on the premium
    "option_exit_dte": (2, 0, 30),                      # close this many days before expiry
    "option_stale_minutes": (30, 1, 240),
    "commission_per_contract": (0.65, 0, 5),
    "earnings_lookahead_days": (5, 1, 14),
    "straddle_edge": (1.10, 0.5, 3.0),                  # buy a straddle when the typical earnings move >= this x the implied move
    "pead_min_surprise_pct": (5.0, 0, 100),
    "pead_min_reaction_pct": (3.0, 0, 50),
    "pead_hold_days": (20, 1, 120),
    "stop_atr_multiple": (2.0, 0.5, 10),
    "take_profit_atr_multiple": (4.0, 0.5, 20),
    "max_candidates_per_cycle": (8, 1, 40),
    "min_avg_dollar_volume": (50_000_000, 0, 1e11),
    "price_crosscheck_pct": (0.03, 0.005, 0.20),        # trader-alerts: Stooq second-source price check
    "vix_risk_off": (40, 10, 90),
    "commission_per_share": (0.0, 0, 0.05),
    "commission_min": (0.0, 0, 20),
    "half_spread_bps": (2.0, 0, 100),
    "slippage_bps": (5.0, 0, 100),
    "max_participation": (0.01, 0.0001, 0.2),
    "stale_price_minutes": (20, 1, 240),
    "entry_limit_offset_bps": (25, 0, 200),
    "trade_start_minutes_after_open": (15, 0, 180),
    "trade_stop_minutes_before_close": (20, 0, 180),
    "news_weight": (0.05, 0, 0.2),                      # largest probability shift from headline sentiment
    "congress_weight": (0.02, 0, 0.1),                  # per member buying (or selling) in the last 45 days
    "smart_money_weight": (0.01, 0, 0.05),              # per tracked 13F fund adding (or cutting)
}
AGGRESSIVE_BOOLEAN = {"trade_directional_options": True, "trade_earnings_options": True, "trade_pead_stocks": True, "require_validated_model": True,
                      "fractional_shares": True, "include_watchlists": True, "include_etfs": True, "use_news": True, "use_congress_trades": True,
                      "use_13f": True, "price_crosscheck": True, "regime_filter": False, "live_check": True}
AGGRESSIVE_TEXT = {"extra_tickers": "", "blocked_tickers": ""}
AGGRESSIVE_INTEGERS = {"scan_interval_minutes", "monitor_interval_seconds", "max_open_positions", "max_orders_per_day", "max_new_orders_per_cycle",
                       "option_min_dte", "option_target_dte", "option_max_dte", "option_exit_dte", "option_stale_minutes", "earnings_lookahead_days",
                       "pead_hold_days", "max_candidates_per_cycle", "stale_price_minutes", "trade_start_minutes_after_open",
                       "trade_stop_minutes_before_close", "option_min_open_interest", "option_min_volume", "max_same_direction", "live_min_days"}
AGGRESSIVE_DEFAULTS = {**{k: v[0] for k, v in AGGRESSIVE_NUMERIC.items()}, **AGGRESSIVE_BOOLEAN, **AGGRESSIVE_TEXT}

PROFILES = {
    "standard": {"numeric": NUMERIC, "boolean": BOOLEAN, "text": TEXT, "integers": INTEGERS, "defaults": DEFAULTS, "fixed": FIXED,
                 "label": "Standard: rule-based stock strategies with AI review"},
    "aggressive": {"numeric": AGGRESSIVE_NUMERIC, "boolean": AGGRESSIVE_BOOLEAN, "text": AGGRESSIVE_TEXT, "integers": AGGRESSIVE_INTEGERS,
                   "defaults": AGGRESSIVE_DEFAULTS, "fixed": AGGRESSIVE_FIXED,
                   "label": "Aggressive: quant-model options, earnings plays and post-earnings drift"},
}


def validate(changes: dict, profile: str = "standard") -> dict:
    sch = PROFILES[profile]
    NUMERIC, BOOLEAN, TEXT, INTEGERS, FIXED = sch["numeric"], sch["boolean"], sch["text"], sch["integers"], sch["fixed"]  # noqa: N806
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
            raise ValueError(f"{key} is fixed in this simulator: {FIXED[key]}")
        else:
            raise ValueError(f"Unknown setting {key}")
    return out


class UnknownAgent(LookupError):
    pass


def agent_row(session: Session, agent_id: int = 1) -> PaperAgentSettings:
    row = session.get(PaperAgentSettings, agent_id)
    if row is None:
        if agent_id != 1:
            raise UnknownAgent(f"No paper agent #{agent_id}")
        row = PaperAgentSettings(id=1, state="STOPPED", settings_json=json.dumps(DEFAULTS))
        session.add(row)
        session.commit()
    return row


def profile_of(session: Session, agent_id: int = 1) -> str:
    return agent_row(session, agent_id).profile or "standard"


def agents(session: Session) -> list[PaperAgentSettings]:
    agent_row(session, 1)
    return session.scalars(select(PaperAgentSettings).order_by(PaperAgentSettings.id)).all()


def create_agent(session: Session, name: str, profile: str) -> PaperAgentSettings:
    if profile not in PROFILES:
        raise ValueError(f"Unknown agent type {profile}: use {', '.join(PROFILES)}")
    name = (name or "").strip()
    if not name or len(name) > 120:
        raise ValueError("Give the agent a name (1 to 120 characters)")
    agent_row(session, 1)
    row = PaperAgentSettings(name=name, profile=profile, state="STOPPED", settings_json=json.dumps(PROFILES[profile]["defaults"]))
    session.add(row)
    session.commit()
    return row


def load(session: Session, agent_id: int = 1) -> dict:
    row = agent_row(session, agent_id)
    defaults = PROFILES[row.profile or "standard"]["defaults"]
    stored = json.loads(row.settings_json or "{}")
    return {**defaults, **{k: v for k, v in stored.items() if k in defaults}}


def save(session: Session, changes: dict, agent_id: int = 1) -> dict:
    row = agent_row(session, agent_id)
    profile = row.profile or "standard"
    merged = {**load(session, agent_id), **validate(changes, profile)}
    if profile == "aggressive":
        if merged["short_threshold"] >= merged["long_threshold"]:
            raise ValueError("The put threshold must be below the call threshold")
        if not merged["option_min_dte"] <= merged["option_target_dte"] <= merged["option_max_dte"]:
            raise ValueError("Option expiry days must satisfy minimum <= target <= maximum")
    if merged["take_profit_atr_multiple"] <= 0 or merged["stop_atr_multiple"] <= 0:
        raise ValueError("Stop and take-profit multiples must be positive")
    row.settings_json, row.updated_at = json.dumps(merged), utcnow()
    session.commit()
    return merged
