"""Market overview, quotes, charts, stock screener and watchlists."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import providers as P
from ..db import SessionLocal, get_db
from ..fin_models import SecurityMetrics, Watchlist, WatchlistEntry, utcnow
from ..models import WatchlistItem

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["markets"])

INDICES = [("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq Composite"), ("^DJI", "Dow Jones Industrial Average"),
           ("^RUT", "Russell 2000"), ("^VIX", "CBOE Volatility Index")]
YIELDS = [("^IRX", "13-week T-bill"), ("^FVX", "5-year Treasury"), ("^TNX", "10-year Treasury"), ("^TYX", "30-year Treasury")]
SECTORS = [("XLK", "Technology"), ("XLF", "Financials"), ("XLV", "Health Care"), ("XLY", "Consumer Discretionary"),
           ("XLP", "Consumer Staples"), ("XLE", "Energy"), ("XLI", "Industrials"), ("XLC", "Communication Services"),
           ("XLU", "Utilities"), ("XLB", "Materials"), ("XLRE", "Real Estate")]
# Screener universe: large US companies (single share class tickers) plus any watchlist ticker.
# shortcut: fixed list of ~110 large caps; a full-market universe needs a paid screener feed.
UNIVERSE = """AAPL MSFT NVDA GOOGL AMZN META AVGO TSLA LLY JPM V WMT XOM UNH MA ORCL COST HD PG JNJ NFLX ABBV BAC KO CRM
CVX MRK AMD PEP TMO ADBE WFC CSCO ACN LIN MCD ABT IBM GE PM DIS INTU TXN QCOM CAT VZ AMGN NOW ISRG GS PFE T CMCSA
SPGI MS RTX NEE UBER BKNG LOW HON AMAT UNP PGR BLK SYK ETN TJX C BSX VRTX LMT PANW ADP MU ADI GILD MDT SCHW DE CB
MMC PLD ANET SBUX LRCX KLAC BMY INTC TMUS SO MO ELV AMT DUK UPS SHW NKE ZTS CI ICE CME PYPL CL APH MCK EQIX PLTR
TGT BA CRWD SNOW ABNB""".split()
SCREENER_STALE = timedelta(hours=20)
screener_state = {"running": False, "done": 0, "total": 0, "errors": [], "started_at": None, "finished_at": None}
_screener_lock = threading.Lock()


def _ticker(value: str) -> str:
    try:
        return P.clean_ticker(value)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


def _provider_error(exc: Exception) -> HTTPException:
    return HTTPException(503 if isinstance(exc, P.NotConfigured) else 502, str(exc))


# ------------------------------------------------------------------ overview & quotes

def _quote_rows(pairs):
    quotes = P.market.get_quotes([s for s, _ in pairs])
    return [{**quotes[s], "label": label} for s, label in pairs]


@router.get("/markets/overview")
def market_overview():
    return {"indices": _quote_rows(INDICES), "yields": _quote_rows(YIELDS), "sectors": _quote_rows(SECTORS),
            "notes": {"yields": "Yahoo quotes Treasury yields in percent (4.25 = 4.25%).",
                      "delay": "Quotes come from Yahoo Finance's public chart API and may be delayed."}}


RANGES = {"1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "ytd", "max"}
INTRADAY_VIEWS = {"1h", "1d", "1w"}


@router.get("/markets/chart/{symbol}")
def chart(symbol: str, range: str = "1y"):
    if range in INTRADAY_VIEWS:
        try:
            data = P.market.get_intraday(_ticker(symbol), range)
        except P.ProviderError as exc:
            raise _provider_error(exc)
        return {"symbol": symbol.upper(), "range": range, "intraday": True, **data}
    if range not in RANGES:
        raise HTTPException(400, f"range must be one of {sorted(RANGES | INTRADAY_VIEWS)}")
    try:
        rows = P.market.get_historical_prices(_ticker(symbol), range)
    except P.ProviderError as exc:
        raise _provider_error(exc)
    return {"symbol": symbol.upper(), "range": range, "prices": [{"date": r["date"], "close": r["close"], "adj_close": r["adj_close"], "volume": r["volume"]} for r in rows]}


@router.get("/markets/live/{symbol}")
async def live_price(symbol: str, request: Request):
    """Server-Sent Events: {symbol, price, time(ms)} on each trade (Finnhub websocket), at most 2 per second."""
    from ..config import FINNHUB_API_KEY
    from ..live import feed
    if not FINNHUB_API_KEY:
        raise HTTPException(503, "Add FINNHUB_API_KEY to backend/.env for live prices.")
    symbol = _ticker(symbol)
    queue = await feed.subscribe(symbol)

    async def events():
        try:
            yield ": connected\n\n"
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), 15)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"  # no trades (e.g. market closed); keeps proxies from closing the stream
                    continue
                while not queue.empty():
                    event = queue.get_nowait()
                yield f"data: {json.dumps(event)}\n\n"
                await asyncio.sleep(0.5)
        finally:
            await feed.unsubscribe(symbol, queue)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/markets/quote/{symbol}")
def quote_detail(symbol: str):
    symbol = _ticker(symbol)
    try:
        quote = P.market.get_quote(symbol)
    except P.ProviderError as exc:
        raise _provider_error(exc)
    out = {"quote": quote, "profile": None, "metrics": None}
    try:
        out["profile"] = P.market.get_company_profile(symbol) or None
        out["metrics"] = normalize_metrics(P.market.get_metrics(symbol), out["profile"] or {}, quote)
    except P.ProviderError as exc:
        out["fundamentals_error"] = str(exc)
    return out


@router.get("/markets/news/{symbol}")
def company_news(symbol: str, days: int = 7):
    try:
        items = P.news_source.get_company_news(_ticker(symbol), max(1, min(days, 30)))
    except P.ProviderError as exc:
        raise _provider_error(exc)
    seen, out = set(), []
    for a in sorted(items, key=lambda a: -(a.get("datetime") or 0)):
        key = (a.get("headline") or "").strip().lower()
        if key in seen or not a.get("url"):
            continue
        seen.add(key)
        out.append({"headline": a.get("headline"), "source": a.get("source"), "url": a.get("url"), "summary": a.get("summary"),
                    "published_at": datetime.fromtimestamp(a.get("datetime") or 0, tz=timezone.utc).isoformat()})
    return {"symbol": symbol.upper(), "articles": out[:40]}


# Stored in the data_cache table, so a summary survives backend restarts until it is an hour old.
SUMMARY_TTL = timedelta(hours=1)


@router.post("/markets/news/{symbol}/summary")
async def company_news_summary(symbol: str, refresh: bool = False):
    """AI summary of a ticker's last 7 days of news (headlines + provider summaries), cached for an hour per ticker."""
    from starlette.concurrency import run_in_threadpool
    from ..ai import AINotConfigured, ask_json
    symbol = _ticker(symbol)
    key = f"newssummary:{symbol}"
    with SessionLocal() as session:
        row = session.get(P.DataCache, key)
        if row and not refresh and P.utcnow() - row.fetched_at < SUMMARY_TTL:
            return {**json.loads(row.payload_json), "cached": True}
    articles = (await run_in_threadpool(company_news, symbol))["articles"][:30]
    if not articles:
        raise HTTPException(404, f"No news about {symbol} from the last 7 days to summarize")
    listing = "\n".join(f"[{i + 1}] {a['source']} ({a['published_at'][:16]}Z): {a['headline']} :: {(a.get('summary') or '')[:300]}" for i, a in enumerate(articles))
    prompt = (f"Summarize the recent news about {symbol} for an investor. Use only what these items say; attribute claims to outlets; no invented numbers. "
              'Return JSON {"summary": str, "themes": [{"theme": str, "detail": str, "tone": "positive"|"negative"|"mixed", "items": [int]}], "watch_next": [str]}\n\n' + listing)
    try:
        result, model = await ask_json(prompt)
    except AINotConfigured as exc:
        raise HTTPException(503, str(exc))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    out = {**result, "model": model, "ticker": symbol, "generated_at": datetime.now(timezone.utc).isoformat(),
           "articles": [{"n": i + 1, "headline": a["headline"], "url": a["url"], "source": a["source"]} for i, a in enumerate(articles)],
           "label": f"AI summary of {len(articles)} headlines and provider summaries (not full articles), last 7 days"}
    with SessionLocal() as session:
        session.merge(P.DataCache(key=key, source="ai", payload_json=json.dumps(out), fetched_at=P.utcnow()))
        session.commit()
    return out


