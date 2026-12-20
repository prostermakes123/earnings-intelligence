"""Portfolios: transaction ledger, holdings, analytics, benchmarks. Accounting rules: app/finance/portfolio.py."""
from __future__ import annotations

import csv
import io
import math
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

import numpy as np
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import providers as P
from ..db import get_db
from ..finance import portfolio as pf
from ..fin_models import Portfolio, PortfolioTransaction

router = APIRouter(prefix="/api/portfolios", tags=["portfolio"])


def tx_dict(t: PortfolioTransaction) -> dict:
    return {"id": t.id, "trade_date": t.trade_date, "kind": t.kind, "ticker": t.ticker, "quantity": t.quantity,
            "price": t.price, "amount": t.amount, "fees": t.fees or Decimal(0), "note": t.note}


def tx_public(t: PortfolioTransaction) -> dict:
    d = tx_dict(t)
    return {**d, "trade_date": t.trade_date.isoformat(), **{k: float(d[k]) if d[k] is not None else None for k in ("quantity", "price", "amount", "fees")}}


def _portfolio(session: Session, pid: int) -> Portfolio:
    p = session.get(Portfolio, pid)
    if p is None:
        raise HTTPException(404, "Portfolio not found")
    return p


def _txs(session: Session, pid: int) -> list[PortfolioTransaction]:
    return session.scalars(select(PortfolioTransaction).where(PortfolioTransaction.portfolio_id == pid)
                           .order_by(PortfolioTransaction.trade_date, PortfolioTransaction.id)).all()


class PortfolioBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class TxBody(BaseModel):
    trade_date: date
    kind: str
    ticker: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    amount: Decimal | None = None
    fees: Decimal = Decimal(0)
    note: str = Field(default="", max_length=300)


def check_tx(body: TxBody) -> dict:
    """Validate one transaction's shape. Ledger-level checks (e.g. overselling) happen in validate_ledger."""
    kind = body.kind.lower().strip()
    if kind not in pf.KINDS:
        raise HTTPException(422, f"kind must be one of {sorted(pf.KINDS)}")
    if body.trade_date > date.today():
        raise HTTPException(422, "Trade date cannot be in the future")
    if body.fees < 0:
        raise HTTPException(422, "Fees cannot be negative")
    ticker = None
    if kind in ("buy", "sell", "split") or (kind == "dividend" and body.ticker):
        try:
            ticker = P.clean_ticker(body.ticker or "")
        except ValueError as exc:
            raise HTTPException(422, str(exc))
    if kind in ("buy", "sell") and (not body.quantity or body.quantity <= 0 or body.price is None or body.price < 0):
        raise HTTPException(422, "Buy and sell need a positive quantity and a non-negative price")
    if kind == "split" and (not body.quantity or body.quantity <= 0):
        raise HTTPException(422, "Split needs a positive ratio in quantity (2 for a 2-for-1 split)")
    if kind in ("dividend", "deposit", "withdrawal") and (body.amount is None or body.amount <= 0):
        raise HTTPException(422, f"{kind.capitalize()} needs a positive amount")
    return {"trade_date": body.trade_date, "kind": kind, "ticker": ticker,
            "quantity": body.quantity if kind in ("buy", "sell", "split") else None,
            "price": body.price if kind in ("buy", "sell") else None,
            "amount": body.amount if kind in ("dividend", "deposit", "withdrawal") else None,
            "fees": body.fees, "note": body.note}


def validate_ledger(existing: list[dict], new: list[dict]) -> None:
    try:
        pf.build_ledger(existing + new)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get("")
def list_portfolios(session: Session = Depends(get_db)):
    return {"portfolios": [{"id": p.id, "name": p.name, "transactions": len(_txs(session, p.id))}
                           for p in session.scalars(select(Portfolio).order_by(Portfolio.created_at)).all()]}


@router.post("")
def create_portfolio(body: PortfolioBody, session: Session = Depends(get_db)):
    if session.scalar(select(Portfolio).where(Portfolio.name == body.name.strip())):
        raise HTTPException(409, "A portfolio with that name exists")
    p = Portfolio(name=body.name.strip())
    session.add(p)
    session.commit()
    return {"id": p.id, "name": p.name}


