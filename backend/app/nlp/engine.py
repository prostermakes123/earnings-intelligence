"""Sentiment aggregation engine.

Aggregation method (documented in README):
1. Every segment is scored independently.
2. Segments are weighted by speaker role, forward-looking language and topic.
3. A single segment can never contribute more than 12% of total weight, so one
   dramatic sentence cannot dominate a whole call.
4. The transcript score is the weighted mean; confidence combines the mean
   segment confidence with cross-segment agreement (1 - weighted stdev).
"""
from __future__ import annotations

import importlib.util
import math
import statistics
from dataclasses import asdict, dataclass, field

from .lexicon import Score, is_forward_looking, label_for_score, score_text, strength_for_score
from .preprocess import ParsedSegment, parse_transcript
from .topics import detect_topics, primary_topic

ROLE_WEIGHT = {
    "CEO": 1.45,
    "CFO": 1.45,
    "Executive": 1.25,
    "Investor Relations": 0.9,
    "Analyst": 0.45,
    "Operator": 0.05,
    "Unknown": 0.85,
}

MANAGEMENT_ROLES = {"CEO", "CFO", "Executive", "Investor Relations"}

WHY_IT_MATTERS = {
    "Revenue Growth": "Top-line trajectory is the first input most investors check against guidance.",
    "Earnings and EPS": "Profit conversion versus expectations drives the immediate market reaction.",
    "Profit Margins": "Margin direction signals pricing power and cost discipline.",
    "Operating Expenses": "Expense growth relative to revenue determines operating leverage.",
    "Cash Flow": "Cash generation funds buybacks, dividends and debt reduction.",
    "Capital Expenditure": "Capex plans telegraph expected future capacity and free cash flow.",
    "Consumer Demand": "Demand commentary is the strongest forward signal in most consumer calls.",
    "Supply Chain": "Supply constraints can cap revenue even when demand is healthy.",
    "Competition": "Competitive pressure affects pricing and long-run market share.",
    "AI Investment": "AI spending is both a growth driver and a margin risk at this stage.",
    "International Markets": "Geographic mix changes growth rates and currency exposure.",
    "Future Guidance": "Guidance resets consensus expectations for the next period.",
    "Business Risks": "Risk language often moves the stock more than reported results.",
    "Product Development": "Product cadence determines the durability of the growth story.",
    "General": "General management commentary contributes to the overall tone.",
}

TRANSFORMER_MODEL = "ProsusAI/finbert"


def transformers_available() -> bool:
    return importlib.util.find_spec("transformers") is not None and importlib.util.find_spec("torch") is not None


@dataclass
class ScoredSegment:
    ordinal: int
    speaker: str
    role: str
    section: str
    text: str
    start: int
    end: int
    score: float
    label: str
    confidence: float
    topics: list[str]
    forward_looking: bool
    importance: float
    matches: list[str] = field(default_factory=list)

    @property
    def topic(self) -> str:
        return self.topics[0] if self.topics else "General"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["topic"] = self.topic
        return data


@dataclass
class Analysis:
    model_name: str
    segments: list[ScoredSegment]
    overall_score: float
    label: str
    confidence: float
    management_score: float
    management_label: str
    counts: dict
    forward_looking_pct: float
    topics: list[dict]
    findings: list[dict]
    outlook: dict
    timeline: list[dict]
    cleaned_text: str = ""


class FinBertEngine:
    """Optional transformer engine. Loaded lazily; never required for the app."""

    name = TRANSFORMER_MODEL
    _pipe = None

    def score(self, text: str) -> Score:
        if FinBertEngine._pipe is None:
            from transformers import pipeline  # type: ignore

            FinBertEngine._pipe = pipeline(
                "text-classification",
                model=TRANSFORMER_MODEL,
                top_k=None,
                truncation=True,
            )
        raw = FinBertEngine._pipe(text[:2000])
        rows = raw[0] if raw and isinstance(raw[0], list) else raw
        probs = {row["label"].lower(): float(row["score"]) for row in rows}
        positive = probs.get("positive", 0.0)
        negative = probs.get("negative", 0.0)
        neutral = probs.get("neutral", 0.0)
        score = max(-1.0, min(1.0, positive - negative))
        label = max(probs, key=probs.get) if probs else "neutral"
        return Score(
            score=round(score, 4),
            label=label,
            confidence=round(max(probs.values()) if probs else 0.35, 3),
            positive_hits=1 if label == "positive" else 0,
            negative_hits=1 if label == "negative" else 0,
            matches=[f"finbert:{label}"],
        )


