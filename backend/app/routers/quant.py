"""Quantitative Research Lab endpoints. Math lives in app/finance/quant.py."""
from __future__ import annotations

import io
import zipfile
from datetime import date, timedelta

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import providers as P
from ..finance import quant as Q
from .markets import _provider_error, _ticker

router = APIRouter(prefix="/api/quant", tags=["quant lab"])
PERIOD = "^(1y|2y|5y|10y|max)$"


def adj_series(ticker: str, period: str) -> dict[str, float]:
    try:
        return {b["date"]: b["adj_close"] for b in P.market.get_historical_prices(_ticker(ticker), period)}
    except P.ProviderError as exc:
        raise _provider_error(exc)


def aligned(tickers: list[str], period: str) -> tuple[list[str], np.ndarray]:
    """Common trading days and an (days x tickers) matrix of adjusted closes."""
    series = [adj_series(t, period) for t in tickers]
    days = sorted(set.intersection(*(set(s) for s in series)))
    if len(days) < 60:
        raise HTTPException(422, "Fewer than 60 common trading days across the selected tickers")
    return days, np.array([[s[d] for s in series] for d in days])


def risk_free_daily(days: list[str]) -> tuple[np.ndarray, str]:
    """Daily risk-free rate from the 3-month Treasury bill (FRED DGS3MO, annual %), carried forward."""
    try:
        obs = dict(P.economy.get_historical_observations("DGS3MO"))
    except P.ProviderError:
        return np.zeros(len(days)), "Risk-free rate unavailable (FRED); 0% used."
    out, last = [], None
    keys = sorted(obs)
    i = 0
    for d in days:
        while i < len(keys) and keys[i] <= d:
            last = obs[keys[i]]
            i += 1
        out.append(((1 + (last or 0) / 100) ** (1 / 252) - 1))
    return np.array(out), "Risk-free: 3-month Treasury bill (FRED DGS3MO), converted to a daily rate."


class BacktestBody(BaseModel):
    ticker: str
    strategy: str = Field(pattern="^(buy_and_hold|ma_crossover|momentum|mean_reversion)$")
    params: dict = {}
    period: str = Field(default="10y", pattern=PERIOD)
    benchmark: str = "SPY"
    cost_bps: float = Field(default=5, ge=0, le=200)
    slippage_bps: float = Field(default=2, ge=0, le=200)
    oos_fraction: float = Field(default=0.3, ge=0.1, le=0.5)


@router.post("/backtest")
def backtest(body: BacktestBody):
    days, m = aligned([body.ticker, body.benchmark], body.period)
    rf, rf_note = risk_free_daily(days)
    try:
        params = {k: float(v) for k, v in body.params.items()}
        result = Q.backtest(days, m[:, 0], m[:, 1], body.strategy, params, body.cost_bps, body.slippage_bps, rf, body.oos_fraction)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    return {**result, "ticker": body.ticker.upper(), "benchmark": body.benchmark.upper(), "start": days[0], "end": days[-1],
            "assumptions": {"execution": "Signal at close t, filled at close t+1 (no look-ahead).", "prices": "Yahoo adjusted closes (splits and dividends).",
                            "costs": f"{body.cost_bps} bps commission + {body.slippage_bps} bps slippage per unit of turnover.",
                            "risk_free": rf_note, "out_of_sample": f"Last {body.oos_fraction:.0%} of the period is reported separately; parameters are fixed in advance, not fitted.",
                            "survivorship": "Tickers are chosen today, so delisted companies are absent: results can be biased upward."}}


class CapmBody(BaseModel):
    ticker: str
    benchmark: str = "SPY"
    period: str = Field(default="5y", pattern=PERIOD)


@router.post("/capm")
def capm(body: CapmBody):
    days, m = aligned([body.ticker, body.benchmark], body.period)
    r = m[1:] / m[:-1] - 1
    rf, note = risk_free_daily(days[1:])
    out = Q.capm(r[:, 0], r[:, 1], rf)
    return {**out, "ticker": body.ticker.upper(), "benchmark": body.benchmark.upper(), "start": days[0], "end": days[-1], "risk_free_note": note,
            "interpretation_note": "Beta and alpha are historical estimates; they change over time and carry estimation error (see standard errors)."}


