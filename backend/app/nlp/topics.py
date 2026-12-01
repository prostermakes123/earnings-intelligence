"""Financial topic taxonomy used for multi-label topic extraction."""
from __future__ import annotations

import re

TOPIC_KEYWORDS: dict[str, list[str]] = {
    "Revenue Growth": [
        "revenue", "sales", "top line", "top-line", "bookings", "gross bookings",
        "net sales", "recurring revenue", "arr",
    ],
    "Earnings and EPS": [
        "eps", "earnings per share", "net income", "net earnings", "operating income",
        "profit", "earnings", "diluted", "gaap", "non-gaap",
    ],
    "Profit Margins": [
        "margin", "margins", "gross margin", "operating margin", "profitability",
        "margin expansion", "margin compression", "cost of goods",
    ],
    "Operating Expenses": [
        "opex", "operating expenses", "sg&a", "r&d", "research and development",
        "headcount", "compensation", "spending", "cost structure",
    ],
    "Cash Flow": [
        "cash flow", "free cash flow", "operating cash", "cash generation",
        "liquidity", "cash balance", "buyback", "repurchase", "dividend",
    ],
    "Capital Expenditure": [
        "capex", "capital expenditure", "capital expenditures", "capital spending",
        "data center build", "infrastructure investment", "fab", "capacity investment",
    ],
    "Consumer Demand": [
        "demand", "consumer", "customer demand", "traffic", "orders", "backlog",
        "sell-through", "sell through", "units", "volume", "engagement",
    ],
    "Supply Chain": [
        "supply chain", "supplier", "suppliers", "logistics", "inventory",
        "lead time", "lead times", "manufacturing", "capacity", "component",
    ],
    "Competition": [
        "competition", "competitor", "competitors", "competitive", "market share",
        "pricing", "price competition", "rival",
    ],
    "AI Investment": [
        "ai", "artificial intelligence", "machine learning", "genai", "generative ai",
        "gpu", "accelerated computing", "inference", "training", "model",
    ],
    "International Markets": [
        "international", "china", "europe", "emea", "apac", "japan", "india",
        "foreign exchange", "fx", "currency", "global",
    ],
    "Future Guidance": [
        "guidance", "outlook", "forecast", "next quarter", "full year", "full-year",
        "fiscal year", "we expect", "we anticipate", "going forward",
    ],
    "Business Risks": [
        "risk", "risks", "uncertainty", "headwind", "headwinds", "macroeconomic",
        "recession", "inflation", "tariff", "tariffs", "regulation", "litigation",
        "impairment", "challenges",
    ],
    "Product Development": [
        "product", "products", "launch", "launched", "platform", "roadmap",
        "innovation", "new product", "release", "feature", "chip", "architecture",
    ],
}

_COMPILED = {
    topic: [re.compile(r"\b" + re.escape(k) + r"\b", re.IGNORECASE) for k in keywords]
    for topic, keywords in TOPIC_KEYWORDS.items()
}

GUIDANCE_TOPICS = {"Future Guidance", "Consumer Demand", "Profit Margins", "Business Risks", "Competition"}


def detect_topics(text: str) -> list[str]:
    """Return every topic with at least one keyword hit, most specific first."""
    scored: list[tuple[int, str]] = []
    for topic, patterns in _COMPILED.items():
        hits = sum(1 for p in patterns if p.search(text))
        if hits:
            scored.append((hits, topic))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [topic for _, topic in scored]


def primary_topic(text: str) -> str:
    topics = detect_topics(text)
    return topics[0] if topics else "General"
