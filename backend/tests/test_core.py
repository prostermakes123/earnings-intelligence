"""Core logic tests that do not require network access or a seeded database."""
from __future__ import annotations

import math

from app.market.event_study import _stats
from app.nlp.evaluate import compute_metrics
from app.nlp.lexicon import label_for_score, score_text
from app.nlp.preprocess import parse_transcript


def test_positive_language_scores_positive():
    result = score_text("We delivered record revenue and exceptional growth this quarter.")
    assert result.score > 0.2
    assert result.label == "positive"


def test_negative_language_scores_negative():
    result = score_text("Revenue declined sharply and margins were under pressure.")
    assert result.score < -0.2
    assert result.label == "negative"


def test_negation_flips_polarity():
    plain = score_text("Demand was strong.")
    negated = score_text("Demand was not strong.")
    assert plain.score > 0
    assert negated.score < plain.score


def test_label_thresholds():
    assert label_for_score(0.2) == "positive"
    assert label_for_score(0.19) == "neutral"
    assert label_for_score(-0.2) == "negative"
    assert label_for_score(0.0) == "neutral"


def test_parse_transcript_splits_inline_speakers_and_roles():
    raw = (
        "Operator: Good afternoon. All lines are muted. "
        "Jane Doe, CEO: Thank you. We delivered record revenue. "
        "John Smith, CFO: Gross margin expanded."
    )
    _, segments = parse_transcript(raw)
    assert [s.speaker for s in segments] == ["Operator", "Jane Doe", "John Smith"]
    assert [s.role for s in segments] == ["Operator", "CEO", "CFO"]
    assert segments[1].text.startswith("Thank you.")


def test_parse_transcript_rejects_financial_labels_as_speakers():
    raw = "Revenue: 12 billion dollars.\nGuidance: we expect growth."
    _, segments = parse_transcript(raw)
    assert all(s.speaker == "Unknown" for s in segments)


def test_compute_metrics_confusion_and_f1():
    y_true = ["positive", "positive", "negative", "neutral"]
    y_pred = ["positive", "neutral", "negative", "neutral"]
    metrics = compute_metrics(y_true, y_pred)
    assert metrics["sample_size"] == 4
    assert metrics["accuracy"] == 0.75
    assert metrics["confusion"]["positive"]["positive"] == 1
    assert metrics["confusion"]["positive"]["neutral"] == 1
    assert 0 <= metrics["macro_f1"] <= 1


def test_backtest_stats_apply_round_trip_cost():
    stats = _stats([10.0, -2.0], [1.0, 0.0], cost_bps=5.0)
    assert stats["n"] == 2
    assert math.isclose(stats["mean_return"], 3.9, abs_tol=1e-6)
    assert math.isclose(stats["benchmark_mean"], 0.5, abs_tol=1e-6)
    assert stats["win_rate"] == 0.5
    assert stats["ci95_low"] < stats["mean_return"] < stats["ci95_high"]
    assert stats["max_drawdown"] <= 0


# --- Post-earnings news: market-cap screening and article cutoff -------------
import asyncio
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.routers import news


def test_classify_market_cap_is_strictly_above_floor_and_usd_only():
    assert news.classify_market_cap(200_000_000_001, "USD")[0] == "accepted"
    assert news.classify_market_cap(200_000_000_000, "USD")[0] == "rejected"
    assert news.classify_market_cap(0, "USD")[0] == "unverified"
    assert news.classify_market_cap(900_000_000_000, "DKK")[0] == "unverified"
    assert news.classify_market_cap(4_000_000_000, "EUR")[0] == "rejected"


def test_cache_ttl_is_short_near_the_floor():
    now = datetime(2026, 12, 12)
    three_days_ago = now - timedelta(days=3)
    assert news.cache_is_fresh(5_000_000_000, three_days_ago, now)          # small cap: 7-day TTL
    assert not news.cache_is_fresh(150_000_000_000, three_days_ago, now)    # near floor: 1-day TTL
    assert not news.cache_is_fresh(0, three_days_ago, now)                  # unknown: 1-day TTL


def test_announcement_cutoff_uses_release_hour():
    day = date(2026, 12, 3)
    assert news.announcement_cutoff(day, "amc") == datetime(2026, 12, 3, 21, tzinfo=timezone.utc)
    assert news.announcement_cutoff(day, "bmo") == datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
    assert news.announcement_cutoff(day, "") == datetime(2026, 12, 4, tzinfo=timezone.utc)


def test_screen_market_caps_checks_every_ticker_once_then_uses_cache(monkeypatch):
    profiles = {
        "CRM": {"name": "Salesforce", "marketCapitalization": 250_000, "currency": "USD"},
        "SKIL": {"name": "Skillsoft", "marketCapitalization": 150, "currency": "USD"},
        "NOPE": {},
    }
    calls = []

    async def fake_finnhub(client, path, params):
        calls.append(params["symbol"])
        return profiles[params["symbol"]]

    monkeypatch.setattr(news, "finnhub", fake_finnhub)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[news.MarketCapCache.__table__])
    with Session(engine) as session:
        results, requests = asyncio.run(news.screen_market_caps(None, session, ["CRM", "NOPE", "SKIL"]))
        session.commit()
        assert requests == 3
        assert {t: r["status"] for t, r in results.items()} == {"CRM": "accepted", "SKIL": "rejected", "NOPE": "unverified"}
        # Second run within the TTL: everything comes from the cache.
        results, requests = asyncio.run(news.screen_market_caps(None, session, ["CRM", "NOPE", "SKIL"]))
        assert requests == 0
        assert results["CRM"]["source"] == "cache"
    assert calls == ["CRM", "NOPE", "SKIL"]


def test_upcoming_floor_is_300b():
    assert news.classify_market_cap(250_000_000_000, "USD", news.UPCOMING_CAP_FLOOR) == ("rejected", "at or below USD 300B")
    assert news.classify_market_cap(300_000_000_001, "USD", news.UPCOMING_CAP_FLOOR)[0] == "accepted"
