"""DCF and comparable-company valuation. Formulas: app/finance/valuation.py."""
from __future__ import annotations

import json
import statistics

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import providers as P
from ..db import get_db
from ..finance import valuation as V
from ..fin_models import ValuationModel
from .markets import _provider_error, _ticker, normalize_metrics

router = APIRouter(prefix="/api/valuation", tags=["valuation"])
MILLION = 1e6


def _ratio(a, b):
    return a / b if a is not None and b not in (None, 0) else None


@router.get("/defaults/{ticker}")
def defaults(ticker: str):
    """Suggested DCF inputs from SEC 10-K data (USD millions). Every value is editable and labelled with its source."""
    ticker = _ticker(ticker)
    try:
        facts = P.sec.get_financial_facts(ticker)
    except P.ProviderError as exc:
        raise _provider_error(exc)
    annual = [y for y in facts["annual"] if y.get("revenue")]
    if not annual:
        raise HTTPException(404, f"No annual revenue found in SEC filings for {ticker}")
    last = annual[-1]
    recent = annual[-3:]
    growths = [(b["revenue"] / a["revenue"] - 1) for a, b in zip(annual, annual[1:]) if a.get("revenue")][-3:]
    avg = lambda xs: statistics.mean(xs) if xs else None
    op_margin = avg([y["operating_income"] / y["revenue"] for y in recent if y.get("operating_income") is not None])
    tax = avg([y["income_tax"] / y["pretax_income"] for y in recent if y.get("income_tax") is not None and y.get("pretax_income")])
    da = avg([y["depreciation_amortization"] / y["revenue"] for y in recent if y.get("depreciation_amortization")])
    capex = avg([y["capital_expenditures"] / y["revenue"] for y in recent if y.get("capital_expenditures")])
    shares = price = None
    try:
        profile = P.market.get_company_profile(ticker)
        shares = profile.get("shareOutstanding")  # millions
    except P.ProviderError:
        pass
    try:
        price = P.market.get_quote(ticker).get("price")
    except P.ProviderError:
        pass
    net_debt = ((last.get("long_term_debt") or 0) - (last.get("cash") or 0)) / MILLION
    g = avg(growths)
    assumptions = {
        "revenue": last["revenue"] / MILLION,
        "growth": [round(min(max(g if g is not None else 0.05, -0.2), 0.4), 4)] * 5,
        "operating_margin": [round(op_margin if op_margin is not None else 0.15, 4)] * 5,
        "tax_rate": round(min(max(tax if tax is not None else 0.21, 0), 0.4), 4),
        "da_pct": round(da if da is not None else 0.03, 4), "capex_pct": round(capex if capex is not None else 0.04, 4),
        "nwc_pct": 0.05, "wacc": 0.09, "terminal_growth": 0.025, "net_debt": round(net_debt, 2), "shares": shares,
    }
    provenance = {
        "revenue": f"FY{last['year']} revenue from 10-K", "growth": "3-year average revenue growth (capped -20%..40%)" if g is not None else "Default 5% (history unavailable)",
        "operating_margin": "3-year average operating margin" if op_margin is not None else "Default 15%",
        "tax_rate": "3-year average effective tax rate" if tax is not None else "Default 21% (US statutory)",
        "da_pct": "3-year average D&A / revenue" if da is not None else "Default 3%", "capex_pct": "3-year average capex / revenue" if capex is not None else "Default 4%",
        "nwc_pct": "Assumption: 5% of incremental revenue", "wacc": "Assumption: 9% (edit for the company's risk)",
        "terminal_growth": "Assumption: 2.5% (near long-run nominal GDP growth)", "net_debt": "Long-term debt minus cash, latest 10-K",
        "shares": "Finnhub shares outstanding (millions)" if shares else "Unavailable: enter diluted shares",
    }
    return {"ticker": ticker, "company": facts["name"], "units": "USD millions (per-share values in USD)", "assumptions": assumptions,
            "provenance": provenance, "historical": annual, "price": price, "source": facts["source"]}


class DCFBody(BaseModel):
    revenue: float
    growth: list[float] = Field(min_length=5, max_length=5)
    operating_margin: list[float] = Field(min_length=5, max_length=5)
    tax_rate: float
    da_pct: float = Field(ge=0, le=1)
    capex_pct: float = Field(ge=0, le=1)
    nwc_pct: float = Field(ge=-1, le=1)
    wacc: float
    terminal_growth: float
    net_debt: float = 0.0
    shares: float
    price: float | None = None


