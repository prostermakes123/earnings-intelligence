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