# ------------------------------------------------------------------ screener

def _m(metrics: dict, *keys):
    for key in keys:
        value = metrics.get(key)
        if isinstance(value, (int, float)):
            return float(value)
    return None


def normalize_metrics(metrics: dict, profile: dict, quote: dict | None) -> dict:
    """Finnhub ratios as delivered: margins, growth, returns and yields are percentages (12.5 = 12.5%)."""
    cap_m = _m(profile, "marketCapitalization") or _m(metrics, "marketCapitalization")
    return {
        "price": (quote or {}).get("price"), "change_pct": (quote or {}).get("change_pct"),
        "market_cap": cap_m * 1e6 if cap_m else None,
        "pe": _m(metrics, "peTTM", "peExclExtraTTM"), "forward_pe": _m(metrics, "forwardPE"),
        "ps": _m(metrics, "psTTM"), "pb": _m(metrics, "pbQuarterly", "pb", "pbAnnual"),
        "revenue_growth": _m(metrics, "revenueGrowthTTMYoy"), "revenue_growth_quarterly": _m(metrics, "revenueGrowthQuarterlyYoy"),
        "eps_growth": _m(metrics, "epsGrowthTTMYoy"), "gross_margin": _m(metrics, "grossMarginTTM"),
        "operating_margin": _m(metrics, "operatingMarginTTM"), "operating_margin_5y": _m(metrics, "operatingMargin5Y"),
        "net_margin": _m(metrics, "netProfitMarginTTM"), "roe": _m(metrics, "roeTTM"), "roa": _m(metrics, "roaTTM"),
        "debt_to_equity": _m(metrics, "totalDebt/totalEquityQuarterly", "totalDebt/totalEquityAnnual"),
        "dividend_yield": _m(metrics, "currentDividendYieldTTM", "dividendYieldIndicatedAnnual"),
        "perf_52w": _m(metrics, "52WeekPriceReturnDaily"),
        "avg_volume": (_m(metrics, "3MonthAverageTradingVolume") or 0) * 1e6 or None,  # Finnhub reports millions of shares
        "beta": _m(metrics, "beta"), "ev_ebitda": _m(metrics, "evEbitdaTTM"), "ev_revenue": _m(metrics, "evRevenueTTM"),
        "enterprise_value": (_m(metrics, "enterpriseValue") or 0) * 1e6 or None,
        "eps_ttm": _m(metrics, "epsTTM", "epsExclExtraItemsTTM"),
        "high_52w": _m(metrics, "52WeekHigh"), "low_52w": _m(metrics, "52WeekLow"),
    }