FF_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_daily_CSV.zip"


def fama_french_daily() -> dict[str, list[float]]:
    def fetch():
        raw = P._get("fred", FF_URL).content  # shortcut: reuses the light FRED throttle for this keyless download
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            text = z.read(z.namelist()[0]).decode("latin-1")
        out = {}
        for line in text.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) == 5 and len(parts[0]) == 8 and parts[0].isdigit() and parts[0] >= "20000101":
                out[f"{parts[0][:4]}-{parts[0][4:6]}-{parts[0][6:]}"] = [float(x) / 100 for x in parts[1:]]
        if not out:
            raise P.ProviderError("Could not parse the Fama-French file")
        return out
    return P.cached("famafrench:3f:daily", timedelta(days=7), "kenfrench", fetch)


@router.post("/fama-french")
def fama_french(body: CapmBody):
    series = adj_series(body.ticker, body.period)
    try:
        factors = fama_french_daily()
    except P.ProviderError as exc:
        raise _provider_error(exc)
    days = sorted(series)
    rows = [(d, series[d] / series[p] - 1, factors[d]) for p, d in zip(days, days[1:]) if d in factors]
    if len(rows) < 60:
        raise HTTPException(422, "Not enough overlap with the Fama-French data (it lags by about a month)")
    y = np.array([r - f[3] for _, r, f in rows])
    X = np.array([f[:3] for _, _, f in rows])
    fit = Q.ols(y, X, ["mkt_rf", "smb", "hml"])
    return {**fit, "ticker": body.ticker.upper(), "start": rows[0][0], "end": rows[-1][0],
            "alpha_annualized": fit["coefficients"]["intercept"] * 252,
            "source": "Kenneth R. French Data Library, daily 3-factor file (Mkt-RF, SMB, HML, RF).",
            "note": "SMB > 0 tilts small, HML > 0 tilts value. Factor loadings describe historical co-movement, not causation."}


class BSBody(BaseModel):
    spot: float = Field(gt=0)
    strike: float = Field(gt=0)
    days: float = Field(gt=0, le=3650)
    rate: float = Field(ge=-0.05, le=0.5)
    volatility: float = Field(gt=0, le=5)
    dividend_yield: float = Field(default=0, ge=0, le=0.5)


@router.post("/black-scholes")
def black_scholes(body: BSBody):
    out = Q.black_scholes(body.spot, body.strike, body.days / 365, body.rate, body.volatility, body.dividend_yield)
    return {**out, "assumptions": "European exercise, constant volatility and rates, continuous dividend yield, lognormal prices."}


class HistVolBody(BaseModel):
    ticker: str
    period: str = Field(default="1y", pattern=PERIOD)


@router.post("/historical-volatility")
def historical_volatility(body: HistVolBody):
    series = adj_series(body.ticker, body.period)
    p = np.array([series[d] for d in sorted(series)])
    r = np.diff(np.log(p))
    return {"ticker": body.ticker.upper(), "spot": float(p[-1]), "annualized_volatility": float(r.std(ddof=1) * np.sqrt(252)),
            "annualized_drift": float(r.mean() * 252 + r.var(ddof=1) * 252 / 2), "days": int(len(r))}


class MCBody(BaseModel):
    ticker: str | None = None
    spot: float | None = Field(default=None, gt=0)
    mu: float | None = Field(default=None, ge=-1, le=2)
    sigma: float | None = Field(default=None, gt=0, le=3)
    days: int = Field(default=252, ge=5, le=2520)
    paths: int = Field(default=2000, ge=100, le=20000)
    period: str = Field(default="5y", pattern=PERIOD)


@router.post("/monte-carlo")
def monte_carlo(body: MCBody):
    est = historical_volatility(HistVolBody(ticker=body.ticker, period=body.period)) if body.ticker else None
    spot = body.spot or (est or {}).get("spot")
    mu = body.mu if body.mu is not None else (est or {}).get("annualized_drift")
    sigma = body.sigma or (est or {}).get("annualized_volatility")
    if spot is None or mu is None or sigma is None:
        raise HTTPException(422, "Give a ticker, or spot, drift (mu) and volatility (sigma)")
    out = Q.monte_carlo_gbm(spot, mu, sigma, body.days, body.paths)
    return {**out, "inputs": {"spot": spot, "mu": mu, "sigma": sigma, "days": body.days, "paths": body.paths,
                              "estimated_from": f"{body.ticker.upper()} {body.period} history" if est else "user input"},
            "note": "Geometric Brownian motion: constant drift and volatility, no jumps. Historical drift is a noisy estimate, not a forecast."}


