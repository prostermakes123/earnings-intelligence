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


def test_next_run_after_rolls_to_next_slot_and_day():
    hours = [12, 23]
    assert news.next_run_after(datetime(2026, 12, 13, 9, tzinfo=timezone.utc), hours) == datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
    assert news.next_run_after(datetime(2026, 12, 13, 12, tzinfo=timezone.utc), hours) == datetime(2026, 12, 13, 23, tzinfo=timezone.utc)
    assert news.next_run_after(datetime(2026, 12, 13, 23, 30, tzinfo=timezone.utc), hours) == datetime(2026, 12, 14, 12, tzinfo=timezone.utc)


def test_attach_previews_links_same_report_only():
    import json
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[news.UpcomingEarningsEvent.__table__])
    with Session(engine) as session:
        def preview(day, tone):
            return news.UpcomingEarningsEvent(ticker="MU", company_name="Micron", earnings_date=day, market_cap=1,
                payload_json=json.dumps({"synthesis": {"media_consensus": tone, "sentiment_score": 0.1}}))
        session.add_all([preview(date(2026, 12, 17), "mixed"), preview(date(2026, 9, 20), "bullish")])
        session.commit()
        events = news.attach_previews(session, [
            {"ticker": "MU", "earnings_date": "2026-12-18"},   # calendar moved by a day: still matched
            {"ticker": "MU", "earnings_date": "2026-11-01"},   # no preview near this date
            {"ticker": "OLD", "earnings_date": "2026-12-18", "legacy": True},
        ])
    assert events[0]["pre_earnings"]["media_consensus"] == "mixed"
    assert "pre_earnings" not in events[1] and "pre_earnings" not in events[2]


def test_failed_resynthesis_keeps_previous_synthesis(monkeypatch):
    async def fake_read(client, article):
        article["analysis"] = {"summary": "new"}
        return article

    async def failing_gemini(client, prompt, model=None):
        raise RuntimeError("quota")

    monkeypatch.setattr(news, "read_article", fake_read)
    monkeypatch.setattr(news, "gemini", failing_gemini)
    monkeypatch.setattr(news, "GEMINI_API_KEY", "set")
    old = {"articles": [{"url": "u1", "source": "A", "headline": "h1", "analysis": {"summary": "old"}}],
           "synthesis": {"media_consensus": "bullish"}, "synthesized_urls": ["u1"]}
    new = [{"url": f"n{i}", "source": "B", "headline": f"n{i}"} for i in range(8)] + [{"url": "u1", "source": "A", "headline": "h1"}]
    result = asyncio.run(news.analyze_and_synthesize(None, "AVGO", new, old, "prompt"))
    assert result["articles"][0]["url"] == "u1"               # analyzed article kept its slot despite 8 newer ones
    assert result["synthesis"] == {"media_consensus": "bullish"} and result["synthesis_stale"]
    assert result["synthesized_urls"] == ["u1"]               # mismatch with current articles => retried next refresh


def test_price_reaction_uses_close_before_the_news():
    d = lambda day: date(2026, 12, day)
    closes = [(d(8), 100.0), (d(9), 100.0), (d(10), 110.0), (d(11), 99.0), (d(14), 121.0)]
    spy = [(d(8), 50.0), (d(9), 50.0), (d(10), 51.0), (d(11), 51.0), (d(14), 52.0)]
    amc = news.price_reaction(closes, d(9), "amc", spy)          # reported after the Dec 9 close
    assert amc["base_date"] == "2026-12-09" and not amc["complete"]
    one = amc["windows"][0]
    assert one["end_date"] == "2026-12-10" and round(one["return"], 4) == 0.10
    assert round(one["excess_return"], 4) == 0.08                 # 10% stock vs 2% SPY
    assert amc["windows"][2]["status"] == "pending"               # 5 trading days not elapsed yet
    bmo = news.price_reaction(closes, d(10), "bmo", spy)          # pre-market: Dec 10 move is the reaction
    assert bmo["base_date"] == "2026-12-09" and round(bmo["windows"][0]["return"], 4) == 0.10
    assert news.price_reaction(closes, d(1), "amc", spy) is None  # no close before the report


def test_synthesis_falls_back_to_article_model_when_main_quota_is_out(monkeypatch):
    calls = []

    async def gemini(client, prompt, model=None):
        calls.append(model)
        if model == news.GEMINI_MODEL: raise RuntimeError("429")
        return {"media_consensus": "mixed"}

    monkeypatch.setattr(news, "gemini", gemini)
    monkeypatch.setattr(news, "GEMINI_API_KEY", "set")
    analyzed = {"url": "u1", "source": "A", "headline": "h", "analysis": {"summary": "x"}}
    old = {"articles": [analyzed]}
    result = asyncio.run(news.analyze_and_synthesize(None, "ORCL", [dict(analyzed)], old, "prompt"))
    assert calls == [news.GEMINI_MODEL, news.GEMINI_ARTICLE_MODEL]
    assert result["synthesis"] == {"media_consensus": "mixed"}
    assert result["synthesis_model"] == news.GEMINI_ARTICLE_MODEL and not result["synthesis_stale"]
    assert result["synthesis_fallback"]


# --- Stock return predictor ---------------------------------------------------
import numpy as np

from app.market import predictor


def _bars(closes):
    start = date(2020, 1, 1)
    return [{"trading_date": start + timedelta(days=i), "close": c, "volume": 1e6} for i, c in enumerate(closes)]


def test_features_never_see_the_future():
    rng = np.random.default_rng(0)
    closes = 100 * np.cumprod(1 + rng.normal(0, 0.01, 200))
    X, y = predictor.build_features(closes, np.full(200, 1e6))
    bumped = closes.copy()
    bumped[150:] *= 1.5                                    # change only days 150+
    X2, y2 = predictor.build_features(bumped, np.full(200, 1e6))
    assert np.allclose(X[:150], X2[:150], equal_nan=True)  # features up to day 149 unchanged
    assert np.isclose(y[100], closes[101] / closes[100] - 1) and np.isnan(y[-1])


def test_predictor_learns_a_real_pattern_and_reports_monte_carlo():
    rng = np.random.default_rng(1)
    rets = [0.0]
    for _ in range(899):                                   # strong mean reversion: tomorrow ~ -0.7 * today
        rets.append(-0.7 * rets[-1] + rng.normal(0, 0.01))
    closes = 100 * np.cumprod(1 + np.array(rets))
    result = predictor.run_predictor(_bars(closes), cost_bps=0)
    assert result["strategy"]["hit_rate"] > 0.65
    assert result["strategy"]["total_return"] > result["buy_and_hold"]["total_return"]
    mc = result["monte_carlo"]
    assert mc["prob_beats_benchmark"] > 0.9
    assert len(mc["fan"]["p50"]) == result["test_period"]["days"] == len(result["equity"])
    assert result["feature_importance"][0]["feature"] == "ret_1d"


def test_predictor_rejects_short_history():
    import pytest
    with pytest.raises(ValueError):
        predictor.run_predictor(_bars(np.linspace(100, 110, 200)))


def test_news_entities_are_decoded_at_the_source():
    from app.providers import unescape_news
    out = unescape_news([{"headline": "EIG&apos;s deal &amp; more", "summary": None, "url": "u"}])
    assert out == [{"headline": "EIG's deal & more", "summary": "", "url": "u"}]