def universe(session: Session) -> list[str]:
    extra = set(session.scalars(select(WatchlistEntry.ticker)).all())
    extra |= set(session.scalars(select(SecurityMetrics.ticker)).all())
    return list(dict.fromkeys(UNIVERSE + sorted(extra)))


def refresh_security(session: Session, ticker: str) -> SecurityMetrics:
    profile = P.market.get_company_profile(ticker)
    metrics = P.market.get_metrics(ticker)
    try:
        quote = P.market.get_quote(ticker)
    except P.ProviderError:
        quote = None
    row = session.get(SecurityMetrics, ticker) or SecurityMetrics(ticker=ticker)
    row.name = profile.get("name") or (quote or {}).get("name") or ticker
    row.sector = profile.get("finnhubIndustry") or ""
    row.exchange = profile.get("exchange") or ""
    row.currency = profile.get("currency") or ""
    row.metrics_json = json.dumps(normalize_metrics(metrics, profile, quote))
    row.source, row.fetched_at = "finnhub+yahoo", utcnow()
    session.merge(row)
    session.commit()
    return row


def run_screener_refresh(only_stale: bool = True) -> None:
    if not _screener_lock.acquire(blocking=False):
        return
    try:
        with SessionLocal() as session:
            tickers = universe(session)
            fresh = {t for t, at in session.execute(select(SecurityMetrics.ticker, SecurityMetrics.fetched_at)).all() if utcnow() - at < SCREENER_STALE}
            todo = [t for t in tickers if not (only_stale and t in fresh)]
            screener_state.update(running=True, done=0, total=len(todo), errors=[], started_at=datetime.now(timezone.utc).isoformat())
            for ticker in todo:
                try:
                    refresh_security(session, ticker)
                except Exception as exc:
                    session.rollback()
                    screener_state["errors"].append(f"{ticker}: {exc}")
                screener_state["done"] += 1
    finally:
        screener_state.update(running=False, finished_at=datetime.now(timezone.utc).isoformat())
        _screener_lock.release()


