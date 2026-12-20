"""Gemini access shared by all AI features. Keys stay on the backend; prompts carry only retrieved context.

`ask_json` tries the main model, then falls back to the article model when the main quota is out.
`research` is the retrieval-augmented assistant: it gathers numbered sources from the data layer and
the database, asks Gemini for a structured answer, then validates that every cited source exists and
that "verified_data" sections cite at least one verified source (otherwise they are downgraded).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import providers as P
from .routers import news as earnings

log = logging.getLogger(__name__)

KINDS = ("verified_data", "third_party_reporting", "ai_interpretation", "hypothetical")


class AINotConfigured(RuntimeError):
    pass


async def ask_json(prompt: str, models: tuple[str, ...] = ()) -> tuple[dict, str]:
    """models: tried first, before the configured GEMINI_MODEL and GEMINI_ARTICLE_MODEL."""
    if not earnings.GEMINI_API_KEY:
        raise AINotConfigured("GEMINI_API_KEY is not set in backend/.env")
    errors = []
    async with httpx.AsyncClient(timeout=120) as client:
        for model in dict.fromkeys((*models, earnings.GEMINI_MODEL, earnings.GEMINI_ARTICLE_MODEL)):
            if earnings.gemini_paused(model):
                errors.append(f"{model}: paused after quota exhaustion")
                continue
            try:
                result = await earnings.gemini(client, prompt, model)
                if isinstance(result, dict):
                    return result, model
                errors.append(f"{model}: unexpected response shape")
            except Exception as exc:
                log.warning("Gemini %s failed: %r", model, exc)
                errors.append(f"{model}: {exc}")
    raise RuntimeError("AI request failed: " + "; ".join(errors))


# ------------------------------------------------------------------ retrieval

STOP = {"A", "I", "AI", "CEO", "CFO", "GDP", "CPI", "PCE", "ETF", "IPO", "EPS", "US", "USA", "FED", "SEC", "FOMC", "EV",
        "PE", "ROE", "ROA", "FCF", "DCF", "Q", "YOY", "QOQ", "TTM", "IT", "ON", "OR", "AND", "THE", "FOR", "IS", "ARE",
        "ALL", "ANY", "NOW", "BE", "BY", "SO", "TO", "UP", "VS", "K", "MY", "OF", "AT", "AN", "AM", "AS", "DO", "GO", "IN"}
ALIASES = {"google": "GOOGL", "alphabet": "GOOGL", "facebook": "META", "nvidia": "NVDA", "microsoft": "MSFT", "apple": "AAPL",
           "amazon": "AMZN", "tesla": "TSLA", "walmart": "WMT", "target": "TGT", "netflix": "NFLX", "broadcom": "AVGO",
           "oracle": "ORCL", "costco": "COST", "berkshire": "BRK-B", "jpmorgan": "JPM", "visa": "V", "mastercard": "MA",
           "salesforce": "CRM", "adobe": "ADBE", "intel": "INTC", "amd": "AMD", "micron": "MU", "disney": "DIS",
           "exxon": "XOM", "chevron": "CVX", "pfizer": "PFE", "boeing": "BA", "nike": "NKE", "starbucks": "SBUX",
           "mcdonald's": "MCD", "mcdonalds": "MCD", "coca-cola": "KO", "pepsico": "PEP", "palantir": "PLTR", "meta": "META"}
MACRO_WORDS = ("inflation", "cpi", "pce", "fed", "federal reserve", "interest rate", "rates", "yield", "treasury", "gdp",
               "unemployment", "jobs", "recession", "curve", "economy", "macro", "fomc", "payroll")
PORTFOLIO_WORDS = ("my portfolio", "my holdings", "my investments", "my positions", "portfolio's", "my stocks")
SCREEN_WORDS = ("which companies", "which mega-cap", "find companies", "screen", "which stocks", "find stocks", "mega-cap companies", "mega cap")
FILING_WORDS = ("10-k", "10k", "10-q", "10q", "8-k", "annual report", "filing", "risk factor")


def find_tickers(question: str, limit: int = 4) -> list[str]:
    found: list[str] = []
    lower = question.lower()
    for name, ticker in ALIASES.items():
        if re.search(rf"\b{re.escape(name)}\b", lower) and ticker not in found:
            found.append(ticker)
    try:
        table = P.cached("sec:tickers", timedelta(days=7), "sec",
                         lambda: P.sec._get("https://www.sec.gov/files/company_tickers.json").json())
        known = {row["ticker"].upper() for row in table.values()}
    except P.ProviderError:
        known = set()
    for token in re.findall(r"\$?\b[A-Z]{1,5}(?:\.[A-Z])?\b", question):
        token = token.lstrip("$")
        if token not in STOP and token in known and token not in found:
            found.append(token)
    return found[:limit]


class Sources:
    def __init__(self):
        self.items: list[dict] = []

    def add(self, kind: str, title: str, data, url: str | None = None, provider: str = "", as_of: str | None = None) -> str:
        sid = f"S{len(self.items) + 1}"
        self.items.append({"id": sid, "kind": kind, "title": title, "url": url, "provider": provider, "as_of": as_of, "data": data})
        return sid

    def prompt_block(self) -> str:
        return "\n".join(f"[{s['id']}] ({s['kind']}; {s['provider']}; as of {s['as_of'] or 'n/a'}) {s['title']}\n"
                         f"{json.dumps(s['data'], default=str)[:6000]}" for s in self.items)

    def public(self) -> list[dict]:
        return [{k: s[k] for k in ("id", "kind", "title", "url", "provider", "as_of")} for s in self.items]


METRIC_KEYS = {"marketCapitalization": "market_cap_musd", "peTTM": "pe_ttm", "forwardPE": "forward_pe", "psTTM": "ps_ttm",
               "pb": "pb", "revenueGrowthTTMYoy": "revenue_growth_ttm_yoy_pct", "revenueGrowthQuarterlyYoy": "revenue_growth_q_yoy_pct",
               "epsGrowthTTMYoy": "eps_growth_ttm_yoy_pct", "grossMarginTTM": "gross_margin_ttm_pct",
               "operatingMarginTTM": "operating_margin_ttm_pct", "operatingMargin5Y": "operating_margin_5y_avg_pct",
               "netProfitMarginTTM": "net_margin_ttm_pct", "roeTTM": "roe_ttm_pct", "totalDebt/totalEquityQuarterly": "debt_to_equity",
               "currentDividendYieldTTM": "dividend_yield_pct", "52WeekPriceReturnDaily": "return_52w_pct", "beta": "beta",
               "evEbitdaTTM": "ev_ebitda_ttm"}


def company_sources(src: Sources, ticker: str, include_filing: bool, session: Session) -> None:
    now = datetime.now(timezone.utc).isoformat()
    try:
        quote = P.market.get_quote(ticker)
        src.add("verified_data", f"{ticker} quote", {k: quote.get(k) for k in ("name", "price", "previous_close", "change_pct", "fifty_two_week_high", "fifty_two_week_low", "currency")},
                f"https://finance.yahoo.com/quote/{ticker}", "Yahoo Finance", quote.get("as_of"))
    except P.ProviderError as exc:
        src.add("verified_data", f"{ticker} quote unavailable", {"error": str(exc)}, provider="Yahoo Finance")
    try:
        metrics = P.market.get_metrics(ticker)
        profile = P.market.get_company_profile(ticker)
        src.add("verified_data", f"{ticker} fundamentals (TTM unless noted)",
                {"name": profile.get("name"), "industry": profile.get("finnhubIndustry"), **{v: metrics.get(k) for k, v in METRIC_KEYS.items()}},
                None, "Finnhub", now[:10])
    except P.ProviderError as exc:
        log.info("fundamentals unavailable for %s: %s", ticker, exc)
    try:
        history = P.market.get_earnings(ticker)
        if history:
            src.add("verified_data", f"{ticker} reported EPS vs consensus, recent quarters",
                    [{k: q.get(k) for k in ("period", "actual", "estimate", "surprisePercent")} for q in history], None, "Finnhub", now[:10])
    except P.ProviderError:
        pass
    row = session.scalar(select(earnings.EarningsNewsEvent).where(earnings.EarningsNewsEvent.ticker == ticker)
                         .order_by(earnings.EarningsNewsEvent.earnings_date.desc()))
    if row is not None:
        event = earnings.unpack(row)
        src.add("verified_data", f"{ticker} latest earnings report ({event.get('earnings_date')}): reported figures and consensus",
                {"eps_actual": event.get("eps_actual"), "eps_estimate": event.get("eps_estimate"), "revenue_actual": event.get("revenue_actual"),
                 "revenue_estimate": event.get("revenue_estimate"), "price_reaction": event.get("price_reaction")}, None, "Finnhub / Yahoo", event.get("earnings_date"))
        if event.get("synthesis"):
            src.add("ai_interpretation", f"{ticker} earlier AI synthesis of post-earnings coverage", event["synthesis"], None, "Gemini (stored)", event.get("last_refreshed"))
    try:
        for article in sorted(P.news_source.get_company_news(ticker, 10), key=lambda a: -(a.get("datetime") or 0))[:6]:
            ts = datetime.fromtimestamp(article.get("datetime") or 0, tz=timezone.utc).isoformat()
            src.add("third_party_reporting", f"{article.get('source')}: {article.get('headline')}", {"summary": (article.get("summary") or "")[:500]},
                    article.get("url"), article.get("source") or "news", ts)
    except P.ProviderError:
        pass
    if include_filing:
        from .fin_models import SecFilingAnalysis
        stored = session.scalar(select(SecFilingAnalysis).where(SecFilingAnalysis.ticker == ticker).order_by(SecFilingAnalysis.created_at.desc()))
        if stored is not None:
            src.add("ai_interpretation", f"{ticker} {stored.form} AI filing summary (from the SEC document)", json.loads(stored.analysis_json), stored.document_url, "Gemini over SEC EDGAR", stored.created_at.date().isoformat())
        try:
            filings = P.sec.get_company_filings(ticker)
            latest = next((f for f in filings["filings"] if f["form"] in ("10-K", "10-Q")), None)
            if latest:
                from .routers.research import extract_sections
                text = P.sec.get_filing_content(latest["document_url"])
                sections = extract_sections(text, latest["form"])
                src.add("verified_data", f"{ticker} {latest['form']} filed {latest['filing_date']} (excerpts)",
                        {k: v[:2500] for k, v in sections.items()}, latest["document_url"], "SEC EDGAR", latest["filing_date"])
        except P.ProviderError as exc:
            log.info("filing unavailable for %s: %s", ticker, exc)


def gather(question: str, session: Session, scope: str | None = None) -> tuple[Sources, list[str]]:
    src = Sources()
    lower = question.lower()
    tickers = [] if scope == "macro" else find_tickers(question)
    for ticker in tickers:
        company_sources(src, ticker, any(w in lower for w in FILING_WORDS), session)
    if scope == "macro" or any(w in lower for w in MACRO_WORDS):
        from .routers.macro import snapshot
        snap = snapshot(compact=True)
        src.add("verified_data", "US macro indicators (latest, previous, 1 year ago)", snap["indicators"], "https://fred.stlouisfed.org/", "FRED", snap.get("as_of"))
        src.add("verified_data", "US Treasury yield curve (now, 1 month ago, 1 year ago)", snap["yield_curve"], "https://fred.stlouisfed.org/", "FRED", snap.get("as_of"))
        try:
            for article in P.news_source.get_market_news("general")[:8]:
                src.add("third_party_reporting", f"{article.get('source')}: {article.get('headline')}", {"summary": (article.get("summary") or "")[:400]},
                        article.get("url"), article.get("source") or "news", datetime.fromtimestamp(article.get("datetime") or 0, tz=timezone.utc).isoformat())
        except P.ProviderError:
            pass
    if any(w in lower for w in PORTFOLIO_WORDS):
        from .routers.portfolio import all_portfolio_snapshots
        src.add("verified_data", "User's portfolios (from the local transaction ledger)", all_portfolio_snapshots(session), None, "Local database", date.today().isoformat())
    if any(w in lower for w in SCREEN_WORDS):
        from .routers.markets import screener_rows
        rows = screener_rows(session)
        compact = [{"ticker": r["ticker"], "sector": r["sector"], "market_cap_usd_b": round((r["market_cap"] or 0) / 1e9, 1),
                    "revenue_growth_q_yoy_pct": r["revenue_growth_quarterly"], "revenue_growth_ttm_yoy_pct": r["revenue_growth"],
                    "revenue_growth_accelerating": (r["revenue_growth_quarterly"] is not None and r["revenue_growth"] is not None and r["revenue_growth_quarterly"] > r["revenue_growth"]),
                    "operating_margin_ttm_pct": r["operating_margin"], "operating_margin_5y_avg_pct": r["operating_margin_5y"],
                    "pe_ttm": r["pe"], "forward_pe": r["forward_pe"]} for r in rows]
        src.add("verified_data", "Screener universe fundamentals (derived flags computed by the app)", compact, None, "Finnhub", rows[0]["fetched_at"] if rows else None)
    if not src.items:
        try:
            for article in P.news_source.get_market_news("general")[:10]:
                src.add("third_party_reporting", f"{article.get('source')}: {article.get('headline')}", {"summary": (article.get("summary") or "")[:400]},
                        article.get("url"), article.get("source") or "news", datetime.fromtimestamp(article.get("datetime") or 0, tz=timezone.utc).isoformat())
        except P.ProviderError:
            pass
    return src, tickers


RESEARCH_RULES = """You are a careful financial research assistant inside a personal research tool.
Use ONLY the numbered sources below. Every number you state must appear in a cited source; never invent figures,
estimates, guidance, or dates. If the sources do not answer something, say so plainly.
Classify every section with kind:
- verified_data: figures from sources marked verified_data (market data, fundamentals, filings, the user's ledger). Cite them.
- third_party_reporting: what news outlets report (sources marked third_party_reporting). Attribute and cite.
- ai_interpretation: your analysis and reasoning. Cite the sources it rests on. Correlation is not causation.
- hypothetical: scenarios or conditional what-ifs. Never present them as forecasts or facts.
Do not give personalized buy/sell advice. Return JSON:
{"title": str, "summary": str (2-4 sentences), "sections": [{"heading": str, "kind": one of the four kinds,
"content": str (plain text, may use short "- " bullet lines), "source_ids": ["S1", ...]}],
"limitations": [str], "follow_up_questions": [str]}"""


def validate_answer(answer: dict, sources: Sources) -> dict:
    by_id = {s["id"]: s for s in sources.items}
    sections = []
    for section in answer.get("sections") or []:
        if not isinstance(section, dict):
            continue
        kind = section.get("kind") if section.get("kind") in KINDS else "ai_interpretation"
        ids = [i for i in section.get("source_ids") or [] if i in by_id]
        note = None
        if kind == "verified_data" and not any(by_id[i]["kind"] == "verified_data" for i in ids):
            kind, note = "ai_interpretation", "Relabelled: this section did not cite a verified data source."
        if kind == "third_party_reporting" and not ids:
            kind, note = "ai_interpretation", "Relabelled: no news source was cited."
        sections.append({"heading": str(section.get("heading") or ""), "kind": kind, "content": str(section.get("content") or ""),
                         "source_ids": ids, **({"validation_note": note} if note else {})})
    return {"title": str(answer.get("title") or "Research answer"), "summary": str(answer.get("summary") or ""), "sections": sections,
            "limitations": [str(x) for x in answer.get("limitations") or []], "follow_up_questions": [str(x) for x in answer.get("follow_up_questions") or []][:4]}


async def research(question: str, session: Session, history: list[dict] | None = None, scope: str | None = None) -> dict:
    import asyncio
    src, tickers = await asyncio.to_thread(gather, question, session, scope)
    previous = "\n".join(f"Earlier question: {h['question']}\nEarlier answer summary: {h.get('summary', '')}" for h in (history or [])[-3:])
    extra = ("\nThis is a macroeconomic question: distinguish historical relationships from causal conclusions and from forecasts." if scope == "macro" else "")
    prompt = f"{RESEARCH_RULES}{extra}\n\nToday is {date.today().isoformat()}.\n{previous}\n\nQuestion: {question}\n\nSOURCES:\n{src.prompt_block()}"
    raw, model = await ask_json(prompt)
    return {**validate_answer(raw, src), "sources": src.public(), "tickers": tickers, "model": model,
            "generated_at": datetime.now(timezone.utc).isoformat()}
