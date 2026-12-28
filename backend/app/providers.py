"""Shared financial data layer used by every module.

Each provider class wraps one external source behind a small interface, so a source can be swapped
by replacing the module-level instance (`market`, `news_source`, `economy`, `sec`) without touching
the routers. Every response is cached in the `data_cache` table with its source and retrieval time;
when a live call fails, the last cached copy is served and marked stale instead of failing outright.
"""
from __future__ import annotations

import csv
import html
import io
import json
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from html.parser import HTMLParser

import httpx
from sqlalchemy import Column, DateTime, String, Text

from .config import FINNHUB_API_KEY
from .db import Base, SessionLocal

log = logging.getLogger(__name__)

FRED_API_KEY = os.getenv("FRED_API_KEY", "")
# SEC fair-access policy asks automated clients to identify themselves; set a contact in .env.
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "FinanceIntelligence/1.0 (personal research tool)")
USER_AGENT = "FinanceIntelligence/1.0 (+personal research)"


TICKER_RE = re.compile(r"^[A-Za-z0-9^][A-Za-z0-9.\-=]{0,11}$")  # symbols go into provider URL paths


def clean_ticker(value: str) -> str:
    value = (value or "").strip().upper()
    if not TICKER_RE.match(value):
        raise ValueError(f"Invalid ticker {value!r}")
    return value


class ProviderError(RuntimeError):
    pass


class NotConfigured(ProviderError):
    pass


class DataCache(Base):
    __tablename__ = "data_cache"
    key = Column(String(255), primary_key=True)
    source = Column(String(40), nullable=False)
    payload_json = Column(Text, nullable=False)
    fetched_at = Column(DateTime, nullable=False)  # naive UTC


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def cached(key: str, ttl: timedelta, source: str, fetch, meta: bool = False):
    """Return fetch() through the cache. With meta=True returns (payload, {source, fetched_at, stale})."""
    with SessionLocal() as session:
        row = session.get(DataCache, key)
        if row is not None and utcnow() - row.fetched_at < ttl:
            payload = json.loads(row.payload_json)
            info = {"source": row.source, "fetched_at": row.fetched_at.isoformat() + "Z", "stale": False}
            return (payload, info) if meta else payload
        try:
            payload = fetch()
        except NotConfigured:
            raise
        except Exception as exc:
            if row is None:
                raise ProviderError(f"{source}: {exc}") from exc
            log.warning("%s failed (%s); serving cached copy from %s", key, exc, row.fetched_at)
            payload = json.loads(row.payload_json)
            info = {"source": row.source, "fetched_at": row.fetched_at.isoformat() + "Z", "stale": True}
            return (payload, info) if meta else payload
        now = utcnow()
        if row is None:
            session.add(DataCache(key=key, source=source, payload_json=json.dumps(payload), fetched_at=now))
        else:
            row.payload_json, row.source, row.fetched_at = json.dumps(payload), source, now
        session.commit()
        info = {"source": source, "fetched_at": now.isoformat() + "Z", "stale": False}
        return (payload, info) if meta else payload


class _Throttle:
    def __init__(self, min_interval: float):
        self.min_interval, self.lock, self.last = min_interval, threading.Lock(), 0.0

    def wait(self) -> None:
        with self.lock:
            delay = self.last + self.min_interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.last = time.monotonic()


_client = httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT})
# FRED's public CSV endpoint answers 403 to bursts, so it gets the slowest pace.
_throttles = {"finnhub": _Throttle(1.05), "yahoo": _Throttle(0.2), "sec": _Throttle(0.15), "fred": _Throttle(0.6)}


def _get(host: str, url: str, params=None, headers=None) -> httpx.Response:
    for attempt in range(2):
        _throttles[host].wait()
        response = _client.get(url, params=params, headers=headers)
        if response.status_code not in (429, 403 if host == "fred" else 429) or attempt:
            break
        time.sleep(5)  # rate limited: one polite retry
    if response.status_code >= 400:
        raise ProviderError(f"{host} returned HTTP {response.status_code}")
    return response