@router.patch("/{pid}")
def rename_portfolio(pid: int, body: PortfolioBody, session: Session = Depends(get_db)):
    p = _portfolio(session, pid)
    p.name = body.name.strip()
    session.commit()
    return {"id": p.id, "name": p.name}


@router.delete("/{pid}")
def delete_portfolio(pid: int, session: Session = Depends(get_db)):
    p = _portfolio(session, pid)
    for t in _txs(session, pid):
        session.delete(t)
    session.delete(p)
    session.commit()
    return {"deleted": pid}


@router.get("/{pid}/transactions")
def list_transactions(pid: int, session: Session = Depends(get_db)):
    _portfolio(session, pid)
    return {"transactions": [tx_public(t) for t in reversed(_txs(session, pid))]}


@router.post("/{pid}/transactions")
def add_transaction(pid: int, body: TxBody, session: Session = Depends(get_db)):
    _portfolio(session, pid)
    data = check_tx(body)
    validate_ledger([tx_dict(t) for t in _txs(session, pid)], [{**data, "id": 10**12}])
    t = PortfolioTransaction(portfolio_id=pid, **data)
    session.add(t)
    session.commit()
    return tx_public(t)


@router.delete("/{pid}/transactions/{tid}")
def delete_transaction(pid: int, tid: int, session: Session = Depends(get_db)):
    txs = _txs(session, pid)
    target = next((t for t in txs if t.id == tid), None)
    if target is None:
        raise HTTPException(404, "Transaction not found")
    validate_ledger([tx_dict(t) for t in txs if t.id != tid], [])  # e.g. removing a buy that a later sell depends on
    session.delete(target)
    session.commit()
    return {"deleted": tid}


CSV_COLUMNS = ["date", "type", "ticker", "quantity", "price", "amount", "fees", "note"]


@router.post("/{pid}/import")
async def import_csv(pid: int, file: UploadFile = File(...), session: Session = Depends(get_db)):
    """CSV columns: date (YYYY-MM-DD), type (buy|sell|dividend|split|deposit|withdrawal), ticker, quantity, price, amount, fees, note.
    All rows are validated together; nothing is saved if any row fails."""
    _portfolio(session, pid)
    raw = await file.read()
    if len(raw) > 2_000_000:
        raise HTTPException(413, "CSV is larger than 2 MB")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not reader.fieldnames or not {"date", "type"} <= {f.strip().lower() for f in reader.fieldnames}:
        raise HTTPException(422, f"CSV needs a header row with columns: {', '.join(CSV_COLUMNS)}")
    new = []
    for n, row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        try:
            dec = lambda key: Decimal(row[key].replace(",", "")) if row.get(key) else None
            body = TxBody(trade_date=date.fromisoformat(row["date"]), kind=row["type"], ticker=row.get("ticker") or None,
                          quantity=dec("quantity"), price=dec("price"), amount=dec("amount"), fees=dec("fees") or Decimal(0), note=row.get("note", "")[:300])
            new.append(check_tx(body))
        except HTTPException as exc:
            raise HTTPException(422, f"Row {n}: {exc.detail}")
        except (ValueError, InvalidOperation) as exc:
            raise HTTPException(422, f"Row {n}: {exc}")
    if not new:
        raise HTTPException(422, "No rows found")
    validate_ledger([tx_dict(t) for t in _txs(session, pid)], [{**d, "id": 10**12 + i} for i, d in enumerate(new)])
    for d in new:
        session.add(PortfolioTransaction(portfolio_id=pid, **d))
    session.commit()
    return {"imported": len(new)}


# ------------------------------------------------------------------ analytics

def _sector(ticker: str) -> str:
    try:
        profile = P.market.get_company_profile(ticker)
    except P.ProviderError:
        return "Unknown"
    return profile.get("finnhubIndustry") or "ETF / fund / other"


