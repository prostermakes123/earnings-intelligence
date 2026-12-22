"""AI review of a proposed entry. The AI can only support or oppose a trade the quantitative engine proposed;
it never chooses tickers, sizes or prices, and its output is validated before the risk manager sees it."""
from __future__ import annotations

import asyncio
import json
import os

# Reviews are short JSON answers, so the light model goes first (faster, separate quota); the main model is the fallback.
PAPER_AI_MODEL = os.getenv("PAPER_AI_MODEL", "")  # empty: GEMINI_ARTICLE_MODEL, then GEMINI_MODEL
VERDICTS = {"support", "oppose", "neutral"}

PROMPT = """You are the research analyst for a SIMULATED (paper) trading agent. A deterministic strategy proposes the
long entry described in the JSON below. Assess it using ONLY the supplied data: indicators, fundamentals, earnings,
news headlines/summaries and market context. Rules:
- Do not invent facts, numbers, events or quotes. If the data does not cover something, say it is not covered.
- Attribute news to its outlet. Headlines are third-party reporting, not verified facts.
- Judge whether the supplied information supports, opposes, or is neutral toward opening this position now.
- Do not size the position or set prices: risk controls are handled elsewhere.
Return JSON only:
{"verdict": "support" | "oppose" | "neutral",
 "confidence": number between 0 and 1,
 "summary": string (2-4 sentences),
 "news_assessment": string (what the supplied news implies; say "no relevant news supplied" if none),
 "key_risks": [string] (max 4),
 "catalysts": [string] (max 4),
 "facts_used": [string] (the specific supplied data points you relied on)}"""


def validate(raw) -> dict:
    """Strict schema check. Anything malformed is reported as invalid and must not lead to a trade."""
    if not isinstance(raw, dict):
        return {"valid": False, "error": "AI response is not a JSON object"}
    verdict = raw.get("verdict")
    conf = raw.get("confidence")
    errors = []
    if verdict not in VERDICTS:
        errors.append(f"verdict {verdict!r} not in {sorted(VERDICTS)}")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
        errors.append(f"confidence {conf!r} is not a number in [0, 1]")
    for key in ("summary", "news_assessment"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            errors.append(f"{key} missing")
    for key in ("key_risks", "catalysts", "facts_used"):
        if not isinstance(raw.get(key, []), list) or not all(isinstance(x, str) for x in raw.get(key, [])):
            errors.append(f"{key} must be a list of strings")
    if errors:
        return {"valid": False, "error": "; ".join(errors)}
    return {"valid": True, "verdict": verdict, "confidence": float(conf), "summary": raw["summary"].strip()[:1500],
            "news_assessment": raw["news_assessment"].strip()[:1500], "key_risks": raw.get("key_risks", [])[:4],
            "catalysts": raw.get("catalysts", [])[:4], "facts_used": raw.get("facts_used", [])[:10]}


def review(context: dict) -> dict:
    """Blocking call (runs inside the engine thread). Never raises: failures come back as valid=False."""
    from ..ai import AINotConfigured, ask_json
    from ..routers.news import GEMINI_ARTICLE_MODEL
    prompt = PROMPT + "\n\nDATA:\n" + json.dumps(context, default=str)[:30000]
    try:
        raw, model = asyncio.run(ask_json(prompt, (PAPER_AI_MODEL or GEMINI_ARTICLE_MODEL,)))
    except AINotConfigured as exc:
        return {"valid": False, "error": str(exc)}
    except Exception as exc:
        return {"valid": False, "error": f"AI request failed: {exc}"}
    out = validate(raw)
    out["model"] = model
    return out
