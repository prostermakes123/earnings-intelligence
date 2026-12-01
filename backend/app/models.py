from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=True)
    external_auth_id = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class Company(Base):
    __tablename__ = "companies"

    id = Column(Integer, primary_key=True)
    ticker = Column(String(12), unique=True, index=True, nullable=False)
    company_name = Column(String(255), nullable=False)
    industry = Column(String(120), nullable=False, default="Unknown")
    exchange = Column(String(40), nullable=False, default="")
    is_benchmark = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    earnings_calls = relationship("EarningsCall", back_populates="company", cascade="all, delete-orphan")
    prices = relationship("StockPrice", back_populates="company", cascade="all, delete-orphan")
    watchlist_items = relationship("WatchlistItem", back_populates="company", cascade="all, delete-orphan")


class EarningsCall(Base):
    __tablename__ = "earnings_calls"
    __table_args__ = (UniqueConstraint("company_id", "fiscal_year", "fiscal_quarter", name="uq_call_period"),)

    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    fiscal_quarter = Column(String(8), nullable=False)
    fiscal_year = Column(Integer, nullable=False)
    earnings_date = Column(Date, nullable=False, index=True)
    transcript_source = Column(String(120), nullable=False, default="manual")
    transcript_status = Column(String(24), nullable=False, default="pending")
    created_at = Column(DateTime, default=utcnow, nullable=False)

    company = relationship("Company", back_populates="earnings_calls")
    transcript = relationship(
        "Transcript", back_populates="earnings_call", uselist=False, cascade="all, delete-orphan"
    )
    event_studies = relationship("EventStudy", back_populates="earnings_call", cascade="all, delete-orphan")