def snapshot(session: Session, p: Portfolio) -> dict:
    txs = [tx_dict(t) for t in _txs(session, p.id)]
    ledger = pf.build_ledger(txs)
    tickers = [t for t, pos in ledger.positions.items() if pos.quantity]
    quotes = P.market.get_quotes(tickers)
    prices = {t: {"price": q.get("price"), "previous_close": q.get("previous_close")} for t, q in quotes.items()}
    out = pf.holdings(ledger, prices)
    sectors: dict[str, float] = {}
    for h in out["holdings"]:
        h["name"] = (quotes.get(h["ticker"]) or {}).get("name")
        if h["open"]:
            h["sector"] = _sector(h["ticker"])
            if h["market_value"] is not None:
                sectors[h["sector"]] = sectors.get(h["sector"], 0.0) + h["market_value"]
    total = out["summary"]["total_value"]
    weights = sorted((h["weight"] for h in out["holdings"] if h["weight"]), reverse=True)
    cash = out["summary"]["cash"] or 0.0
    return {
        "id": p.id, "name": p.name, **out,
        "sector_allocation": [{"sector": k, "value": v, "weight": v / total if total else None} for k, v in sorted(sectors.items(), key=lambda kv: -kv[1])],
        "asset_allocation": [{"asset": "Equities & funds", "value": out["summary"]["holdings_value"]}, {"asset": "Cash", "value": cash}] if out["summary"]["tracks_cash"] else [{"asset": "Equities & funds", "value": out["summary"]["holdings_value"]}],
        "concentration": {"top_holding_weight": weights[0] if weights else None, "top5_weight": sum(weights[:5]) if weights else None,
                          "hhi": sum(w * w for w in weights) if weights else None,
                          "effective_positions": 1 / sum(w * w for w in weights) if weights else None},
        "transactions": len(txs),
        "methodology": "Average-cost basis. " + ("Returns measured against net deposits." if out["summary"]["tracks_cash"] else
                                                  "No deposits recorded, so total return = (unrealized + realized + dividends) / total amount bought."),
    }


@router.get("/summary")
def portfolios_summary(session: Session = Depends(get_db)):
    snaps = [snapshot(session, p) for p in session.scalars(select(Portfolio)).all()]
    holdings = [dict(h, portfolio=s["name"]) for s in snaps for h in s["holdings"] if h["open"]]
    total = sum(s["summary"]["total_value"] for s in snaps)
    day = [s["summary"]["day_change"] for s in snaps]
    gain = sum(s["summary"]["total_gain"] for s in snaps)
    invested = sum(s["summary"]["invested"] for s in snaps)
    sectors: dict[str, float] = {}
    for s in snaps:
        for row in s["sector_allocation"]:
            sectors[row["sector"]] = sectors.get(row["sector"], 0.0) + row["value"]
    ranked = sorted((h for h in holdings if h["unrealized_pct"] is not None), key=lambda h: h["unrealized_pct"])
    return {
        "portfolios": len(snaps), "total_value": total,
        "day_change": sum(day) if day and all(d is not None for d in day) else None,
        "total_gain": gain, "total_return_pct": gain / invested if invested > 0 else None,
        "priced": all(s["summary"]["priced"] for s in snaps),
        "best": list(reversed(ranked[-3:])), "worst": ranked[:3],
        "sector_allocation": [{"sector": k, "value": v, "weight": v / total if total else None} for k, v in sorted(sectors.items(), key=lambda kv: -kv[1])],
    }


def all_portfolio_snapshots(session: Session) -> list[dict]:
    out = []
    for p in session.scalars(select(Portfolio)).all():
        s = snapshot(session, p)
        out.append({"name": s["name"], "summary": s["summary"], "sector_allocation": s["sector_allocation"], "concentration": s["concentration"],
                    "holdings": [{k: h.get(k) for k in ("ticker", "name", "sector", "quantity", "market_value", "weight", "unrealized_pct")} for h in s["holdings"] if h["open"]]})
    return out


@router.get("/{pid}")
def portfolio_detail(pid: int, session: Session = Depends(get_db)):
    try:
        return snapshot(session, _portfolio(session, pid))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


def _period_for(start: date) -> str:
    days = (date.today() - start).days
    return "1y" if days < 330 else "2y" if days < 700 else "5y" if days < 1800 else "10y" if days < 3600 else "max"


