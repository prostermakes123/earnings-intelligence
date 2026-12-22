"""Financial news aggregation, SEC filings analyzer, and the AI research assistant."""
from __future__ import annotations

import difflib
import html
import json
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import providers as P
from ..db import get_db
from ..fin_models import NewsAnalysis, NewsArticle, ResearchMessage, ResearchSession, SecFilingAnalysis, utcnow
from ..nlp.lexicon import score_text
from .markets import _provider_error, _ticker

router = APIRouter(prefix="/api", tags=["research"])

# ------------------------------------------------------------------ news

CATEGORY_RULES = {
    "fed": r"\bfed\b|federal reserve|powell|fomc|rate cut|rate hike|central bank",
    "macro": r"inflation|\bcpi\b|\bgdp\b|jobs report|unemployment|payrolls|tariff|recession|economy|economic|treasury yields?",
    "earnings": r"earnings|quarterly results|\beps\b|guidance|q[1-4] (results|revenue|profit)|beats estimates|misses estimates|profit forecast",
    "technology": r"\bai\b|artificial intelligence|chip|semiconductor|software|cloud|tech\b|technology|smartphone|data center",
    "financials": r"\bbank|lender|insurer|insurance|asset manager|brokerage|fintech|credit card|wall street",
    "consumer": r"retail|consumer|restaurant|apparel|e-commerce|shoppers|holiday sales|grocery",
    "energy": r"\boil\b|crude|opec|natural gas|energy|solar|refiner|pipeline",
    "healthcare": r"pharma|drug|biotech|\bfda\b|hospital|health|medical|vaccine",
}
SECTOR_TO_CATEGORY = {"Technology": "technology", "Semiconductors": "technology", "Banking": "financials", "Financial Services": "financials",
                      "Insurance": "financials", "Retail": "consumer", "Consumer products": "consumer", "Hotels, Restaurants & Leisure": "consumer",
                      "Energy": "energy", "Oil & Gas": "energy", "Pharmaceuticals": "healthcare", "Biotechnology": "healthcare",
                      "Health Care": "healthcare", "Life Sciences Tools & Services": "healthcare", "Media": "technology"}
CATEGORIES = ["general", "company", *CATEGORY_RULES]


