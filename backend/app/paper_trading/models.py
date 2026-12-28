"""Paper-trading tables. Independent of the personal portfolio tables: nothing here references them.

Money uses exact decimals; timestamps are naive UTC. History rows (orders, trades, decisions, logs, risk events,
snapshots) are append-only: they keep their account_id when an account is archived and are never rewritten.
"""
from __future__ import annotations

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint

from ..db import Base
from ..fin_models import utcnow

MONEY = Numeric(20, 4)
PRICE = Numeric(20, 6)
QTY = Numeric(24, 8)


class PaperAccount(Base):
    __tablename__ = "paper_trading_accounts"
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False, default="AI Paper Trading Agent")
    status = Column(String(16), nullable=False, default="active", index=True)  # active | archived
    agent_id = Column(Integer, nullable=False, default=1, server_default="1", index=True)  # the agent that trades it
    currency = Column(String(8), nullable=False, default="USD")
    starting_balance = Column(MONEY, nullable=False)
    cash = Column(MONEY, nullable=False)
    realized_pl = Column(MONEY, nullable=False, default=0)
    fees_paid = Column(MONEY, nullable=False, default=0)
    day_start_date = Column(Date, nullable=True)          # US/Eastern session date
    day_start_equity = Column(MONEY, nullable=True)
    entries_blocked_date = Column(Date, nullable=True)    # set when the daily loss limit is hit
    created_at = Column(DateTime, nullable=False, default=utcnow)
    archived_at = Column(DateTime, nullable=True)


class PaperAccountSnapshot(Base):
    __tablename__ = "paper_account_snapshots"
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, ForeignKey("paper_trading_accounts.id"), nullable=False, index=True)
    ts = Column(DateTime, nullable=False, default=utcnow, index=True)
    session_date = Column(Date, nullable=False, index=True)
    cash = Column(MONEY, nullable=False)
    positions_value = Column(MONEY, nullable=False)
    equity = Column(MONEY, nullable=False)
    priced = Column(Boolean, nullable=False, default=True)


class PaperPosition(Base):
    """Open positions only: a fully sold position is deleted; its history lives in paper_trades."""
    __tablename__ = "paper_positions"
    __table_args__ = (UniqueConstraint("account_id", "ticker", name="uq_paper_position"),)
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, ForeignKey("paper_trading_accounts.id"), nullable=False, index=True)
    ticker = Column(String(32), nullable=False)
    name = Column(String(255), nullable=False, default="")
    sector = Column(String(120), nullable=False, default="Unknown")
    quantity = Column(QTY, nullable=False)
    avg_price = Column(PRICE, nullable=False)        # cost basis per share, fees included
    cost_basis = Column(MONEY, nullable=False)
    stop_price = Column(PRICE, nullable=True)
    take_profit_price = Column(PRICE, nullable=True)
    strategy = Column(String(40), nullable=False)
    opened_at = Column(DateTime, nullable=False, default=utcnow)
    entry_decision_id = Column(Integer, nullable=True)
    last_price = Column(PRICE, nullable=True)
    last_price_at = Column(DateTime, nullable=True)
    asset_type = Column(String(8), nullable=False, default="stock", server_default="stock")  # stock | option
    underlying = Column(String(16), nullable=True)   # options: the stock; quantity is in units (100 units = 1 contract)
    option_right = Column(String(4), nullable=True)  # call | put
    strike = Column(PRICE, nullable=True)
    expiry = Column(Date, nullable=True)


class PaperOrder(Base):
    __tablename__ = "paper_orders"
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, ForeignKey("paper_trading_accounts.id"), nullable=False, index=True)
    idempotency_key = Column(String(200), nullable=False, unique=True)
    ticker = Column(String(32), nullable=False, index=True)
    side = Column(String(4), nullable=False)                 # BUY | SELL
    order_type = Column(String(16), nullable=False)          # market | limit | stop | take_profit
    time_in_force = Column(String(4), nullable=False, default="day")  # day | gtc
    quantity = Column(QTY, nullable=False)
    filled_quantity = Column(QTY, nullable=False, default=0)
    limit_price = Column(PRICE, nullable=True)
    stop_price = Column(PRICE, nullable=True)
    avg_fill_price = Column(PRICE, nullable=True)
    status = Column(String(20), nullable=False, default="PENDING", index=True)
    reject_reason = Column(Text, nullable=True)
    strategy = Column(String(40), nullable=False, default="")
    reason = Column(Text, nullable=False, default="")
    decision_id = Column(Integer, nullable=True)
    position_id = Column(Integer, nullable=True)             # for exit orders
    bracket_json = Column(Text, nullable=False, default="{}")  # entry orders: stop/take-profit levels for the position
    session_date = Column(Date, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)
    updated_at = Column(DateTime, nullable=False, default=utcnow)


class PaperTrade(Base):
    """One simulated fill. Never updated after insert."""
    __tablename__ = "paper_trades"
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, ForeignKey("paper_trading_accounts.id"), nullable=False, index=True)
    order_id = Column(Integer, ForeignKey("paper_orders.id"), nullable=False, index=True)
    ticker = Column(String(32), nullable=False, index=True)
    name = Column(String(255), nullable=False, default="")
    side = Column(String(4), nullable=False)
    order_type = Column(String(16), nullable=False)
    quantity = Column(QTY, nullable=False)
    price = Column(PRICE, nullable=False)                # simulated fill price
    reference_price = Column(PRICE, nullable=False)      # quote used as the input to the simulation
    gross_value = Column(MONEY, nullable=False)
    fees = Column(MONEY, nullable=False, default=0)
    slippage_cost = Column(MONEY, nullable=False, default=0)  # spread + slippage vs the reference price
    realized_pl = Column(MONEY, nullable=True)           # SELL fills only
    strategy = Column(String(40), nullable=False, default="")
    entry_at = Column(DateTime, nullable=True)
    exit_at = Column(DateTime, nullable=True)
    executed_at = Column(DateTime, nullable=False, default=utcnow, index=True)
    reasoning = Column(Text, nullable=False, default="")
    market_conditions_json = Column(Text, nullable=False, default="{}")
    decision_id = Column(Integer, nullable=True)
    status = Column(String(20), nullable=False, default="FILLED")