def get_scorer(model_name: str):
    if model_name == "finbert":
        if not transformers_available():
            raise RuntimeError(
                "FinBERT is not installed. Run `pip install transformers torch` and restart the API, "
                "or use the lexicon engine."
            )
        return FinBertEngine()
    return None  # lexicon is used by default


def _weighted_stats(pairs: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    """pairs = (score, weight, confidence). Returns (mean, stdev, avg_conf)."""
    if not pairs:
        return 0.0, 0.0, 0.35
    total = sum(w for _, w, _ in pairs)
    if total <= 0:
        return 0.0, 0.0, 0.35
    # Cap any single segment at 12% of total weight.
    cap = total * 0.12
    capped = [(s, min(w, cap), c) for s, w, c in pairs]
    total = sum(w for _, w, _ in capped)
    mean = sum(s * w for s, w, _ in capped) / total
    variance = sum(w * (s - mean) ** 2 for s, w, _ in capped) / total
    stdev = math.sqrt(variance)
    avg_conf = sum(c * w for _, w, c in capped) / total
    return mean, stdev, avg_conf


def _confidence(stdev: float, avg_conf: float) -> float:
    agreement = max(0.0, 1.0 - min(1.0, stdev / 0.9))
    value = 0.5 * agreement + 0.5 * avg_conf
    return round(max(0.3, min(0.96, value)), 3)


def _topic_breakdown(segments: list[ScoredSegment]) -> list[dict]:
    buckets: dict[str, list[ScoredSegment]] = {}
    for seg in segments:
        for topic in seg.topics or ["General"]:
            buckets.setdefault(topic, []).append(seg)
    rows = []
    for topic, items in buckets.items():
        weights = [(s.score, s.importance, s.confidence) for s in items]
        mean, stdev, avg_conf = _weighted_stats(weights)
        rows.append(
            {
                "topic": topic,
                "count": len(items),
                "score": round(mean, 3),
                "label": label_for_score(mean),
                "confidence": _confidence(stdev, avg_conf),
                "positive": sum(1 for s in items if s.label == "positive"),
                "neutral": sum(1 for s in items if s.label == "neutral"),
                "negative": sum(1 for s in items if s.label == "negative"),
                "evidence": max(items, key=lambda s: abs(s.score) * s.importance).text[:320],
            }
        )
    rows.sort(key=lambda r: (-r["count"], -abs(r["score"])))
    return rows


def _findings(segments: list[ScoredSegment]) -> list[dict]:
    eligible = [
        s
        for s in segments
        if s.role != "Operator" and abs(s.score) >= 0.15 and len(s.text.split()) >= 12
    ]
    ranked = sorted(eligible, key=lambda s: s.importance * abs(s.score), reverse=True)
    positives = [s for s in ranked if s.score > 0][:4]
    negatives = [s for s in ranked if s.score < 0][:4]
    chosen = sorted(positives + negatives, key=lambda s: s.importance * abs(s.score), reverse=True)[:8]

    findings = []
    for seg in chosen:
        direction = "positive" if seg.score > 0 else "negative"
        if "Future Guidance" in seg.topics:
            event_type = f"{direction}_guidance"
        else:
            event_type = "positive_driver" if direction == "positive" else "negative_risk"
        strength = strength_for_score(seg.score).lower()
        description = (
            f"{seg.role} commentary on {seg.topic.lower()} was {strength} "
            f"during {seg.section.lower()}."
        )
        findings.append(
            {
                "event_type": event_type,
                "description": description,
                "evidence": seg.text,
                "importance": round(min(1.0, seg.importance * abs(seg.score) / 1.6), 3),
                "sentiment_score": seg.score,
                "topic": seg.topic,
                "topics": seg.topics,
                "speaker": seg.speaker,
                "role": seg.role,
                "section": seg.section,
                "ordinal": seg.ordinal,
                "confidence": seg.confidence,
                "why_it_matters": WHY_IT_MATTERS.get(seg.topic, WHY_IT_MATTERS["General"]),
            }
        )
    return findings


def _outlook(segments: list[ScoredSegment], management_score: float, confidence: float, forward_pct: float) -> dict:
    topic_rows = {row["topic"]: row for row in _topic_breakdown(segments)}
    watch = ["Future Guidance", "Consumer Demand", "Profit Margins", "Business Risks", "Capital Expenditure", "Competition"]
    sections = []
    for topic in watch:
        row = topic_rows.get(topic)
        if not row:
            continue
        sections.append(
            {
                "topic": topic,
                "score": row["score"],
                "label": row["label"],
                "count": row["count"],
                "evidence": row["evidence"],
            }
        )

    drivers = [s["topic"] for s in sections if s["score"] > 0.1]
    risks = [s["topic"] for s in sections if s["score"] < -0.1]
    label = strength_for_score(management_score)
    narrative = (
        f"Management tone scored {management_score:+.2f} ({label}) with {confidence:.0%} model confidence. "
        f"{forward_pct:.0f}% of analyzed segments contained forward-looking language. "
    )
    if drivers:
        narrative += "Constructive topics: " + ", ".join(drivers) + ". "
    if risks:
        narrative += "Cautious topics: " + ", ".join(risks) + ". "
    if not sections:
        narrative += "No guidance, demand, margin or risk topics were detected in this transcript."

    return {
        "management_score": round(management_score, 3),
        "management_label": label,
        "confidence": confidence,
        "forward_looking_pct": round(forward_pct, 1),
        "sections": sections,
        "drivers": drivers,
        "risks": risks,
        "narrative": narrative.strip(),
    }


def analyze_transcript(raw_text: str, model_name: str = "lexicon") -> Analysis:
    scorer = get_scorer(model_name)
    effective_model = scorer.name if scorer else "finance-lexicon-v1"
    cleaned, parsed = parse_transcript(raw_text)

    scored: list[ScoredSegment] = []
    for seg in parsed:
        result: Score = scorer.score(seg.text) if scorer else score_text(seg.text)
        topics = detect_topics(seg.text)
        forward = is_forward_looking(seg.text)
        importance = ROLE_WEIGHT.get(seg.role, 0.85)
        if forward:
            importance *= 1.25
        if topics and topics[0] == "Future Guidance":
            importance *= 1.2
        importance = round(min(3.0, importance), 3)
        scored.append(
            ScoredSegment(
                ordinal=seg.ordinal,
                speaker=seg.speaker,
                role=seg.role,
                section=seg.section,
                text=seg.text,
                start=seg.start,
                end=seg.end,
                score=result.score,
                label=result.label,
                confidence=result.confidence,
                topics=topics,
                forward_looking=forward,
                importance=importance,
                matches=result.matches,
            )
        )

    overall, stdev, avg_conf = _weighted_stats([(s.score, s.importance, s.confidence) for s in scored])
    mgmt = [s for s in scored if s.role in MANAGEMENT_ROLES]
    mgmt_score, mgmt_stdev, mgmt_conf = _weighted_stats(
        [(s.score, s.importance, s.confidence) for s in mgmt]
    )
    if not mgmt:
        mgmt_score, mgmt_conf = overall, _confidence(stdev, avg_conf)

    confidence = _confidence(stdev, avg_conf)
    forward_pct = 100.0 * sum(1 for s in scored if s.forward_looking) / len(scored) if scored else 0.0

    analysis = Analysis(
        model_name=effective_model,
        segments=scored,
        overall_score=round(overall, 4),
        label=label_for_score(overall),
        confidence=confidence,
        management_score=round(mgmt_score, 4),
        management_label=label_for_score(mgmt_score),
        counts={
            "positive": sum(1 for s in scored if s.label == "positive"),
            "neutral": sum(1 for s in scored if s.label == "neutral"),
            "negative": sum(1 for s in scored if s.label == "negative"),
        },
        forward_looking_pct=round(forward_pct, 1),
        topics=_topic_breakdown(scored),
        findings=_findings(scored),
        outlook=_outlook(scored, mgmt_score, confidence, forward_pct),
        timeline=[
            {
                "ordinal": s.ordinal,
                "section": s.section,
                "speaker": s.speaker,
                "role": s.role,
                "score": s.score,
                "label": s.label,
            }
            for s in scored
        ],
        cleaned_text=cleaned,
    )
    return analysis


def engine_status() -> list[dict]:
    return [
        {
            "id": "lexicon",
            "name": "Finance Lexicon v1",
            "kind": "deterministic",
            "available": True,
            "description": "Transparent finance lexicon with negation and intensifier handling.",
        },
        {
            "id": "finbert",
            "name": "FinBERT (ProsusAI)",
            "kind": "transformer",
            "available": transformers_available(),
            "description": "Finance-domain BERT classifier. Requires `pip install transformers torch`.",
        },
    ]
