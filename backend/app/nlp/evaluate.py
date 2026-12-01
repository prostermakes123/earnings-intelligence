"""Model evaluation on a small, manually labeled finance dataset.

The dataset is intentionally small. Results are reported honestly as a baseline
measurement, not as evidence of production accuracy.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .engine import get_scorer
from .lexicon import score_text

DATASET_PATH = Path(__file__).with_name("labeled_dataset.jsonl")
DATASET_VERSION = "finance-labeled-v1"
LABELS = ["positive", "neutral", "negative"]


def load_dataset() -> list[dict]:
    rows = []
    with DATASET_PATH.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _safe_div(num: float, den: float) -> float:
    return num / den if den else 0.0


def compute_metrics(y_true: list[str], y_pred: list[str]) -> dict:
    confusion = {actual: {pred: 0 for pred in LABELS} for actual in LABELS}
    for actual, pred in zip(y_true, y_pred):
        confusion[actual][pred] += 1

    per_class = {}
    for label in LABELS:
        tp = confusion[label][label]
        fp = sum(confusion[other][label] for other in LABELS if other != label)
        fn = sum(confusion[label][other] for other in LABELS if other != label)
        support = sum(confusion[label].values())
        precision = _safe_div(tp, tp + fp)
        recall = _safe_div(tp, tp + fn)
        f1 = _safe_div(2 * precision * recall, precision + recall)
        per_class[label] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": support,
        }

    total = len(y_true)
    accuracy = _safe_div(sum(1 for a, p in zip(y_true, y_pred) if a == p), total)
    macro_f1 = sum(per_class[l]["f1"] for l in LABELS) / len(LABELS)
    macro_precision = sum(per_class[l]["precision"] for l in LABELS) / len(LABELS)
    macro_recall = sum(per_class[l]["recall"] for l in LABELS) / len(LABELS)
    weighted_f1 = sum(per_class[l]["f1"] * per_class[l]["support"] for l in LABELS) / total if total else 0.0

    return {
        "accuracy": round(accuracy, 4),
        "precision": round(macro_precision, 4),
        "recall": round(macro_recall, 4),
        "f1": round(macro_f1, 4),
        "macro_f1": round(macro_f1, 4),
        "weighted_f1": round(weighted_f1, 4),
        "per_class": per_class,
        "confusion": confusion,
        "sample_size": total,
    }


def run_evaluation(model_name: str = "lexicon") -> dict:
    dataset = load_dataset()
    scorer = get_scorer(model_name)
    predictions = []
    started = time.perf_counter()
    for row in dataset:
        result = scorer.score(row["text"]) if scorer else score_text(row["text"])
        predictions.append(result)
    elapsed_ms = (time.perf_counter() - started) * 1000

    y_true = [row["label"] for row in dataset]
    y_pred = [p.label for p in predictions]
    metrics = compute_metrics(y_true, y_pred)

    errors = []
    for row, pred in zip(dataset, predictions):
        if pred.label != row["label"]:
            errors.append(
                {
                    "text": row["text"],
                    "expected": row["label"],
                    "predicted": pred.label,
                    "score": pred.score,
                    "confidence": pred.confidence,
                }
            )

    return {
        "model_name": "finance-lexicon-v1" if model_name == "lexicon" else model_name,
        "dataset_version": DATASET_VERSION,
        "inference_time_ms": round(elapsed_ms / max(1, len(dataset)), 4),
        "total_time_ms": round(elapsed_ms, 2),
        "errors": errors,
        **metrics,
    }