@router.get("/{pid}/performance")
def performance(pid: int, benchmarks: str = "^GSPC,^IXIC", session: Session = Depends(get_db)):
    _portfolio(session, pid)
    txs = [tx_dict(t) for t in _txs(session, pid)]
    if not txs:
        return {"available": False, "reason": "No transactions yet."}
    start = min(t["trade_date"] for t in txs)
    period = _period_for(start)
    tickers = sorted({t["ticker"] for t in txs if t["ticker"] and t["kind"] in ("buy", "sell", "split")})
    warnings, closes, adj = [], {}, {}
    for ticker in tickers:
        try:
            bars = P.market.get_historical_prices(ticker, period)
        except P.ProviderError as exc:
            warnings.append(f"No price history for {ticker} ({exc}); returns cannot be computed accurately.")
            continue
        closes[ticker] = {b["date"]: b["close"] for b in bars}
        adj[ticker] = {b["date"]: b["adj_close"] for b in bars}
        recorded = {t["trade_date"].isoformat() for t in txs if t["kind"] == "split" and t["ticker"] == ticker}
        first = min(t["trade_date"] for t in txs if t["ticker"] == ticker).isoformat()
        for b in bars:
            if b.get("split_ratio") and b["date"] > first and not any(abs((date.fromisoformat(b["date"]) - date.fromisoformat(r)).days) <= 5 for r in recorded):
                warnings.append(f"{ticker} split {b['split_ratio']:g}-for-1 on {b['date']} but no split transaction is recorded; add it or returns are misstated.")
        if bars and bars[0]["date"] > start.isoformat():
            warnings.append(f"{ticker} price history starts {bars[0]['date']}, after the first transaction.")
    try:
        calendar = [b["date"] for b in P.market.get_historical_prices("SPY", period)]
    except P.ProviderError as exc:
        return {"available": False, "reason": f"Benchmark calendar unavailable: {exc}"}
    days = [d for d in calendar if d >= start.isoformat()]
    series = pf.valuation_series(txs, closes, days)
    if any(p["missing"] for p in series[-1:]) or len(closes) < len(tickers):
        warnings.append("Some holdings could not be valued on every day; time-weighted return is not shown.")
        twr, curve = None, []
    else:
        twr, curve = pf.time_weighted_return(series)
    end_value = series[-1]["value"] if series else 0.0
    mwr = pf.money_weighted_return(txs, end_value, date.fromisoformat(days[-1])) if days else None
    bench_out = []
    first_day = curve[0]["date"] if curve else (days[0] if days else None)
    for symbol in [b.strip() for b in benchmarks.split(",") if b.strip()][:4]:
        try:
            symbol = P.clean_ticker(symbol)
            bars = {b["date"]: b["adj_close"] for b in P.market.get_historical_prices(symbol, period)}
        except (ValueError, P.ProviderError) as exc:
            bench_out.append({"symbol": symbol, "error": str(exc)})
            continue
        base = next((bars[d] for d in days if d >= (first_day or "") and d in bars), None)
        pts, last = [], None
        for point in curve:
            last = bars.get(point["date"], last)
            if base and last:
                pts.append({"date": point["date"], "cumulative": last / base - 1})
        bench_out.append({"symbol": symbol, "total_return": pts[-1]["cumulative"] if pts else None, "curve": pts})
    years = len(curve) / 252 if curve else 0
    # Correlation of holdings over the last year of adjusted daily returns.
    held = [t for t in tickers if t in adj and pf.build_ledger(txs).positions[t].quantity]
    corr = None
    if len(held) >= 2:
        common = sorted(set.intersection(*(set(adj[t]) for t in held)))[-253:]
        if len(common) > 30:
            m = np.array([[adj[t][d] for d in common] for t in held])
            r = m[:, 1:] / m[:, :-1] - 1
            corr = {"tickers": held, "matrix": np.corrcoef(r).round(4).tolist(), "days": len(common) - 1}
    step = max(1, len(curve) // 500)
    return {
        "available": True, "start": start.isoformat(), "period_used": period,
        "time_weighted_return": twr, "time_weighted_annualized": (1 + twr) ** (1 / years) - 1 if twr is not None and years >= 1 else None,
        "money_weighted_return_annualized": mwr,
        "curve": curve[::step] + ([curve[-1]] if curve and (len(curve) - 1) % step else []),
        "value_series": [{"date": p["date"], "value": p["value"]} for p in series][::step],
        "benchmarks": [{**b, "curve": b.get("curve", [])[::step]} for b in bench_out],
        "correlation": corr, "warnings": warnings,
        "methodology": "TWR chains daily returns with flows at the start of the day; values use raw closes plus recorded splits and dividends. "
                       "MWR is the annualized IRR of external flows and the ending value. Benchmarks use adjusted closes (dividends reinvested).",
    }
