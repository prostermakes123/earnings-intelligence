"""Tables for the Finance Intelligence modules. Monetary amounts use Numeric (exact decimals).

Personal-finance tables (budget_*, cash_flows, balance_items, net_worth_snapshots, financial_goals) hold
private data and are never joined with or exposed through the public market-data endpoints.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint

from .db import Base

MONEY = Numeric(20, 4)
QTY = Numeric(24, 8)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---- markets ----------------------------------------------------------------

class SecurityMetrics(Base):
    """Screener snapshot per ticker: Finnhub fundamentals + profile, refreshed daily."""
    __tablename__ = "security_metrics"
    ticker = Column(String(16), primary_key=True)
    name = Column(String(255), nullable=False, default="")
    sector = Column(String(120), nullable=False, default="")
    exchange = Column(String(120), nullable=False, default="")
    currency = Column(String(8), nullable=False, default="")
    metrics_json = Column(Text, nullable=False, default="{}")
    source = Column(String(40), nullable=False, default="finnhub")
    fetched_at = Column(DateTime, nullable=False, default=utcnow, index=True)


class Watchlist(Base):
    __tablename__ = "watchlist_lists"
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False, unique=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class WatchlistEntry(Base):
    __tablename__ = "watchlist_entries"
    __table_args__ = (UniqueConstraint("watchlist_id", "ticker", name="uq_watchlist_entry"),)
    id = Column(Integer, primary_key=True)
    watchlist_id = Column(Integer, ForeignKey("watchlist_lists.id", ondelete="CASCADE"), nullable=False, index=True)
    ticker = Column(String(16), nullable=False, index=True)
    added_at = Column(DateTime, nullable=False, default=utcnow)


class NewsArticle(Base):
    """Raw provider record: headline, provider summary and link only."""
    __tablename__ = "news_articles"
    id = Column(Integer, primary_key=True)
    url = Column(String(1000), nullable=False, unique=True)
    headline = Column(String(1000), nullable=False)
    headline_key = Column(String(300), nullable=False, index=True)  # normalized, for duplicate detection
    summary = Column(Text, nullable=False, default="")
    source = Column(String(200), nullable=False, default="")
    provider = Column(String(40), nullable=False, default="finnhub")
    category = Column(String(60), nullable=False, default="general", index=True)
    tickers = Column(String(400), nullable=False, default="")  # comma-separated, as tagged by the provider or query
    published_at = Column(DateTime, nullable=False, index=True)  # publication time (UTC); event time is not provided
    fetched_at = Column(DateTime, nullable=False, default=utcnow)


class NewsAnalysis(Base):
    """AI output, kept separate from the raw article."""
    __tablename__ = "news_analysis"
    article_id = Column(Integer, ForeignKey("news_articles.id", ondelete="CASCADE"), primary_key=True)
    model = Column(String(80), nullable=False)
    analysis_json = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class SecFilingAnalysis(Base):
    __tablename__ = "sec_filing_analysis"
    accession = Column(String(40), primary_key=True)
    ticker = Column(String(16), nullable=False, index=True)
    form = Column(String(20), nullable=False)
    document_url = Column(String(500), nullable=False)
    model = Column(String(80), nullable=False)
    analysis_json = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


# ---- investments --------------------------------------------------------------

class Portfolio(Base):
    __tablename__ = "portfolios"
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False, unique=True)
    base_currency = Column(String(8), nullable=False, default="USD")
    created_at = Column(DateTime, nullable=False, default=utcnow)


class PortfolioTransaction(Base):
    """Holdings are derived from this ledger (never stored separately), so they cannot drift out of sync."""
    __tablename__ = "portfolio_transactions"
    id = Column(Integer, primary_key=True)
    portfolio_id = Column(Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True)
    trade_date = Column(Date, nullable=False, index=True)
    kind = Column(String(16), nullable=False)  # buy | sell | dividend | split | deposit | withdrawal
    ticker = Column(String(16), nullable=True)
    quantity = Column(QTY, nullable=True)       # shares for buy/sell; split ratio (new per old) for split
    price = Column(MONEY, nullable=True)        # per share
    amount = Column(MONEY, nullable=True)       # cash amount for dividend/deposit/withdrawal
    fees = Column(MONEY, nullable=False, default=0)
    note = Column(String(300), nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utcnow)


class ValuationModel(Base):
    __tablename__ = "valuation_models"
    id = Column(Integer, primary_key=True)
    ticker = Column(String(16), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    assumptions_json = Column(Text, nullable=False)
    result_json = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


# ---- personal finance (private) -------------------------------------------------

class BudgetCategory(Base):
    __tablename__ = "budget_categories"
    id = Column(Integer, primary_key=True)
    name = Column(String(80), nullable=False, unique=True)
    monthly_limit = Column(MONEY, nullable=False, default=0)


class CashFlow(Base):
    __tablename__ = "cash_flows"
    id = Column(Integer, primary_key=True)
    kind = Column(String(10), nullable=False)  # income | expense
    flow_date = Column(Date, nullable=False, index=True)
    amount = Column(MONEY, nullable=False)     # always positive; kind gives the direction
    category = Column(String(80), nullable=False, default="Uncategorized")
    description = Column(String(300), nullable=False, default="")
    import_key = Column(String(200), nullable=True, unique=True)  # dedupes repeated CSV imports
    created_at = Column(DateTime, nullable=False, default=utcnow)


class RecurringFlow(Base):
    """Template counted in every month from start_month on (until end_month, if set)."""
    __tablename__ = "recurring_flows"
    id = Column(Integer, primary_key=True)
    kind = Column(String(10), nullable=False)
    amount = Column(MONEY, nullable=False)
    category = Column(String(80), nullable=False, default="Uncategorized")
    description = Column(String(300), nullable=False, default="")
    start_month = Column(String(7), nullable=False)  # YYYY-MM
    end_month = Column(String(7), nullable=True)


class FinancialGoal(Base):
    __tablename__ = "financial_goals"
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    target_amount = Column(MONEY, nullable=False)
    current_amount = Column(MONEY, nullable=False, default=0)
    target_date = Column(Date, nullable=True)


class BalanceItem(Base):
    __tablename__ = "balance_items"
    id = Column(Integer, primary_key=True)
    side = Column(String(10), nullable=False)       # asset | liability
    category = Column(String(40), nullable=False)   # cash, savings, investments, other / credit_card, loan, other
    name = Column(String(120), nullable=False)
    value = Column(MONEY, nullable=False)
    updated_at = Column(DateTime, nullable=False, default=utcnow)


class NetWorthSnapshot(Base):
    __tablename__ = "net_worth_snapshots"
    snapshot_date = Column(Date, primary_key=True)
    assets = Column(MONEY, nullable=False)
    liabilities = Column(MONEY, nullable=False)


# ---- automation & research ---------------------------------------------------------

class AlertRule(Base):
    __tablename__ = "alert_rules"
    id = Column(Integer, primary_key=True)
    rule_type = Column(String(40), nullable=False)
    ticker = Column(String(16), nullable=True)
    threshold = Column(Float, nullable=True)
    params_json = Column(Text, nullable=False, default="{}")
    active = Column(Boolean, nullable=False, default=True)
    email = Column(Boolean, nullable=False, default=False)
    last_triggered_at = Column(DateTime, nullable=True)
    last_state_json = Column(Text, nullable=False, default="{}")  # e.g. last seen article time
    created_at = Column(DateTime, nullable=False, default=utcnow)


class DailyBriefing(Base):
    __tablename__ = "daily_briefings"
    id = Column(Integer, primary_key=True)
    briefing_date = Column(Date, nullable=False, index=True)
    trigger = Column(String(20), nullable=False, default="manual")
    content_json = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class ResearchSession(Base):
    __tablename__ = "ai_research_sessions"
    id = Column(Integer, primary_key=True)
    title = Column(String(200), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class ResearchMessage(Base):
    __tablename__ = "ai_research_messages"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("ai_research_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(10), nullable=False)  # user | assistant
    content_json = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)
