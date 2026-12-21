"""Market status, data access, trading universe and market regime for the paper-trading agent."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import providers as P
from ..fin_models import NewsArticle, SecurityMetrics, WatchlistEntry

ET = ZoneInfo("America/New_York")
OPEN, CLOSE, EARLY_CLOSE = time(9, 30), time(16, 0), time(13, 0)
MON, THU = 0, 3


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th given weekday of the month; n = -1 for the last one."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous Gregorian algorithm)."""
    a, (b, c) = year % 19, divmod(year, 100)
    d, e = divmod(b, 4)
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _observed(d: date) -> date:
    """A holiday on Saturday is observed on Friday, on Sunday the following Monday."""
    return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d


# shortcut: rules cover the regular NYSE calendar only; unscheduled closures (national days of mourning, storms) are not
# known in advance. On such a day quotes stop updating, so the stale-price check still blocks every fill.
@lru_cache(maxsize=None)
def holidays(year: int) -> frozenset[date]:
    days = {_nth_weekday(year, 1, MON, 3),             # Martin Luther King Jr. Day
            _nth_weekday(year, 2, MON, 3),             # Washington's Birthday
            _easter(year) - timedelta(days=2),         # Good Friday
            _nth_weekday(year, 5, MON, -1),            # Memorial Day
            _observed(date(year, 7, 4)),               # Independence Day
            _nth_weekday(year, 9, MON, 1),             # Labor Day
            _nth_weekday(year, 11, THU, 4),            # Thanksgiving
            _observed(date(year, 12, 25))}             # Christmas
    if year >= 2022:
        days.add(_observed(date(year, 6, 19)))         # Juneteenth
    if date(year, 1, 1).weekday() != 5:                # NYSE rule: New Year's on a Saturday is not observed the Friday before
        days.add(_observed(date(year, 1, 1)))
    return frozenset(days)


@lru_cache(maxsize=None)
def early_closes(year: int) -> frozenset[date]:
    """1 PM closes: the day after Thanksgiving, and July 3 / December 24 when they fall Monday to Thursday."""
    days = {_nth_weekday(year, 11, THU, 4) + timedelta(days=1)}
    days |= {d for d in (date(year, 7, 3), date(year, 12, 24)) if d.weekday() <= THU}
    return frozenset(days)

BROAD_ETFS = {"SPY": "ETF: US large cap", "QQQ": "ETF: Nasdaq-100", "IWM": "ETF: US small cap", "DIA": "ETF: Dow 30"}
SECTOR_ETFS = {"XLK": "Technology", "XLF": "Financials", "XLV": "Health Care", "XLY": "Consumer Discretionary", "XLP": "Consumer Staples",
               "XLE": "Energy", "XLI": "Industrials", "XLC": "Communication Services", "XLU": "Utilities", "XLB": "Materials", "XLRE": "Real Estate"}


def session_date(now: datetime) -> date:
    return now.replace(tzinfo=timezone.utc).astimezone(ET).date()


def market_status(now: datetime, settings: dict | None = None) -> dict:
    """now: naive UTC. Returns whether the regular session is open and whether the agent's trading window is open."""
    local = now.replace(tzinfo=timezone.utc).astimezone(ET)
    day = local.date()
    out = {"session_date": day.isoformat(), "time_et": local.strftime("%Y-%m-%d %H:%M %Z"), "open": False, "trading_window": False}
    if local.weekday() >= 5:
        return {**out, "reason": "Weekend"}
    if day in holidays(day.year):
        return {**out, "reason": "Market holiday"}
    close = EARLY_CLOSE if day in early_closes(day.year) else CLOSE
    open_dt, close_dt = datetime.combine(day, OPEN, ET), datetime.combine(day, close, ET)
    if not open_dt <= local < close_dt:
        return {**out, "reason": "Before the open" if local < open_dt else "After the close", "opens_at": open_dt.isoformat(), "closes_at": close_dt.isoformat()}
    s = settings or {}
    start = open_dt + timedelta(minutes=s.get("trade_start_minutes_after_open", 0))
    stop = close_dt - timedelta(minutes=s.get("trade_stop_minutes_before_close", 0))
    window = start <= local < stop
    return {**out, "open": True, "trading_window": window, "closes_at": close_dt.isoformat(),
            "reason": "Regular session" if window else "Regular session, outside the agent's entry window"}