def headline_key(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", (text or "").lower())[:300]


def categorize(text: str, sector: str | None = None) -> list[str]:
    lower = text.lower()
    tags = [name for name, pattern in CATEGORY_RULES.items() if re.search(pattern, lower)]
    mapped = SECTOR_TO_CATEGORY.get(sector or "")
    if mapped and mapped not in tags:
        tags.append(mapped)
    return tags


def store_articles(session: Session, items: list[dict], base: str, ticker: str | None = None) -> int:
    from ..ai import find_tickers
    sector = None
    if ticker:
        try:
            sector = P.market.get_company_profile(ticker).get("finnhubIndustry")
        except P.ProviderError:
            pass
    added, seen = 0, set()
    for a in items:
        url, headline = (a.get("url") or "").strip(), (a.get("headline") or "").strip()
        if not url or not headline or len(url) > 1000:
            continue
        key = headline_key(headline)
        if url in seen or key in seen:
            continue
        seen.update((url, key))
        existing = session.scalar(select(NewsArticle).where(or_(NewsArticle.url == url, NewsArticle.headline_key == key)))
        tickers = {t for t in (a.get("related") or "").split(",") if t}
        if ticker:
            tickers.add(ticker)
        if existing is not None:  # duplicate (same link or same headline syndicated): merge ticker tags only
            merged = set(filter(None, existing.tickers.split(","))) | tickers
            existing.tickers = ",".join(sorted(merged))[:400]
            continue
        text = f"{headline}. {a.get('summary') or ''}"
        tickers |= set(find_tickers(text, 5))
        tags = [base] + categorize(text, sector)
        session.add(NewsArticle(url=url, headline=headline[:1000], headline_key=key, summary=(a.get("summary") or "")[:2000],
                                source=(a.get("source") or "")[:200], provider="finnhub", category=",".join(dict.fromkeys(tags))[:60],
                                tickers=",".join(sorted(tickers))[:400],
                                published_at=datetime.fromtimestamp(a.get("datetime") or 0, tz=timezone.utc).replace(tzinfo=None)))
        added += 1
    session.commit()
    return added


def article_out(a: NewsArticle, analysis: NewsAnalysis | None = None) -> dict:
    s = score_text(f"{a.headline}. {a.summary}")
    # unescape: rows stored before providers.unescape_news still hold entities
    return {"id": a.id, "headline": html.unescape(a.headline), "summary": html.unescape(a.summary), "source": a.source, "url": a.url,
            "categories": [c for c in a.category.split(",") if c], "tickers": [t for t in a.tickers.split(",") if t],
            "published_at": a.published_at.isoformat() + "Z", "fetched_at": a.fetched_at.isoformat() + "Z",
            "sentiment": {"label": s.label, "score": round(s.score, 3), "method": "lexicon on headline + provider summary"},
            "analysis": json.loads(analysis.analysis_json) if analysis else None, "analysis_model": analysis.model if analysis else None}


@router.get("/feed")
def feed(category: str | None = None, ticker: str | None = None, q: str | None = None, sector: str | None = None,
         limit: int = 60, refresh: bool = True, session: Session = Depends(get_db)):
    warnings = []
    if refresh:
        try:
            store_articles(session, P.news_source.get_market_news("general"), "general")
            store_articles(session, P.news_source.get_market_news("merger"), "general")
            if ticker:
                t = _ticker(ticker)
                store_articles(session, P.news_source.get_company_news(t, 14), "company", t)
        except P.ProviderError as exc:
            warnings.append(f"Live news refresh failed ({exc}); showing stored articles.")
    stmt = select(NewsArticle).order_by(NewsArticle.published_at.desc())
    if category and category != "all":
        stmt = stmt.where(NewsArticle.category.contains(category))
    if sector:
        stmt = stmt.where(NewsArticle.category.contains(sector))
    if ticker:
        stmt = stmt.where(NewsArticle.tickers.contains(ticker.upper()))
    if q:
        stmt = stmt.where(or_(NewsArticle.headline.ilike(f"%{q}%"), NewsArticle.summary.ilike(f"%{q}%")))
    rows = session.scalars(stmt.limit(max(1, min(limit, 200)))).all()
    analyses = {x.article_id: x for x in session.scalars(select(NewsAnalysis).where(NewsAnalysis.article_id.in_([r.id for r in rows]))).all()}
    return {"articles": [article_out(r, analyses.get(r.id)) for r in rows], "categories": CATEGORIES, "warnings": warnings,
            "notes": "Times are publication times (UTC) from the provider; when an event occurred is not provided. Only headlines, provider summaries and links are stored."}


@router.get("/feed/watchlist")
def watchlist_feed(watchlist_id: int | None = None, session: Session = Depends(get_db)):
    from ..fin_models import WatchlistEntry
    stmt = select(WatchlistEntry.ticker)
    if watchlist_id:
        stmt = stmt.where(WatchlistEntry.watchlist_id == watchlist_id)
    tickers = list(dict.fromkeys(session.scalars(stmt).all()))[:10]
    for t in tickers:
        try:
            store_articles(session, P.news_source.get_company_news(t, 7), "company", t)
        except P.ProviderError:
            pass
    if not tickers:
        return {"tickers": [], "articles": []}
    rows = session.scalars(select(NewsArticle).where(or_(*[NewsArticle.tickers.contains(t) for t in tickers]))
                           .order_by(NewsArticle.published_at.desc()).limit(40)).all()
    return {"tickers": tickers, "articles": [article_out(r) for r in rows]}


NEWS_PROMPT = """Analyze this financial news item using ONLY the headline and provider summary below (the full article is not available).
Do not invent figures. If something is not stated, say it is not stated. Return JSON:
{"what_happened": str, "why_it_matters": str, "affected": {"companies": [str], "sectors": [str]},
"metrics_affected": [str], "what_to_monitor": [str], "sentiment": "positive|negative|neutral|mixed",
"event_timing": str or null (only if the text states when the event happened), "confidence": "low|medium|high"}"""


@router.post("/feed/{article_id}/analyze")
async def analyze_article(article_id: int, session: Session = Depends(get_db)):
    from ..ai import AINotConfigured, ask_json
    a = session.get(NewsArticle, article_id)
    if a is None:
        raise HTTPException(404, "Article not found")
    prompt = f"{NEWS_PROMPT}\n\nSource: {a.source}\nPublished: {a.published_at.isoformat()}Z\nHeadline: {a.headline}\nSummary: {a.summary or '(none)'}"
    try:
        result, model = await ask_json(prompt)
    except AINotConfigured as exc:
        raise HTTPException(503, str(exc))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    row = session.get(NewsAnalysis, a.id) or NewsAnalysis(article_id=a.id)
    row.model, row.analysis_json, row.created_at = model, json.dumps(result), utcnow()
    session.merge(row)
    session.commit()
    return article_out(a, row)


@router.post("/feed/digest")
async def digest(category: str | None = None, session: Session = Depends(get_db)):
    from ..ai import AINotConfigured, ask_json
    stmt = select(NewsArticle).where(NewsArticle.published_at >= utcnow() - timedelta(days=2)).order_by(NewsArticle.published_at.desc())
    if category and category != "all":
        stmt = stmt.where(NewsArticle.category.contains(category))
    rows = session.scalars(stmt.limit(30)).all()
    if not rows:
        raise HTTPException(404, "No articles from the last two days to summarize")
    listing = "\n".join(f"[{i + 1}] {r.source} ({r.published_at:%Y-%m-%d %H:%M}Z): {r.headline} :: {r.summary[:300]}" for i, r in enumerate(rows))
    prompt = ("Summarize these financial news items for an investor. Use only what they say; attribute claims to outlets; no invented numbers. "
              'Return JSON {"summary": str, "themes": [{"theme": str, "detail": str, "tone": "positive"|"negative"|"mixed", "items": [int]}], "watch_next": [str]}\n\n' + listing)
    try:
        result, model = await ask_json(prompt)
    except AINotConfigured as exc:
        raise HTTPException(503, str(exc))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    return {**result, "model": model, "articles": [{"n": i + 1, "headline": r.headline, "url": r.url, "source": r.source} for i, r in enumerate(rows)],
            "label": "AI-generated summary of third-party reporting"}


# ------------------------------------------------------------------ SEC filings

ITEM_RE = re.compile(r"(?im)^[ \t]*item[ \t\xa0]+(\d{1,2}[a-c]?)[ \t]*[\.:\-\u2014\u2013]")
SECTIONS = {"10-K": {"business": "1", "risk_factors": "1A", "mdna": "7", "market_risk": "7A", "financial_statements": "8"},
            "10-Q": {"financial_statements": "1", "mdna": "2", "market_risk": "3", "risk_factors": "1A"}}
LIMITS = {"business": 12000, "risk_factors": 15000, "mdna": 20000, "market_risk": 5000, "financial_statements": 15000}


def extract_sections(text: str, form: str) -> dict[str, str]:
    """Split a 10-K/10-Q into Items. The table of contents repeats every heading, so the longest span per item wins."""
    wanted = SECTIONS.get(form)
    if not wanted:
        return {"document": text[:30000]}
    marks = [(m.start(), m.group(1).upper()) for m in ITEM_RE.finditer(text)]
    out = {}
    for name, code in wanted.items():
        best = ""
        for i, (pos, c) in enumerate(marks):
            if c != code:
                continue
            end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
            if end - pos > len(best):
                best = text[pos:end]
        if best:
            out[name] = best.strip()
    return out or {"document": text[:30000]}


def risk_headline_changes(current: str, previous: str) -> dict:
    """Deterministic comparison of risk-factor paragraphs (short bold-style lines act as headings)."""
    def heads(text):
        return [l.strip() for l in text.splitlines() if 30 <= len(l.strip()) <= 300 and not l.strip().lower().startswith("item")]
    a, b = heads(previous), heads(current)
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    added = [b[j] for op, _, _, j1, j2 in sm.get_opcodes() if op in ("insert", "replace") for j in range(j1, j2)]
    removed = [a[i] for op, i1, i2, _, _ in sm.get_opcodes() if op in ("delete", "replace") for i in range(i1, i2)]
    return {"similarity": round(sm.ratio(), 3), "added": added[:25], "removed": removed[:25],
            "length_change_pct": round((len(current) - len(previous)) / len(previous) * 100, 1) if previous else None}


@router.get("/sec/{ticker}/filings")
def filings(ticker: str, form: str | None = None, session: Session = Depends(get_db)):
    try:
        data = P.sec.get_company_filings(_ticker(ticker))
    except P.ProviderError as exc:
        raise _provider_error(exc)
    rows = [f for f in data["filings"] if not form or f["form"] == form]
    analyzed = {a for a in session.scalars(select(SecFilingAnalysis.accession).where(SecFilingAnalysis.ticker == ticker.upper())).all()}
    return {**data, "filings": [{**f, "analyzed": f["accession"] in analyzed} for f in rows[:200]]}


@router.get("/sec/search")
def sec_search(q: str, ticker: str | None = None, forms: str | None = None):
    if len(q.strip()) < 2:
        raise HTTPException(400, "Search text is too short")
    try:
        return {"results": P.sec.search(q.strip(), _ticker(ticker) if ticker else None, forms)}
    except P.ProviderError as exc:
        raise _provider_error(exc)


@router.get("/sec/{ticker}/financials")
def sec_financials(ticker: str):
    try:
        return P.sec.get_financial_facts(_ticker(ticker))
    except P.ProviderError as exc:
        raise _provider_error(exc)


@router.get("/sec/analysis/{accession}")
def get_analysis(accession: str, session: Session = Depends(get_db)):
    row = session.get(SecFilingAnalysis, accession)
    if row is None:
        raise HTTPException(404, "Not analyzed yet")
    return {"accession": row.accession, "ticker": row.ticker, "form": row.form, "document_url": row.document_url, "model": row.model,
            "created_at": row.created_at.isoformat() + "Z", **json.loads(row.analysis_json)}


class AnalyzeBody(BaseModel):
    ticker: str
    accession: str = Field(pattern=r"^\d{10}-\d{2}-\d{6}$")


FILING_PROMPT = """You are summarizing an SEC filing from the excerpts below (real text from the document). Use only this text; quote figures
exactly as written and name the section they come from; never invent numbers. If a topic is not covered by the excerpts, say "Not in the extracted sections".
Return JSON with keys business_overview, revenue_segments, risk_factors, mdna, financial_statements, cash_flow, debt_obligations,
important_developments, changes_from_previous; each an object {"summary": str, "key_points": [str], "sections_used": [str]}.
Also "material_changes": [str] listing material changes in risk factors or financial performance versus the previous filing (empty if no previous filing is given)."""


@router.post("/sec/analyze")
async def analyze_filing(body: AnalyzeBody, session: Session = Depends(get_db)):
    import asyncio
    from ..ai import AINotConfigured, ask_json
    ticker = _ticker(body.ticker)
    try:
        data = await asyncio.to_thread(P.sec.get_company_filings, ticker)
    except P.ProviderError as exc:
        raise _provider_error(exc)
    filing = next((f for f in data["filings"] if f["accession"] == body.accession), None)
    if filing is None:
        raise HTTPException(404, "Filing not found in this company's recent filings")
    previous = next((f for f in data["filings"] if f["form"] == filing["form"] and f["filing_date"] < filing["filing_date"]), None)
    try:
        text = await asyncio.to_thread(P.sec.get_filing_content, filing["document_url"])
        prev_text = await asyncio.to_thread(P.sec.get_filing_content, previous["document_url"]) if previous else None
    except P.ProviderError as exc:
        raise _provider_error(exc)
    sections = extract_sections(text, filing["form"])
    prev_sections = extract_sections(prev_text, previous["form"]) if prev_text else {}
    comparison = None
    if sections.get("risk_factors") and prev_sections.get("risk_factors"):
        comparison = risk_headline_changes(sections["risk_factors"], prev_sections["risk_factors"])
    excerpt = "\n\n".join(f"=== {k.upper()} ===\n{v[:LIMITS.get(k, 20000)]}" for k, v in sections.items())
    prior = ""
    if prev_sections:
        prior = "\n\nPREVIOUS FILING (" + previous["filing_date"] + ") EXCERPTS:\n" + "\n\n".join(
            f"=== {k.upper()} ===\n{v[:6000]}" for k, v in prev_sections.items() if k in ("risk_factors", "mdna"))
    if comparison:
        prior += "\n\nDETERMINISTIC RISK-FACTOR HEADING DIFF: " + json.dumps(comparison)[:4000]
    prompt = f"{FILING_PROMPT}\n\nCompany: {data['name']} ({ticker}). Form {filing['form']} filed {filing['filing_date']} for period {filing['report_date']}.\n\nCURRENT FILING EXCERPTS:\n{excerpt}{prior}"
    try:
        result, model = await ask_json(prompt)
    except AINotConfigured as exc:
        raise HTTPException(503, str(exc))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    payload = {"analysis": result, "filing": filing, "previous_filing": previous, "risk_factor_comparison": comparison,
               "sections_found": {k: len(v) for k, v in sections.items()},
               "label": "AI summary of the filing text; verify figures against the linked SEC document."}
    row = session.get(SecFilingAnalysis, body.accession) or SecFilingAnalysis(accession=body.accession)
    row.ticker, row.form, row.document_url, row.model, row.analysis_json, row.created_at = ticker, filing["form"], filing["document_url"], model, json.dumps(payload), utcnow()
    session.merge(row)
    session.commit()
    return get_analysis(body.accession, session)


# ------------------------------------------------------------------ AI research assistant

class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    session_id: int | None = None


@router.get("/research/sessions")
def sessions(session: Session = Depends(get_db)):
    return {"sessions": [{"id": s.id, "title": s.title, "created_at": s.created_at.isoformat() + "Z"}
                         for s in session.scalars(select(ResearchSession).order_by(ResearchSession.created_at.desc()).limit(100)).all()]}


@router.get("/research/sessions/{sid}")
def session_detail(sid: int, session: Session = Depends(get_db)):
    s = session.get(ResearchSession, sid)
    if s is None:
        raise HTTPException(404, "Session not found")
    msgs = session.scalars(select(ResearchMessage).where(ResearchMessage.session_id == sid).order_by(ResearchMessage.id)).all()
    return {"id": s.id, "title": s.title, "messages": [{"id": m.id, "role": m.role, "content": json.loads(m.content_json),
                                                        "created_at": m.created_at.isoformat() + "Z"} for m in msgs]}


@router.delete("/research/sessions/{sid}")
def delete_session(sid: int, session: Session = Depends(get_db)):
    s = session.get(ResearchSession, sid)
    if s is None:
        raise HTTPException(404, "Session not found")
    for m in session.scalars(select(ResearchMessage).where(ResearchMessage.session_id == sid)).all():
        session.delete(m)
    session.delete(s)
    session.commit()
    return {"deleted": sid}


@router.post("/research/ask")
async def ask(body: AskBody, session: Session = Depends(get_db)):
    from ..ai import AINotConfigured, research
    s = session.get(ResearchSession, body.session_id) if body.session_id else None
    if body.session_id and s is None:
        raise HTTPException(404, "Session not found")
    history = []
    if s is not None:
        msgs = session.scalars(select(ResearchMessage).where(ResearchMessage.session_id == s.id).order_by(ResearchMessage.id)).all()
        pending = None
        for m in msgs:
            c = json.loads(m.content_json)
            if m.role == "user":
                pending = c.get("question")
            elif pending:
                history.append({"question": pending, "summary": c.get("summary", "")})
    try:
        answer = await research(body.question, session, history)
    except AINotConfigured as exc:
        raise HTTPException(503, str(exc))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    if s is None:
        s = ResearchSession(title=body.question[:200])
        session.add(s)
        session.flush()
    session.add(ResearchMessage(session_id=s.id, role="user", content_json=json.dumps({"question": body.question})))
    session.add(ResearchMessage(session_id=s.id, role="assistant", content_json=json.dumps(answer)))
    session.commit()
    return {"session_id": s.id, "answer": answer}