class Transcript(Base):
    __tablename__ = "transcripts"

    id = Column(Integer, primary_key=True)
    earnings_call_id = Column(
        Integer, ForeignKey("earnings_calls.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    original_text = Column(Text, nullable=False)
    processed_text = Column(Text, nullable=False)
    source_type = Column(String(32), nullable=False, default="paste")
    created_at = Column(DateTime, default=utcnow, nullable=False)

    earnings_call = relationship("EarningsCall", back_populates="transcript")
    segments = relationship(
        "TranscriptSegment", back_populates="transcript", cascade="all, delete-orphan", order_by="TranscriptSegment.ordinal"
    )
    result = relationship(
        "SentimentResult", back_populates="transcript", uselist=False, cascade="all, delete-orphan"
    )
    events = relationship("FinancialEvent", back_populates="transcript", cascade="all, delete-orphan")


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"

    id = Column(Integer, primary_key=True)
    transcript_id = Column(Integer, ForeignKey("transcripts.id", ondelete="CASCADE"), nullable=False, index=True)
    speaker = Column(String(120), nullable=False, default="Unknown")
    speaker_role = Column(String(40), nullable=False, default="Unknown")
    section = Column(String(60), nullable=False, default="Prepared Remarks")
    text = Column(Text, nullable=False)
    start_position = Column(Integer, nullable=False, default=0)
    end_position = Column(Integer, nullable=False, default=0)
    ordinal = Column(Integer, nullable=False, default=0)

    transcript = relationship("Transcript", back_populates="segments")
    sentiment = relationship(
        "SegmentSentiment", back_populates="segment", uselist=False, cascade="all, delete-orphan"
    )


class SentimentResult(Base):
    __tablename__ = "sentiment_results"

    id = Column(Integer, primary_key=True)
    transcript_id = Column(
        Integer, ForeignKey("transcripts.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    model_name = Column(String(80), nullable=False)
    overall_score = Column(Float, nullable=False)
    sentiment_label = Column(String(20), nullable=False)
    confidence = Column(Float, nullable=False)
    management_score = Column(Float, nullable=True)
    forward_looking_pct = Column(Float, nullable=False, default=0.0)
    positive_count = Column(Integer, nullable=False, default=0)
    neutral_count = Column(Integer, nullable=False, default=0)
    negative_count = Column(Integer, nullable=False, default=0)
    topics_json = Column(Text, nullable=False, default="[]")
    summary_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, default=utcnow, nullable=False)

    transcript = relationship("Transcript", back_populates="result")


class SegmentSentiment(Base):
    __tablename__ = "segment_sentiments"

    id = Column(Integer, primary_key=True)
    segment_id = Column(
        Integer, ForeignKey("transcript_segments.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    sentiment_label = Column(String(20), nullable=False)
    sentiment_score = Column(Float, nullable=False)
    confidence = Column(Float, nullable=False)
    financial_topic = Column(String(255), nullable=False, default="")
    forward_looking = Column(Boolean, nullable=False, default=False)
    importance = Column(Float, nullable=False, default=1.0)

    segment = relationship("TranscriptSegment", back_populates="sentiment")


class FinancialEvent(Base):
    __tablename__ = "financial_events"

    id = Column(Integer, primary_key=True)
    transcript_id = Column(Integer, ForeignKey("transcripts.id", ondelete="CASCADE"), nullable=False, index=True)
    segment_id = Column(Integer, ForeignKey("transcript_segments.id", ondelete="SET NULL"), nullable=True)
    event_type = Column(String(60), nullable=False)
    description = Column(Text, nullable=False)
    transcript_evidence = Column(Text, nullable=False)
    importance = Column(Float, nullable=False, default=0.5)
    sentiment_score = Column(Float, nullable=False, default=0.0)
    topic = Column(String(120), nullable=False, default="")

    transcript = relationship("Transcript", back_populates="events")


class StockPrice(Base):
    __tablename__ = "stock_prices"
    __table_args__ = (UniqueConstraint("company_id", "trading_date", name="uq_price_day"),)

    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    trading_date = Column(Date, nullable=False, index=True)
    open = Column(Float, nullable=False)
    high = Column(Float, nullable=False)
    low = Column(Float, nullable=False)
    close = Column(Float, nullable=False)
    volume = Column(Float, nullable=False, default=0.0)

    company = relationship("Company", back_populates="prices")


class EventStudy(Base):
    __tablename__ = "event_studies"
    __table_args__ = (UniqueConstraint("earnings_call_id", "event_window", name="uq_event_window"),)

    id = Column(Integer, primary_key=True)
    earnings_call_id = Column(Integer, ForeignKey("earnings_calls.id", ondelete="CASCADE"), nullable=False, index=True)
    event_window = Column(Integer, nullable=False)
    return_percentage = Column(Float, nullable=False)
    benchmark_return = Column(Float, nullable=True)
    abnormal_return = Column(Float, nullable=True)
    calculated_at = Column(DateTime, default=utcnow, nullable=False)

    earnings_call = relationship("EarningsCall", back_populates="event_studies")


class ModelExperiment(Base):
    __tablename__ = "model_experiments"

    id = Column(Integer, primary_key=True)
    model_name = Column(String(80), nullable=False)
    dataset_version = Column(String(80), nullable=False)
    accuracy = Column(Float, nullable=False)
    precision = Column(Float, nullable=False)
    recall = Column(Float, nullable=False)
    f1_score = Column(Float, nullable=False)
    macro_f1 = Column(Float, nullable=False)
    weighted_f1 = Column(Float, nullable=False)
    inference_time_ms = Column(Float, nullable=False)
    sample_size = Column(Integer, nullable=False, default=0)
    confusion_json = Column(Text, nullable=False, default="[]")
    report_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, default=utcnow, nullable=False)


class BacktestRun(Base):
    __tablename__ = "backtest_runs"

    id = Column(Integer, primary_key=True)
    params_json = Column(Text, nullable=False, default="{}")
    results_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, default=utcnow, nullable=False)


class WatchlistItem(Base):
    __tablename__ = "watchlists"
    __table_args__ = (UniqueConstraint("user_id", "company_id", name="uq_watchlist"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    company = relationship("Company", back_populates="watchlist_items")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=True)
    notification_type = Column(String(60), nullable=False)
    severity = Column(String(20), nullable=False, default="info")
    message = Column(Text, nullable=False)
    link = Column(String(255), nullable=False, default="")
    read_status = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class Setting(Base):
    __tablename__ = "app_settings"

    key = Column(String(80), primary_key=True)
    value = Column(Text, nullable=False)


__all__ = [
    "BacktestRun",
    "Company",
    "EarningsCall",
    "EventStudy",
    "FinancialEvent",
    "ModelExperiment",
    "Notification",
    "SegmentSentiment",
    "SentimentResult",
    "Setting",
    "StockPrice",
    "Transcript",
    "TranscriptSegment",
    "User",
    "WatchlistItem",
    "date",
]