class PaperTradeDecision(Base):
    """Every evaluated BUY/SELL/HOLD, including rejected ones."""
    __tablename__ = "paper_trade_decisions"
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, ForeignKey("paper_trading_accounts.id"), nullable=False, index=True)
    cycle_id = Column(String(40), nullable=False, default="")
    ts = Column(DateTime, nullable=False, default=utcnow, index=True)
    ticker = Column(String(32), nullable=False, index=True)
    action = Column(String(4), nullable=False)          # BUY | SELL | HOLD
    outcome = Column(String(20), nullable=False)        # submitted | rejected | hold | skipped
    strategy = Column(String(40), nullable=False, default="")
    signal_strength = Column(Float, nullable=True)
    price = Column(PRICE, nullable=True)
    proposed_quantity = Column(QTY, nullable=True)
    proposed_value = Column(MONEY, nullable=True)
    indicators_json = Column(Text, nullable=False, default="{}")
    fundamentals_json = Column(Text, nullable=False, default="{}")
    news_json = Column(Text, nullable=False, default="[]")
    ai_json = Column(Text, nullable=False, default="null")
    risk_json = Column(Text, nullable=False, default="[]")
    market_json = Column(Text, nullable=False, default="{}")
    rationale = Column(Text, nullable=False, default="")
    exit_conditions = Column(Text, nullable=False, default="")
    rejection_reason = Column(Text, nullable=True)


class PaperAgentSettings(Base):
    """One row per agent (id=1 is the original agent): state and configuration."""
    __tablename__ = "paper_agent_settings"
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False, default="AI Paper Trading Agent", server_default="AI Paper Trading Agent")
    profile = Column(String(20), nullable=False, default="standard", server_default="standard")  # standard | aggressive
    state = Column(String(12), nullable=False, default="STOPPED")
    emergency_stop = Column(Boolean, nullable=False, default=False)
    settings_json = Column(Text, nullable=False, default="{}")
    last_cycle_at = Column(DateTime, nullable=True)
    last_monitor_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    consecutive_errors = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime, nullable=False, default=utcnow)


class PaperAgentLog(Base):
    __tablename__ = "paper_agent_logs"
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, nullable=True, index=True)
    ts = Column(DateTime, nullable=False, default=utcnow, index=True)
    category = Column(String(24), nullable=False, index=True)
    level = Column(String(8), nullable=False, default="info")
    ticker = Column(String(32), nullable=True)
    message = Column(Text, nullable=False)
    data_json = Column(Text, nullable=False, default="{}")


class PaperStrategy(Base):
    __tablename__ = "paper_strategies"
    key = Column(String(40), primary_key=True)
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=False, default="")
    enabled = Column(Boolean, nullable=False, default=True)
    weight = Column(Float, nullable=False, default=1.0)
    params_json = Column(Text, nullable=False, default="{}")
    weight_updated_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=utcnow)


class PaperStrategyPerformance(Base):
    """Strategy evaluations: live (closed paper trades) and historical (rule simulation on past prices)."""
    __tablename__ = "paper_strategy_performance"
    id = Column(Integer, primary_key=True)
    ts = Column(DateTime, nullable=False, default=utcnow, index=True)
    strategy = Column(String(40), nullable=False, index=True)
    source = Column(String(12), nullable=False)          # live | historical
    trades = Column(Integer, nullable=False, default=0)
    win_rate = Column(Float, nullable=True)
    profit_factor = Column(Float, nullable=True)
    expectancy = Column(Float, nullable=True)            # mean return per trade (fraction)
    weight_before = Column(Float, nullable=True)
    weight_after = Column(Float, nullable=True)
    note = Column(Text, nullable=False, default="")
    details_json = Column(Text, nullable=False, default="{}")


class PaperRiskEvent(Base):
    __tablename__ = "paper_risk_events"
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, nullable=True, index=True)
    ts = Column(DateTime, nullable=False, default=utcnow, index=True)
    kind = Column(String(40), nullable=False, index=True)
    severity = Column(String(8), nullable=False, default="warning")
    ticker = Column(String(32), nullable=True)
    message = Column(Text, nullable=False)
    data_json = Column(Text, nullable=False, default="{}")


class PaperQuantPrediction(Base):
    """One quant-model forecast per stock per trading day (the first scan's), scored HORIZON trading days later.
    Shared by every aggressive agent: it tracks the model, not an account. Append-only apart from the outcome."""
    __tablename__ = "paper_quant_predictions"
    __table_args__ = (UniqueConstraint("as_of", "ticker", name="uq_quant_prediction"),)
    id = Column(Integer, primary_key=True)
    as_of = Column(Date, nullable=False, index=True)     # the daily bar the forecast was made on
    ticker = Column(String(32), nullable=False)
    p = Column(Float, nullable=False)                    # blended model chance of a rise, before news/Congress/13F nudges
    p_market = Column(Float)
    p_selection = Column(Float)
    model_trained_at = Column(String(40))
    created_at = Column(DateTime, nullable=False, default=utcnow)
    fwd_return = Column(Float)                           # adjusted close HORIZON trading days later / close on as_of - 1
    resolved_on = Column(Date)