def screener_rows(session: Session) -> list[dict]:
    rows = session.scalars(select(SecurityMetrics)).all()
    return [{"ticker": r.ticker, "name": r.name, "sector": r.sector, "exchange": r.exchange, "currency": r.currency,
             "fetched_at": r.fetched_at.isoformat() + "Z", **json.loads(r.metrics_json)} for r in rows]


@router.get("/screener")
def screener(session: Session = Depends(get_db)):
    return {"rows": screener_rows(session), "state": screener_state, "universe_size": len(universe(session)),
            "units": "Margins, growth, ROE/ROA, dividend yield and 52-week performance are percentages. Market cap and volume are absolute.",
            "sources": "Fundamentals: Finnhub basic financials (TTM). Prices: Yahoo Finance."}


@router.post("/screener/refresh")
def screener_refresh(full: bool = False):
    if not P.FINNHUB_API_KEY:
        raise HTTPException(503, "FINNHUB_API_KEY is not set in backend/.env")
    if not screener_state["running"]:
        threading.Thread(target=run_screener_refresh, kwargs={"only_stale": not full}, daemon=True).start()
    return {"started": True, "state": screener_state}


class TickerBody(BaseModel):
    ticker: str = Field(min_length=1, max_length=12)


@router.post("/screener/universe")
def screener_add(body: TickerBody, session: Session = Depends(get_db)):
    ticker = _ticker(body.ticker)
    try:
        row = refresh_security(session, ticker)
    except P.ProviderError as exc:
        raise _provider_error(exc)
    return {"added": ticker, "name": row.name}


# ------------------------------------------------------------------ watchlists

def ensure_default_watchlist(session: Session) -> None:
    """First run: carry the original single watchlist over into a named list."""
    if session.scalar(select(Watchlist.id).limit(1)) is not None:
        return
    wl = Watchlist(name="My Watchlist")
    session.add(wl)
    session.flush()
    for item in session.scalars(select(WatchlistItem)).all():
        if not item.company.is_benchmark:
            session.add(WatchlistEntry(watchlist_id=wl.id, ticker=item.company.ticker))
    session.commit()


class WatchlistBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)