def _num(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # drop NaN


# --------------------------------------------------------------------------- market data

class YahooFinnhubMarketData:
    """MarketDataProvider: prices from Yahoo's public chart API (no key); fundamentals from Finnhub (free key)."""

    name = "yahoo+finnhub"
    CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

    def _finnhub(self, path: str, params: dict):
        if not FINNHUB_API_KEY:
            raise NotConfigured("FINNHUB_API_KEY is not set in backend/.env")
        # Header, not ?token=: request URLs end up in logs.
        return _get("finnhub", f"https://finnhub.io/api/v1{path}", params=params, headers={"X-Finnhub-Token": FINNHUB_API_KEY}).json()

    def _chart(self, symbol: str, range_: str, interval: str = "1d", prepost: bool = False) -> dict:
        params = {"range": range_, "interval": interval, "events": "div,splits", **({"includePrePost": "true"} if prepost else {})}
        response = _get("yahoo", self.CHART.format(symbol=symbol), params=params)
        result = (response.json().get("chart") or {}).get("result")
        if not result:
            raise ProviderError(f"No Yahoo data for {symbol}")
        return result[0]

    def get_quote(self, symbol: str) -> dict:
        def fetch():
            node = self._chart(symbol, "5d")
            meta = node["meta"]
            stamps = node.get("timestamp") or []
            closes = (node.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
            bars = [(datetime.fromtimestamp(t, tz=timezone.utc).date(), c) for t, c in zip(stamps, closes) if c is not None]
            price = _num(meta.get("regularMarketPrice"))
            as_of = meta.get("regularMarketTime")
            market_day = datetime.fromtimestamp(as_of, tz=timezone.utc).date() if as_of else None
            # Previous close = the last completed session before the session the price belongs to.
            earlier = [c for d, c in bars if market_day is None or d < market_day]
            prev = earlier[-1] if earlier else _num(meta.get("chartPreviousClose"))
            change = price - prev if price is not None and prev else None
            return {
                "symbol": symbol, "name": meta.get("shortName") or meta.get("longName") or symbol,
                "price": price, "previous_close": prev, "change": change,
                "change_pct": change / prev if change is not None else None,
                "currency": meta.get("currency"), "day_high": _num(meta.get("regularMarketDayHigh")),
                "day_low": _num(meta.get("regularMarketDayLow")), "volume": _num(meta.get("regularMarketVolume")),
                "fifty_two_week_high": _num(meta.get("fiftyTwoWeekHigh")), "fifty_two_week_low": _num(meta.get("fiftyTwoWeekLow")),
                "as_of": datetime.fromtimestamp(as_of, tz=timezone.utc).isoformat() if as_of else None,
                "source": "Yahoo Finance chart API (may be delayed)",
            }
        return cached(f"quote:{symbol}", timedelta(minutes=2), "yahoo", fetch)

    def get_quotes(self, symbols) -> dict:
        out = {}
        for symbol in symbols:
            try:
                out[symbol] = self.get_quote(symbol)
            except ProviderError as exc:
                out[symbol] = {"symbol": symbol, "error": str(exc)}
        return out

    def get_historical_prices(self, symbol: str, period: str = "5y") -> list[dict]:
        """Daily bars oldest-first. `close` is the raw close; `adj_close` is split- and dividend-adjusted."""
        def fetch():
            node = self._chart(symbol, period)
            quote = (node.get("indicators", {}).get("quote") or [{}])[0]
            adj = (node.get("indicators", {}).get("adjclose") or [{}])[0].get("adjclose") or []
            rows = []
            for i, ts in enumerate(node.get("timestamp") or []):
                close = (quote.get("close") or [None])[i]
                if close is None:
                    continue
                rows.append({
                    "date": datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat(),
                    "open": _num((quote.get("open") or [None])[i]), "high": _num((quote.get("high") or [None])[i]),
                    "low": _num((quote.get("low") or [None])[i]), "close": float(close),
                    "adj_close": float(adj[i]) if i < len(adj) and adj[i] is not None else float(close),
                    "volume": _num((quote.get("volume") or [None])[i]) or 0.0,
                })
            # Yahoo can emit a duplicate bar for the live session; keep the last per date.
            by_date = {row["date"]: row for row in rows}
            for split in ((node.get("events") or {}).get("splits") or {}).values():
                day = datetime.fromtimestamp(split["date"], tz=timezone.utc).date().isoformat()
                if day in by_date and split.get("denominator"):
                    by_date[day]["split_ratio"] = split["numerator"] / split["denominator"]
            return list(by_date.values())
        return cached(f"history:{symbol}:{period}", timedelta(hours=6), "yahoo", fetch)

    # view -> (Yahoo range, bar interval). "1d" includes pre-market and after-hours bars (each row has a `session`);
    # the others are regular session only; "1h" is the last 60 minutes of the latest regular session.
    INTRADAY = {"1h": ("1d", "1m"), "1d": ("1d", "2m"), "1w": ("5d", "15m")}

    def get_intraday(self, symbol: str, view: str) -> dict:
        """Intraday bars oldest-first (`date` is an ISO timestamp) plus the close before the window, for the 1H/1D/1W charts."""
        range_, interval = self.INTRADAY[view]
        def fetch():
            node = self._chart(symbol, range_, interval, prepost=view == "1d")
            quote = (node.get("indicators", {}).get("quote") or [{}])[0]
            closes, volumes = quote.get("close") or [], quote.get("volume") or []
            rows = [{"ts": ts, "close": float(closes[i]), "volume": _num(volumes[i] if i < len(volumes) else None) or 0.0}
                    for i, ts in enumerate(node.get("timestamp") or []) if i < len(closes) and closes[i] is not None]
            # Yahoo's final bar disagrees across intervals (e.g. 15m showed 56.40 with 0 volume vs a 57.05 close),
            # so the last point is pinned to the quote's official latest price; every range then ends at the same price.
            meta, step = node["meta"], {"1m": 60, "2m": 120, "15m": 900}[interval]
            price, at = _num(meta.get("regularMarketPrice")), meta.get("regularMarketTime")
            # Sessions: before 9:30 ET is pre-market; at/after the last regular trade time (1:00 PM on half days) is after hours.
            et = ZoneInfo("America/New_York")
            for row in rows:
                local = datetime.fromtimestamp(row["ts"], tz=et)
                row["session"] = "pre" if (local.hour, local.minute) < (9, 30) else "post" if at and row["ts"] >= at else "regular"
            regular = [row for row in rows if row["session"] == "regular"]
            if price is not None and at and regular:
                if at - regular[-1]["ts"] < step: regular[-1]["close"] = price
                elif not any(row["session"] == "post" for row in rows):
                    rows.append({"ts": at, "close": price, "volume": 0.0, "session": "regular"})
            if view == "1h" and rows:
                rows = [r for r in rows if r["ts"] >= rows[-1]["ts"] - 3600]
            for r in rows:
                r["date"] = datetime.fromtimestamp(r.pop("ts"), tz=timezone.utc).isoformat()
                r["adj_close"] = r["close"]
            return {"prices": rows, "previous_close": _num(node["meta"].get("chartPreviousClose"))}
        return cached(f"intraday:{symbol}:{view}", timedelta(minutes=1), "yahoo", fetch)

    def get_company_profile(self, symbol: str) -> dict:
        return cached(f"profile:{symbol}", timedelta(days=7), "finnhub", lambda: self._finnhub("/stock/profile2", {"symbol": symbol}))

    def get_peers(self, symbol: str) -> list[str]:
        return cached(f"peers:{symbol}", timedelta(days=7), "finnhub", lambda: self._finnhub("/stock/peers", {"symbol": symbol}) or [])

    def get_metrics(self, symbol: str) -> dict:
        return cached(f"metrics:{symbol}", timedelta(hours=24), "finnhub",
                      lambda: self._finnhub("/stock/metric", {"symbol": symbol, "metric": "all"}).get("metric") or {})

    def get_earnings(self, symbol: str) -> list[dict]:
        """Reported EPS vs estimate for recent quarters (Finnhub free tier: last 4)."""
        return cached(f"earnings:{symbol}", timedelta(hours=12), "finnhub", lambda: self._finnhub("/stock/earnings", {"symbol": symbol}) or [])

    def get_earnings_calendar(self, start: date, end: date, symbol: str | None = None) -> list[dict]:
        params = {"from": start.isoformat(), "to": end.isoformat(), **({"symbol": symbol} if symbol else {})}
        return cached(f"calendar:{symbol or '*'}:{start}:{end}", timedelta(hours=6), "finnhub",
                      lambda: self._finnhub("/calendar/earnings", params).get("earningsCalendar") or [])

    def get_analyst_estimates(self, symbol: str) -> list[dict]:
        """Consensus EPS/revenue estimates for scheduled reports (from the earnings calendar; the dedicated
        estimates endpoint is a paid Finnhub feature)."""
        today = date.today()
        rows = self.get_earnings_calendar(today, today + timedelta(days=120), symbol)
        return [{k: r.get(k) for k in ("date", "quarter", "year", "epsEstimate", "revenueEstimate", "hour")} for r in rows]

    def get_financial_statements(self, symbol: str) -> dict:
        return sec.get_financial_facts(symbol)


# --------------------------------------------------------------------------- news

class FinnhubNews:
    """NewsProvider. Only headline, provider summary, source and link are stored (no full article text)."""

    name = "finnhub"

    def get_market_news(self, category: str = "general") -> list[dict]:
        return unescape_news(cached(f"news:{category}", timedelta(minutes=15), "finnhub",
                                    lambda: market._finnhub("/news", {"category": category}) or []))

    def get_company_news(self, symbol: str, days: int = 7) -> list[dict]:
        end = date.today()
        start = end - timedelta(days=days)
        return unescape_news(cached(f"cnews:{symbol}:{start}", timedelta(hours=1), "finnhub",
                                    lambda: market._finnhub("/company-news", {"symbol": symbol, "from": start.isoformat(), "to": end.isoformat()}) or []))


def unescape_news(items: list[dict]) -> list[dict]:
    """Finnhub passes some publishers' HTML entities through (e.g. "EIG&apos;s"); decode them once, at the source."""
    return [{**a, "headline": html.unescape(a.get("headline") or ""), "summary": html.unescape(a.get("summary") or "")} for a in items]


# --------------------------------------------------------------------------- economy

class FredData:
    """EconomicDataProvider. Series values come from FRED's public CSV download (no key). Release dates and
    series update times need a free FRED_API_KEY."""

    name = "fred"
    CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
    API = "https://api.stlouisfed.org/fred"

    def get_historical_observations(self, series_id: str) -> list[tuple[str, float]]:
        def fetch():
            text = _get("fred", self.CSV, params={"id": series_id}).text
            rows = list(csv.reader(io.StringIO(text)))
            if not rows or len(rows[0]) < 2:
                raise ProviderError(f"Unexpected FRED response for {series_id}")
            return [(r[0], float(r[1])) for r in rows[1:] if len(r) > 1 and r[1] not in ("", ".")]
        return cached(f"fred:{series_id}", timedelta(hours=6), "fred", fetch)

    def get_indicator(self, series_id: str) -> dict:
        obs = self.get_historical_observations(series_id)
        if not obs:
            raise ProviderError(f"No observations for {series_id}")
        return {"series_id": series_id, "date": obs[-1][0], "value": obs[-1][1],
                "previous_date": obs[-2][0] if len(obs) > 1 else None, "previous_value": obs[-2][1] if len(obs) > 1 else None}

    def _api(self, path: str, params: dict) -> dict:
        if not FRED_API_KEY:
            raise NotConfigured("FRED_API_KEY is not set in backend/.env (free at fred.stlouisfed.org)")
        return _get("fred", f"{self.API}/{path}", params={**params, "api_key": FRED_API_KEY, "file_type": "json"}).json()  # FRED accepts the key only as a parameter; httpx URL logging is silenced in main.py

    def get_series_info(self, series_id: str) -> dict:
        return cached(f"fredinfo:{series_id}", timedelta(hours=12), "fred",
                      lambda: (self._api("series", {"series_id": series_id}).get("seriess") or [{}])[0])

    def get_release_calendar(self, start: date, end: date) -> list[dict]:
        return cached(f"fredcal:{start}:{end}", timedelta(hours=12), "fred", lambda: self._api(
            "releases/dates", {"realtime_start": start.isoformat(), "realtime_end": end.isoformat(),
                               "include_release_dates_with_no_data": "true", "sort_order": "asc", "limit": 1000}
        ).get("release_dates") or [])


# --------------------------------------------------------------------------- SEC EDGAR

class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table"}

    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style") or (tag.startswith("ix:header")):
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") or tag.startswith("ix:header"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(raw: str) -> str:
    parser = _Text()
    parser.feed(raw)
    text = "".join(parser.parts).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


class SecEdgar:
    """SECProvider. Uses EDGAR's public JSON APIs, throttled well under the 10 requests/second limit."""

    name = "sec"
    FORMS = ("10-K", "10-Q", "8-K", "DEF 14A", "4")

    def _get(self, url: str, params=None):
        return _get("sec", url, params=params, headers={"User-Agent": SEC_USER_AGENT})

    def get_cik(self, ticker: str) -> dict | None:
        table = cached("sec:tickers", timedelta(days=7), "sec", lambda: self._get("https://www.sec.gov/files/company_tickers.json").json())
        ticker = ticker.upper().replace(".", "-")
        for row in table.values():
            if row["ticker"].upper() == ticker:
                return {"cik": int(row["cik_str"]), "ticker": row["ticker"], "name": row["title"]}
        return None

    def get_company_filings(self, ticker: str) -> dict:
        company = self.get_cik(ticker)
        if company is None:
            raise ProviderError(f"{ticker} is not in SEC's company ticker list")
        cik = company["cik"]
        data = cached(f"sec:subs:{cik}", timedelta(hours=6), "sec",
                      lambda: self._get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json())
        recent = (data.get("filings") or {}).get("recent") or {}
        filings = []
        for i, form in enumerate(recent.get("form", [])):
            if form not in self.FORMS:
                continue
            accession = recent["accessionNumber"][i]
            doc = recent["primaryDocument"][i]
            folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
            filings.append({
                "accession": accession, "form": form, "filing_date": recent["filingDate"][i],
                "report_date": recent.get("reportDate", [""] * (i + 1))[i] or None,
                "description": recent.get("primaryDocDescription", [""] * (i + 1))[i] or "",
                "items": recent.get("items", [""] * (i + 1))[i] or "",
                "document_url": f"{folder}/{doc}", "index_url": f"{folder}/",
            })
        return {**company, "sic_description": data.get("sicDescription"), "filings": filings}

    def get_filing_content(self, document_url: str) -> str:
        if not document_url.startswith("https://www.sec.gov/Archives/edgar/data/"):
            raise ProviderError("Only EDGAR archive documents can be fetched")
        return cached(f"sec:doc:{document_url}", timedelta(days=30), "sec", lambda: html_to_text(self._get(document_url).text))

    def search(self, query: str, ticker: str | None = None, forms: str | None = None) -> list[dict]:
        params = {"q": query, **({"forms": forms} if forms else {})}
        if ticker:
            company = self.get_cik(ticker)
            if company:
                params["ciks"] = f"{company['cik']:010d}"
        data = cached(f"sec:fts:{json.dumps(params, sort_keys=True)}", timedelta(hours=6), "sec",
                      lambda: self._get("https://efts.sec.gov/LATEST/search-index", params=params).json())
        out = []
        for hit in (data.get("hits") or {}).get("hits", [])[:40]:
            src = hit.get("_source", {})
            accession, _, filename = hit.get("_id", "").partition(":")
            cik = (src.get("ciks") or ["0"])[0].lstrip("0")
            out.append({
                "accession": accession, "form": src.get("form") or src.get("root_form"), "filing_date": src.get("file_date"),
                "company": (src.get("display_names") or [""])[0], "period": src.get("period_ending"),
                "document_url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{filename}",
            })
        return out

    def get_financial_facts(self, ticker: str) -> dict:
        """Annual figures from XBRL company facts (10-K, full fiscal years), newest last."""
        company = self.get_cik(ticker)
        if company is None:
            raise ProviderError(f"{ticker} is not in SEC's company ticker list")
        cik = company["cik"]

        def fetch():
            facts = self._get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json").json().get("facts", {}).get("us-gaap", {})
            wanted = {
                "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"],
                "operating_income": ["OperatingIncomeLoss"],
                "net_income": ["NetIncomeLoss"],
                "depreciation_amortization": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet"],
                "capital_expenditures": ["PaymentsToAcquirePropertyPlantAndEquipment"],
                "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
                "income_tax": ["IncomeTaxExpenseBenefit"],
                "pretax_income": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
                "cash": ["CashAndCashEquivalentsAtCarryingValue"],
                "long_term_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
                "eps_diluted": ["EarningsPerShareDiluted"],
            }
            years: dict[int, dict] = {}
            for field, tags in wanted.items():
                for tag in tags:
                    units = facts.get(tag, {}).get("units", {})
                    series = units.get("USD") or units.get("USD/shares") or []
                    found = False
                    for fact in series:
                        if fact.get("form") != "10-K" or not fact.get("fy"):
                            continue
                        start, end = fact.get("start"), fact.get("end")
                        if start:  # flow items: keep only ~12-month durations
                            days = (date.fromisoformat(end) - date.fromisoformat(start)).days
                            if not 350 <= days <= 380:
                                continue
                        year = int(end[:4])
                        entry = years.setdefault(year, {"fiscal_year_end": end})
                        if end >= entry.get("fiscal_year_end", ""):
                            entry["fiscal_year_end"] = end
                        entry.setdefault(field, fact["val"])  # first (originally reported) value per year
                        found = True
                    if found:
                        break
            return [{"year": y, **v} for y, v in sorted(years.items())][-8:]
        rows = cached(f"sec:facts:{cik}", timedelta(days=1), "sec", fetch)
        return {**company, "annual": rows, "source": "SEC EDGAR XBRL company facts (10-K)"}


market = YahooFinnhubMarketData()
news_source = FinnhubNews()
economy = FredData()
sec = SecEdgar()
