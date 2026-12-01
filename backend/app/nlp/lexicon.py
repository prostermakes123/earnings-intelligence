"""Finance-aware lexicon scorer.

This is the deterministic baseline used when no transformer model is installed.
It is intentionally transparent: every score can be traced back to matched
terms, negation, and intensifiers. It is NOT a trained model and must not be
presented as one.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

POSITIVE_TERMS = {
    "accelerate", "accelerated", "accelerating", "ahead", "beat", "beats", "best",
    "better", "boost", "boosts", "breakthrough", "confident", "confidence", "demand",
    "efficient", "efficiency", "exceed", "exceeded", "exceeds", "expand", "expanded",
    "expanding", "expansion", "favorable", "gain", "gained", "gains", "growth",
    "healthy", "improve", "improved", "improvement", "improving", "increased",
    "increasing", "innovation", "momentum", "opportunity", "opportunities",
    "optimistic", "outperform", "outperformed", "positive", "profitable",
    "profitability", "record", "resilient", "robust", "strong", "stronger",
    "strongest", "success", "successful", "tailwind", "tailwinds", "upside",
    "win", "winning", "wins", "milestone", "scaling", "scaled", "leading",
    "leadership", "advantage", "surging", "soared", "doubled", "tripled",
}

NEGATIVE_TERMS = {
    "adverse", "below", "cautious", "caution", "challenging", "challenge",
    "challenges", "compression", "concern", "concerned", "concerns", "constraint",
    "constraints", "contract", "contracted", "contraction", "cut", "cuts", "cutting",
    "deceleration", "decline", "declined", "declining", "decrease", "decreased",
    "delay", "delayed", "delays", "deteriorate", "deteriorated", "deteriorating",
    "difficult", "difficulty", "disappointing", "disruption", "disruptions",
    "downturn", "drag", "drop", "dropped", "fall", "fell", "headwind", "headwinds",
    "impairment", "inflation", "inflationary", "layoffs", "loss", "losses", "lower",
    "lowered", "miss", "missed", "misses", "negative", "pressured", "pressure",
    "pressures", "recession", "reduce", "reduced", "reduction", "restructuring",
    "risk", "risks", "slow", "slowed", "slowing", "slowdown", "sluggish", "soft",
    "softness", "shortage", "shortages", "uncertain", "uncertainty", "underperform",
    "unfavorable", "volatile", "volatility", "weak", "weakened", "weakening",
    "weaker", "weakness", "worse", "worsened", "writedown", "write-down",
    "impairments", "penalty", "fines", "lawsuit", "investigation", "downgrade",
}

NEGATORS = {
    "not", "no", "never", "none", "nobody", "nothing", "neither", "nor", "without",
    "hardly", "barely", "scarcely", "cannot", "can't", "don't", "doesn't", "didn't",
    "isn't", "aren't", "wasn't", "weren't", "won't", "wouldn't", "shouldn't",
    "couldn't", "lack", "lacks", "lacked", "lacking", "failed", "fail", "unable",
}

INTENSIFIERS = {
    "very", "extremely", "significantly", "substantially", "sharply", "strongly",
    "materially", "exceptionally", "remarkably", "record", "highly", "considerably",
    "meaningfully", "notably", "dramatically", "robustly", "particularly",
}

DIMINISHERS = {
    "slightly", "somewhat", "modestly", "marginally", "a bit", "a little", "fairly",
    "relatively", "partially", "mildly", "broadly",
}

# (pattern, polarity, weight). Weight roughly equals the number of term hits.
PHRASES: list[tuple[re.Pattern[str], int, float]] = [
    (re.compile(p), pol, w)
    for p, pol, w in [
        (r"\bbeat (?:the )?(?:street|estimates|expectations|consensus)\b", 1, 2.2),
        (r"\b(?:ahead of|above|better than) (?:the )?(?:street|estimates|expectations|consensus)\b", 1, 2.0),
        (r"\b(?:raised|raise|raising|increased|increasing|lifted|lift) (?:our |its |the )?(?:full[- ]year )?(?:guidance|outlook|forecast)\b", 1, 2.4),
        (r"\brecord (?:revenue|sales|earnings|quarter|results|margin|free cash flow)\b", 1, 2.0),
        (r"\b(?:strong|robust|healthy|solid|surging|accelerating) demand\b", 1, 1.8),
        (r"\b(?:margin|gross margin|operating margin) expansion\b", 1, 1.6),
        (r"\bexpanding (?:margins|profitability)\b", 1, 1.6),
        (r"\bdouble[- ]digit growth\b", 1, 1.5),
        (r"\bfree cash flow generation\b", 1, 1.2),
        (r"\ball[- ]time high\b", 1, 1.4),
        (r"\b(?:significant|meaningful|accelerating) growth\b", 1, 1.4),
        (r"\b(?:below|missed|short of|worse than) (?:the )?(?:street|estimates|expectations|consensus)\b", -1, 2.2),
        (r"\b(?:lowered|lower|cut|cutting|reduced|reducing|trimmed) (?:our |its |the )?(?:full[- ]year )?(?:guidance|outlook|forecast)\b", -1, 2.4),
        (r"\b(?:soft|weak|weakening|slowing|declining|softer) demand\b", -1, 1.9),
        (r"\b(?:margin|gross margin|operating margin) (?:compression|decline|contraction)\b", -1, 1.8),
        (r"\b(?:supply[- ]chain) (?:constraints|disruptions|issues|challenges)\b", -1, 1.6),
        (r"\b(?:macro(?:economic)?|industry) headwinds\b", -1, 1.5),
        (r"\b(?:challenging|difficult|uncertain|volatile) (?:environment|macro|market|conditions|backdrop)\b", -1, 1.6),
        (r"\bcost (?:pressures|inflation|headwinds)\b", -1, 1.5),
        (r"\b(?:inventory) (?:write[- ]down|writedown|impairment)\b", -1, 1.8),
        (r"\b(?:cautious|conservative) (?:outlook|guidance|stance|view)\b", -1, 1.4),
        (r"\bwe (?:remain|are) confident\b", 1, 1.2),
        (r"\b(?:well|strongly) positioned\b", 1, 1.2),
    ]
]

FORWARD_LOOKING = re.compile(
    r"\b(?:will|expect|expects|expected|anticipate|anticipates|outlook|guidance|"
    r"going forward|next quarter|next year|full[- ]year|forecast|project|projects|"
    r"intend|plans? to|we believe|we see|should|pipeline|upcoming|future|"
    r"second half|first half|fiscal year|long[- ]term)\b",
    re.IGNORECASE,
)

TOKEN_RE = re.compile(r"[a-z][a-z'\-]+")


@dataclass
class Score:
    score: float
    label: str
    confidence: float
    positive_hits: int
    negative_hits: int
    matches: list[str]


def label_for_score(score: float) -> str:
    if score >= 0.2:
        return "positive"
    if score <= -0.2:
        return "negative"
    return "neutral"


def strength_for_score(score: float) -> str:
    if score >= 0.6:
        return "Strongly Positive"
    if score >= 0.2:
        return "Positive"
    if score > -0.2:
        return "Neutral"
    if score > -0.6:
        return "Negative"
    return "Strongly Negative"


def is_forward_looking(text: str) -> bool:
    return bool(FORWARD_LOOKING.search(text))


def score_text(text: str) -> Score:
    lower = text.lower()
    tokens = TOKEN_RE.findall(lower)
    raw = 0.0
    pos_hits = 0
    neg_hits = 0
    matches: list[str] = []

    for pattern, polarity, weight in PHRASES:
        found = pattern.findall(lower)
        if found:
            raw += polarity * weight
            if polarity > 0:
                pos_hits += 1
            else:
                neg_hits += 1
            matches.append(pattern.pattern.split("\\b")[1][:48] if "\\b" in pattern.pattern else pattern.pattern[:48])

    for i, token in enumerate(tokens):
        polarity = 0
        if token in POSITIVE_TERMS:
            polarity = 1
            pos_hits += 1
        elif token in NEGATIVE_TERMS:
            polarity = -1
            neg_hits += 1
        if polarity == 0:
            continue

        multiplier = 1.0
        window = tokens[max(0, i - 3) : i]
        if any(w in NEGATORS for w in window):
            polarity *= -1
            multiplier *= 0.8
        if any(w in INTENSIFIERS for w in tokens[max(0, i - 2) : i]):
            multiplier *= 1.5
        if any(w in DIMINISHERS for w in tokens[max(0, i - 2) : i]):
            multiplier *= 0.6
        raw += polarity * multiplier
        matches.append(token)

    score = math.tanh(raw / 2.0)
    hits = pos_hits + neg_hits
    if hits == 0:
        confidence = 0.35
    else:
        balance = min(pos_hits, neg_hits) / max(pos_hits, neg_hits)
        confidence = 0.5 + 0.09 * min(hits, 5) - 0.12 * balance
        confidence = max(0.35, min(0.95, confidence))
    return Score(
        score=round(score, 4),
        label=label_for_score(score),
        confidence=round(confidence, 3),
        positive_hits=pos_hits,
        negative_hits=neg_hits,
        matches=matches[:8],
    )