@router.get("/watchlists")
def list_watchlists(session: Session = Depends(get_db)):
    ensure_default_watchlist(session)
    lists = session.scalars(select(Watchlist).order_by(Watchlist.created_at)).all()
    counts = {}
    for entry in session.scalars(select(WatchlistEntry)).all():
        counts.setdefault(entry.watchlist_id, []).append(entry.ticker)
    return {"watchlists": [{"id": w.id, "name": w.name, "tickers": counts.get(w.id, [])} for w in lists]}


@router.post("/watchlists")
def create_watchlist(body: WatchlistBody, session: Session = Depends(get_db)):
    name = body.name.strip()
    if session.scalar(select(Watchlist).where(Watchlist.name == name)):
        raise HTTPException(409, "A watchlist with that name exists")
    wl = Watchlist(name=name)
    session.add(wl)
    session.commit()
    return {"id": wl.id, "name": wl.name, "tickers": []}


@router.patch("/watchlists/{watchlist_id}")
def rename_watchlist(watchlist_id: int, body: WatchlistBody, session: Session = Depends(get_db)):
    wl = session.get(Watchlist, watchlist_id) or _404("Watchlist")
    wl.name = body.name.strip()
    session.commit()
    return {"id": wl.id, "name": wl.name}


@router.delete("/watchlists/{watchlist_id}")
def delete_watchlist(watchlist_id: int, session: Session = Depends(get_db)):
    wl = session.get(Watchlist, watchlist_id) or _404("Watchlist")
    for entry in session.scalars(select(WatchlistEntry).where(WatchlistEntry.watchlist_id == wl.id)).all():
        session.delete(entry)
    session.delete(wl)
    session.commit()
    return {"deleted": watchlist_id}


def _404(what: str):
    raise HTTPException(404, f"{what} not found")


@router.post("/watchlists/{watchlist_id}/items")
def add_watch_item(watchlist_id: int, body: TickerBody, session: Session = Depends(get_db)):
    session.get(Watchlist, watchlist_id) or _404("Watchlist")
    ticker = _ticker(body.ticker)
    try:
        quote = P.market.get_quote(ticker)  # reject symbols no provider recognizes
    except P.ProviderError:
        raise HTTPException(404, f"No market data found for {ticker}")
    if not session.scalar(select(WatchlistEntry).where(WatchlistEntry.watchlist_id == watchlist_id, WatchlistEntry.ticker == ticker)):
        session.add(WatchlistEntry(watchlist_id=watchlist_id, ticker=ticker))
        session.commit()
    return {"added": ticker, "name": quote.get("name")}


@router.delete("/watchlists/{watchlist_id}/items/{ticker}")
def remove_watch_item(watchlist_id: int, ticker: str, session: Session = Depends(get_db)):
    entry = session.scalar(select(WatchlistEntry).where(WatchlistEntry.watchlist_id == watchlist_id, WatchlistEntry.ticker == ticker.upper())) or _404("Entry")
    session.delete(entry)
    session.commit()
    return {"removed": ticker.upper()}


@router.get("/watchlists/{watchlist_id}")
def watchlist_detail(watchlist_id: int, session: Session = Depends(get_db)):
    wl = session.get(Watchlist, watchlist_id) or _404("Watchlist")
    entries = session.scalars(select(WatchlistEntry).where(WatchlistEntry.watchlist_id == wl.id).order_by(WatchlistEntry.added_at)).all()
    rows = []
    for entry in entries:
        row = {"ticker": entry.ticker, "added_at": entry.added_at.isoformat() + "Z"}
        try:
            row["quote"] = P.market.get_quote(entry.ticker)
        except P.ProviderError as exc:
            row["quote_error"] = str(exc)
        stored = session.get(SecurityMetrics, entry.ticker)
        if stored is not None:
            row.update(name=stored.name, sector=stored.sector, metrics=json.loads(stored.metrics_json), metrics_as_of=stored.fetched_at.isoformat() + "Z")
        try:
            history = P.market.get_earnings(entry.ticker)
            if history:
                last = history[0]
                row["last_earnings"] = {"period": last.get("period"), "actual": last.get("actual"), "estimate": last.get("estimate"),
                                        "surprise_pct": last.get("surprisePercent")}
        except P.ProviderError:
            pass
        rows.append(row)
    return {"id": wl.id, "name": wl.name, "rows": rows}