class TickersBody(BaseModel):
    tickers: list[str] = Field(min_length=2, max_length=12)
    period: str = Field(default="2y", pattern=PERIOD)


@router.post("/correlation")
def correlation(body: TickersBody):
    days, m = aligned(body.tickers, body.period)
    r = m[1:] / m[:-1] - 1
    out = Q.correlation({t.upper(): r[:, i] for i, t in enumerate(body.tickers)})
    vol = r.std(axis=0, ddof=1) * np.sqrt(252)
    return {**out, "annualized_volatility": {t.upper(): float(v) for t, v in zip(body.tickers, vol)}, "start": days[0], "end": days[-1], "days": len(days) - 1}


class RegressionBody(BaseModel):
    y: str
    x: list[str] = Field(min_length=1, max_length=6)
    period: str = Field(default="2y", pattern=PERIOD)


@router.post("/regression")
def regression(body: RegressionBody):
    names = [body.y] + body.x
    days, m = aligned(names, body.period)
    r = m[1:] / m[:-1] - 1
    fit = Q.ols(r[:, 0], r[:, 1:], [x.upper() for x in body.x])
    return {**fit, "y": body.y.upper(), "start": days[0], "end": days[-1], "model": "Daily returns, OLS with intercept"}


@router.post("/optimize")
def optimize(body: TickersBody):
    days, m = aligned(body.tickers, body.period)
    r = m[1:] / m[:-1] - 1
    rf, note = risk_free_daily(days[1:])
    out = Q.optimize_portfolio(r, [t.upper() for t in body.tickers], float(rf.mean() * 252))
    return {**out, "start": days[0], "end": days[-1], "risk_free_note": note,
            "note": "Long-only mean-variance optimization on historical returns. Expected returns are estimated from the past and are highly uncertain."}


@router.get("/forecast/{ticker}")
def forecast(ticker: str):
    """The quant model's 5-day view for any ticker, with every adjustment and the model's validation status. Not advice."""
    from datetime import datetime, timezone
    from ..paper_trading import aggressive, market_scanner as ms
    from ..paper_trading.config import AGGRESSIVE_DEFAULTS as S
    from ..quant import altdata, model
    t = _ticker(ticker)
    if model.load() is None:
        return {"ticker": t, "available": False, "reason": "The quant model has not been trained yet (Paper trading, an aggressive agent, Quant model tab)."}
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    data = ms.LiveData()
    try:
        quote = data.get_quote(t)
    except Exception:
        quote = None
    try:
        pr = model.predict(data, t, quote, ms.session_date(now))
    except Exception as exc:
        raise _provider_error(exc)
    if pr is None:
        return {"ticker": t, "available": False, "reason": "The saved model does not match the current feature set: retrain it."}
    news = altdata.news_signal(t, now)
    congress = altdata.congress_trades(now)["by_ticker"].get(t)
    smart = altdata.smart_money()["by_ticker"].get(t)
    parts = aggressive.combined_probability(pr["p_up"], S, news, congress, smart)
    rep = model.report() or {}
    return {"ticker": t, "available": True, "horizon_days": model.HORIZON, "as_of": pr["as_of"], "probability_up": parts["final"], "parts": parts,
            "market_component": pr["p_market"], "selection_component": pr["p_selection"],
            "validated": pr["validated"], "verdict": (rep.get("verdict") or {}).get("reasons"), "summary": rep.get("summary"),
            "trained_at": pr["trained_at"], "features": pr["features"], "labels": model.LABELS, "importance": {k: v[:8] for k, v in (rep.get("importance") or {}).items()} if isinstance(rep.get("importance"), dict) else [],
            "news": {k: news[k] for k in ("score", "headlines", "top", "veto")}, "congress": congress, "smart_money": smart,
            "label": "Model output, not advice. Probabilities near 50% mean no edge."}
