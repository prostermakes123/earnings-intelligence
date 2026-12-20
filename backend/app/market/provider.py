"""Market data providers.

Yahoo Finance's public chart endpoint requires no API key. Finnhub is supported
as an optional provider when FINNHUB_API_KEY is configured.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import BENCHMARK_SYMBOL, FINNHUB_API_KEY, MARKET_PROVIDER
from ..models import Company, StockPrice

log = logging.getLogger(__name__)

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
FINNHUB_CANDLES = "https://finnhub.io/api/v1/stock/candle"
HEADERS = {"User-Agent": "EarningsCallIntelligence/1.0 (+research)"}


class ProviderError(RuntimeError):
    pass


def _yahoo_rows(symbol: str, period: str = "3y") -> list[dict]:
    with httpx.Client(timeout=25, headers=HEADERS, follow_redirects=True) as client:
        response = client.get(
            YAHOO_CHART.format(symbol=symbol),
            params={"range": period, "interval": "1d", "events": "div,splits"},
        )
    if response.status_code != 200:
        raise ProviderError(f"Yahoo returned HTTP {response.status_code} for {symbol}")
    payload = response.json()
    result = (payload.get("chart") or {}).get("result")
    if not result:
        raise ProviderError(f"No Yahoo chart data for {symbol}")
    node = result[0]
    timestamps = node.get("timestamp") or []
    quote = (node.get("indicators", {}).get("quote") or [{}])[0]
    adjclose = (node.get("indicators", {}).get("adjclose") or [{}])[0].get("adjclose") or []
    rows = []
    for i, ts in enumerate(timestamps):
        close = (adjclose[i] if i < len(adjclose) else None) or (quote.get("close") or [None])[i]
        if close is None:
            continue
        rows.append(
            {
                "trading_date": datetime.fromtimestamp(ts, tz=timezone.utc).date(),
                "open": float((quote.get("open") or [close])[i] or close),
                "high": float((quote.get("high") or [close])[i] or close),
                "low": float((quote.get("low") or [close])[i] or close),
                "close": float(close),
                "volume": float((quote.get("volume") or [0])[i] or 0),
            }
        )
    return rows


def _finnhub_rows(symbol: str, period: str = "3y") -> list[dict]:
    if not FINNHUB_API_KEY:
        raise ProviderError("FINNHUB_API_KEY is not configured")
    days = {"1y": 365, "2y": 730, "3y": 1095, "5y": 1825}.get(period, 1095)
    now = int(datetime.now(tz=timezone.utc).timestamp())
    with httpx.Client(timeout=25) as client:
        response = client.get(
            FINNHUB_CANDLES,
            params={"symbol": symbol, "resolution": "D", "from": now - days * 86400, "to": now},
            headers={"X-Finnhub-Token": FINNHUB_API_KEY},
        )
    payload = response.json()
    if payload.get("s") != "ok":
        raise ProviderError(f"Finnhub returned no candles for {symbol}")
    rows = []
    for i, ts in enumerate(payload["t"]):
        rows.append(
            {
                "trading_date": datetime.fromtimestamp(ts, tz=timezone.utc).date(),
                "open": float(payload["o"][i]),
                "high": float(payload["h"][i]),
                "low": float(payload["l"][i]),
                "close": float(payload["c"][i]),
                "volume": float(payload["v"][i]),
            }
        )
    return rows


def fetch_daily(symbol: str, period: str = "3y") -> list[dict]:
    if MARKET_PROVIDER == "none":
        raise ProviderError("Live market data is disabled (MARKET_PROVIDER=none)")
    if MARKET_PROVIDER == "finnhub":
        return _finnhub_rows(symbol, period)
    return _yahoo_rows(symbol, period)


def get_or_create_benchmark(session: Session) -> Company:
    company = session.scalar(select(Company).where(Company.ticker == BENCHMARK_SYMBOL))
    if company is None:
        company = Company(
            ticker=BENCHMARK_SYMBOL,
            company_name=f"{BENCHMARK_SYMBOL} Benchmark ETF",
            industry="Benchmark Index",
            exchange="NYSE",
            is_benchmark=True,
        )
        session.add(company)
        session.commit()
    return company


def upsert_prices(session: Session, company: Company, rows: list[dict]) -> int:
    existing = {
        row[0]
        for row in session.execute(
            select(StockPrice.trading_date).where(StockPrice.company_id == company.id)
        ).all()
    }
    added = 0
    for row in rows:
        if row["trading_date"] in existing:
            continue
        session.add(StockPrice(company_id=company.id, **row))
        added += 1
    session.commit()
    return added


def refresh_company_prices(session: Session, company: Company, period: str = "3y") -> int:
    rows = fetch_daily(company.ticker, period)
    return upsert_prices(session, company, rows)


def refresh_all_prices(session: Session, period: str = "3y") -> dict:
    companies = session.scalars(select(Company).where(Company.is_benchmark.is_(False))).all()
    summary = {"updated": {}, "errors": {}}
    for company in companies:
        try:
            summary["updated"][company.ticker] = refresh_company_prices(session, company, period)
        except Exception as exc:  # network/provider failures must not break the app
            log.warning("Price refresh failed for %s: %s", company.ticker, exc)
            summary["errors"][company.ticker] = str(exc)
    try:
        benchmark = get_or_create_benchmark(session)
        summary["updated"][BENCHMARK_SYMBOL] = refresh_company_prices(session, benchmark, period)
    except Exception as exc:
        log.warning("Benchmark refresh failed: %s", exc)
        summary["errors"][BENCHMARK_SYMBOL] = str(exc)
    return summary


def price_series(session: Session, company_id: int, start: date | None = None) -> list[dict]:
    stmt = select(StockPrice).where(StockPrice.company_id == company_id).order_by(StockPrice.trading_date)
    if start:
        stmt = stmt.where(StockPrice.trading_date >= start)
    rows = session.scalars(stmt).all()
    return [
        {
            "date": row.trading_date.isoformat(),
            "open": row.open,
            "high": row.high,
            "low": row.low,
            "close": row.close,
            "volume": row.volume,
        }
        for row in rows
    ]


def clear_prices(session: Session) -> None:
    session.execute(delete(StockPrice))
    session.commit()