# ------------------------------------------------------------------ data access

class LiveData:
    """Adapter over the app's providers (cached and rate limited). Tests substitute a fake with the same methods."""
    def get_quote(self, ticker: str) -> dict:
        return P.market.get_quote(ticker)

    def get_bars(self, ticker: str, period: str = "2y") -> list[dict]:
        return P.market.get_historical_prices(ticker, period)

    def get_earnings(self, ticker: str) -> list[dict]:
        return P.market.get_earnings(ticker)

    def get_company_news(self, ticker: str, days: int = 3) -> list[dict]:
        return P.news_source.get_company_news(ticker, days)

    def get_profile(self, ticker: str) -> dict:
        return P.market.get_company_profile(ticker)


def quote_problem(quote: dict | None, now: datetime, stale_minutes: float) -> str | None:
    """Why a quote cannot be traded on, or None."""
    if not quote or quote.get("error"):
        return f"Price unavailable ({(quote or {}).get('error', 'no quote')})"
    price = quote.get("price")
    if price is None or not np.isfinite(price) or price <= 0:
        return "Price missing or invalid"
    if not quote.get("as_of"):
        return "Quote has no timestamp"
    as_of = datetime.fromisoformat(quote["as_of"].replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
    age = (now - as_of).total_seconds() / 60
    if age > stale_minutes:
        return f"Stale price: last update {age:.0f} minutes ago (limit {stale_minutes:.0f})"
    return None


def with_live_price(bars: list[dict], quote: dict | None, today: date) -> list[dict]:
    """Daily bars with today's bar set from the live quote (appended or replacing a partial bar)."""
    if not quote or quote.get("price") is None:
        return bars
    p = float(quote["price"])
    live = {"date": today.isoformat(), "open": p, "close": p, "adj_close": p,
            "high": max(p, quote.get("day_high") or p), "low": min(p, quote.get("day_low") or p), "volume": quote.get("volume") or 0.0}
    if bars and bars[-1]["date"] == today.isoformat():
        return bars[:-1] + [{**bars[-1], **{k: live[k] for k in ("close", "adj_close")},
                             "high": max(bars[-1].get("high") or p, p), "low": min(bars[-1].get("low") or p, p)}]
    if bars and bars[-1]["date"] > today.isoformat():
        return bars
    return bars + [live]


# ------------------------------------------------------------------ universe and context

def universe(session: Session, settings: dict) -> list[str]:
    from ..routers.markets import UNIVERSE
    tickers = list(UNIVERSE)
    if settings.get("include_etfs", True):
        tickers += list(BROAD_ETFS) + list(SECTOR_ETFS)
    if settings.get("include_watchlists", True):
        tickers += sorted(set(session.scalars(select(WatchlistEntry.ticker)).all()))
    for t in (settings.get("extra_tickers") or "").replace(",", " ").split():
        try:
            tickers.append(P.clean_ticker(t))
        except ValueError:
            pass
    return [t for t in dict.fromkeys(t.upper() for t in tickers) if not t.startswith("^")]


def fundamentals(session: Session, ticker: str) -> dict:
    row = session.get(SecurityMetrics, ticker)
    if row is None:
        return {}
    m = json.loads(row.metrics_json or "{}")
    keys = ("market_cap", "pe", "forward_pe", "ps", "revenue_growth", "eps_growth", "gross_margin", "operating_margin", "net_margin",
            "roe", "debt_to_equity", "avg_volume", "beta")
    return {**{k: m.get(k) for k in keys}, "name": row.name, "sector": row.sector, "as_of": row.fetched_at.isoformat() + "Z"}


def sector_of(session: Session, ticker: str, data) -> tuple[str, str]:
    """(sector, company name). ETFs map to their own exposure buckets."""
    if ticker in BROAD_ETFS:
        return BROAD_ETFS[ticker], ticker
    if ticker in SECTOR_ETFS:
        return SECTOR_ETFS[ticker], ticker
    row = session.get(SecurityMetrics, ticker)
    if row is not None and row.sector:
        return row.sector, row.name or ticker
    try:
        profile = data.get_profile(ticker)
        return profile.get("finnhubIndustry") or "Unknown", profile.get("name") or ticker
    except Exception:
        return "Unknown", ticker


def recent_news(session: Session, ticker: str, data, now: datetime, days: int = 3, limit: int = 8) -> list[dict]:
    """Headlines from the News module's store plus company news; provider text only, nothing generated."""
    out, seen = [], set()
    try:
        for a in sorted(data.get_company_news(ticker, days), key=lambda a: -(a.get("datetime") or 0)):
            key = (a.get("headline") or "").strip().lower()
            if key and key not in seen:
                seen.add(key)
                out.append({"headline": a.get("headline"), "source": a.get("source"), "url": a.get("url"), "summary": (a.get("summary") or "")[:400],
                            "published_at": datetime.fromtimestamp(a.get("datetime") or 0, tz=timezone.utc).isoformat()})
    except Exception:
        pass
    rows = session.scalars(select(NewsArticle).where(NewsArticle.tickers.contains(ticker), NewsArticle.published_at >= now - timedelta(days=days))
                           .order_by(NewsArticle.published_at.desc()).limit(limit)).all()
    for a in rows:
        key = a.headline.strip().lower()
        if key not in seen:
            seen.add(key)
            out.append({"headline": a.headline, "source": a.source, "url": a.url, "summary": a.summary[:400], "published_at": a.published_at.isoformat() + "Z"})
    return out[:limit]


def latest_earnings(data, ticker: str, now: datetime) -> dict | None:
    """Most recent reported quarter with its EPS surprise (Finnhub /stock/earnings; period = fiscal quarter end)."""
    try:
        rows = [r for r in data.get_earnings(ticker) if r.get("actual") is not None and r.get("period")]
    except Exception:
        return None
    if not rows:
        return None
    r = max(rows, key=lambda r: r["period"])
    age = (now.date() - date.fromisoformat(r["period"][:10])).days
    surprise = r.get("surprisePercent")
    if surprise is None and r.get("estimate"):
        surprise = (r["actual"] - r["estimate"]) / abs(r["estimate"]) * 100
    return {"period": r["period"], "days_since_period_end": age, "eps_actual": r.get("actual"), "eps_estimate": r.get("estimate"), "surprise_pct": surprise}


def regime(data, now: datetime, settings: dict) -> dict:
    """Market context. risk_off when the S&P 500 is below its 200-day average or the VIX is above the configured level."""
    from .signal_generator import compute
    out, problems = {"as_of": now.isoformat() + "Z"}, []
    today = session_date(now)
    for symbol, key in (("^GSPC", "sp500"), ("^IXIC", "nasdaq")):
        try:
            bars = with_live_price(data.get_bars(symbol, "2y"), data.get_quote(symbol), today)
            ind = compute(bars)
            i = len(bars) - 1
            out[key] = {"price": ind["close"][i], "sma50": ind["sma50"][i], "sma200": ind["sma200"][i], "ret_20d": ind["ret21"][i],
                        "above_sma200": bool(ind["close"][i] > ind["sma200"][i]) if np.isfinite(ind["sma200"][i]) else None}
        except Exception as exc:
            problems.append(f"{symbol}: {exc}")
    for symbol, key in (("^VIX", "vix"), ("^TNX", "us10y_yield_pct")):
        try:
            q = data.get_quote(symbol)
            out[key] = q.get("price")
        except Exception as exc:
            problems.append(f"{symbol}: {exc}")
    sectors = {}
    for etf, label in SECTOR_ETFS.items():
        try:
            bars = data.get_bars(etf, "1y")
            if len(bars) > 21:
                sectors[label] = bars[-1]["adj_close"] / bars[-22]["adj_close"] - 1
        except Exception:
            continue
    out["sector_returns_20d"] = dict(sorted(sectors.items(), key=lambda kv: -kv[1]))
    spx = out.get("sp500") or {}
    reasons = []
    if spx.get("above_sma200") is False:
        reasons.append("S&P 500 below its 200-day average")
    if (out.get("vix") or 0) > settings.get("vix_risk_off", 30):
        reasons.append(f"VIX {out['vix']:.1f} above {settings.get('vix_risk_off', 30)}")
    known = spx.get("above_sma200") is not None and out.get("vix") is not None
    out["state"] = "risk_off" if reasons else ("risk_on" if known else "unknown")
    out["reasons"], out["problems"] = reasons, problems
    return out