@router.post("/dcf")
def run_dcf(body: DCFBody):
    a = body.model_dump()
    price = a.pop("price")
    try:
        result = V.dcf(a)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    _, warnings = V.validate(a)
    return {**result, "warnings": list(dict.fromkeys(warnings + result["warnings"])), "sensitivity": V.sensitivity(a),
            "scenarios": V.scenarios(a), "upside_vs_price": result["value_per_share"] / price - 1 if price else None,
            "disclaimer": "An intrinsic value estimate under the stated assumptions, not a price target or guaranteed market value."}


class SaveBody(BaseModel):
    ticker: str
    name: str = Field(min_length=1, max_length=160)
    assumptions: DCFBody


@router.get("/models")
def list_models(ticker: str | None = None, session: Session = Depends(get_db)):
    stmt = select(ValuationModel).order_by(ValuationModel.created_at.desc())
    if ticker:
        stmt = stmt.where(ValuationModel.ticker == ticker.upper())
    return {"models": [{"id": m.id, "ticker": m.ticker, "name": m.name, "created_at": m.created_at.isoformat() + "Z",
                        "assumptions": json.loads(m.assumptions_json), "value_per_share": json.loads(m.result_json).get("value_per_share")}
                       for m in session.scalars(stmt.limit(100)).all()]}


@router.post("/models")
def save_model(body: SaveBody, session: Session = Depends(get_db)):
    result = run_dcf(body.assumptions)
    m = ValuationModel(ticker=_ticker(body.ticker), name=body.name, assumptions_json=body.assumptions.model_dump_json(),
                       result_json=json.dumps({"value_per_share": result["value_per_share"], "enterprise_value": result["enterprise_value"]}))
    session.add(m)
    session.commit()
    return {"id": m.id}


@router.delete("/models/{mid}")
def delete_model(mid: int, session: Session = Depends(get_db)):
    m = session.get(ValuationModel, mid)
    if m is None:
        raise HTTPException(404, "Model not found")
    session.delete(m)
    session.commit()
    return {"deleted": mid}


def comp_row(ticker: str) -> dict:
    profile = P.market.get_company_profile(ticker)
    metrics = P.market.get_metrics(ticker)
    try:
        quote = P.market.get_quote(ticker)
    except P.ProviderError:
        quote = None
    n = normalize_metrics(metrics, profile, quote)
    shares = profile.get("shareOutstanding")  # millions
    cap = (n["market_cap"] or 0) / MILLION or None
    ev = (n["enterprise_value"] or 0) / MILLION or None
    revenue = metrics.get("revenuePerShareTTM") * shares if metrics.get("revenuePerShareTTM") and shares else None
    ebitda = ev / n["ev_ebitda"] if ev and n["ev_ebitda"] else None
    net_income = n["eps_ttm"] * shares if n["eps_ttm"] is not None and shares else None
    ebit = revenue * n["operating_margin"] / 100 if revenue and n["operating_margin"] is not None else None
    return {"ticker": ticker, "name": profile.get("name") or ticker, "market_cap": cap, "enterprise_value": ev, "revenue": revenue,
            "ebitda": ebitda, "ebit": ebit, "net_income": net_income, "pe": n["pe"], "ev_ebitda": n["ev_ebitda"],
            "ev_revenue": n["ev_revenue"] or _ratio(ev, revenue), "revenue_growth": n["revenue_growth"], "operating_margin": n["operating_margin"],
            "shares": shares, "net_debt": ev - cap if ev and cap else None, "price": n["price"]}


@router.get("/comps/{ticker}")
def comps(ticker: str, peers: str | None = None):
    ticker = _ticker(ticker)
    try:
        names = [_ticker(p) for p in peers.split(",") if p.strip()] if peers else [p for p in P.market.get_peers(ticker) if p != ticker][:8]
        target = comp_row(ticker)
    except P.ProviderError as exc:
        raise _provider_error(exc)
    rows, errors = [], []
    for name in names[:10]:
        try:
            rows.append(comp_row(name))
        except P.ProviderError as exc:
            errors.append(f"{name}: {exc}")
    implied = V.comparable_valuation(target, rows)
    return {"target": target, "peers": rows, "errors": errors, "implied": implied,
            "medians": {k: statistics.median([r[k] for r in rows if r.get(k) is not None]) if any(r.get(k) is not None for r in rows) else None
                        for k in ("pe", "ev_ebitda", "ev_revenue", "revenue_growth", "operating_margin")},
            "units": "USD millions; margins and growth in percent. TTM figures from Finnhub; revenue, EBITDA, EBIT and net income are derived from per-share and multiple data.",
            "peer_source": "User-selected" if peers else "Finnhub peer list (same industry)"}