# ------------------------------------------------------------------ earnings history & comparison

def earnings_history(ticker: str) -> dict:
    from .news import price_reaction
    quarters = P.market.get_earnings(ticker)
    today = date.today()
    try:
        calendar = P.market.get_earnings_calendar(today - timedelta(days=420), today, ticker)
    except P.ProviderError:
        calendar = []
    try:
        bars = P.market.get_historical_prices(ticker, "2y")
        closes = [(date.fromisoformat(b["date"]), b["adj_close"]) for b in bars]
        spy = [(date.fromisoformat(b["date"]), b["adj_close"]) for b in P.market.get_historical_prices("SPY", "2y")]
    except P.ProviderError:
        closes, spy = [], []
    rows = []
    ordered = sorted(quarters, key=lambda q: q.get("period") or "")
    for i, q in enumerate(ordered):
        report = next((c for c in calendar if c.get("year") == q.get("year") and c.get("quarter") == q.get("quarter")), None)
        prev = ordered[i - 1] if i else None
        reaction = None
        if report and closes:
            reaction = price_reaction(closes, date.fromisoformat(report["date"]), str(report.get("hour") or "").lower(), spy)
        rows.append({
            "period": q.get("period"), "fiscal_year": q.get("year"), "fiscal_quarter": q.get("quarter"),
            "eps_actual": q.get("actual"), "eps_estimate": q.get("estimate"), "eps_surprise_pct": q.get("surprisePercent"),
            "eps_qoq_change_pct": ((q["actual"] - prev["actual"]) / abs(prev["actual"]) * 100) if prev and prev.get("actual") and q.get("actual") is not None else None,
            "report_date": report.get("date") if report else None, "hour": report.get("hour") if report else None,
            "revenue_actual": report.get("revenueActual") if report else None, "revenue_estimate": report.get("revenueEstimate") if report else None,
            "revenue_surprise_pct": ((report["revenueActual"] - report["revenueEstimate"]) / report["revenueEstimate"] * 100)
            if report and report.get("revenueActual") and report.get("revenueEstimate") else None,
            "price_reaction": reaction,
        })
    yoy = {(r["fiscal_year"], r["fiscal_quarter"]): r for r in rows}
    for r in rows:
        prior = yoy.get(((r["fiscal_year"] or 0) - 1, r["fiscal_quarter"]))
        r["eps_yoy_change_pct"] = ((r["eps_actual"] - prior["eps_actual"]) / abs(prior["eps_actual"]) * 100) if prior and prior.get("eps_actual") and r.get("eps_actual") is not None else None
    return {"ticker": ticker, "quarters": list(reversed(rows)),
            "note": "Finnhub's free tier returns the last 4 quarters, so year-over-year comparisons appear only when the same quarter a year earlier is included.",
            "sources": "EPS: Finnhub. Report dates and revenue: Finnhub earnings calendar. Price reaction: Yahoo adjusted closes vs SPY."}


@router.get("/earnings/history/{ticker}")
def earnings_history_endpoint(ticker: str):
    try:
        return earnings_history(_ticker(ticker))
    except P.ProviderError as exc:
        raise _provider_error(exc)


@router.get("/earnings/compare")
def earnings_compare(tickers: str):
    names = [_ticker(t) for t in tickers.split(",") if t.strip()][:5]
    if not names:
        raise HTTPException(400, "Give at least one ticker")
    out = []
    for name in names:
        try:
            out.append(earnings_history(name))
        except P.ProviderError as exc:
            out.append({"ticker": name, "error": str(exc), "quarters": []})
    return {"companies": out}
