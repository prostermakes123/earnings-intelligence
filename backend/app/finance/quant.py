"""Quantitative research toolkit. Deterministic; no I/O. Returns are simple daily returns (decimals).

Backtests trade on adjusted closes (splits and dividends folded in). A signal computed at the close
of day t is executed at the close of day t+1, so it first earns the return from t+1 to t+2: no
look-ahead. Each change in position pays (cost_bps + slippage_bps) per unit of turnover.
"""
from __future__ import annotations

import math

import numpy as np

TRADING_DAYS = 252


# ---------------------------------------------------------------- performance metrics

def performance(returns: np.ndarray, rf_daily: np.ndarray | float = 0.0, in_market: np.ndarray | None = None) -> dict:
    r = np.asarray(returns, dtype=float)
    if len(r) < 2:
        return {"days": int(len(r))}
    rf = np.broadcast_to(np.asarray(rf_daily, dtype=float), r.shape)
    excess = r - rf
    equity = np.cumprod(1 + r)
    years = len(r) / TRADING_DAYS
    vol = r.std(ddof=1) * math.sqrt(TRADING_DAYS)
    downside = math.sqrt(np.mean(np.minimum(excess, 0) ** 2)) * math.sqrt(TRADING_DAYS)
    peak = np.maximum.accumulate(np.concatenate([[1.0], equity]))[1:]
    active = r[in_market.astype(bool)] if in_market is not None else r
    return {
        "days": int(len(r)),
        "cumulative_return": float(equity[-1] - 1),
        "annualized_return": float(equity[-1] ** (1 / years) - 1) if equity[-1] > 0 else -1.0,
        "volatility": float(vol),
        "sharpe": float(excess.mean() * TRADING_DAYS / vol) if vol > 0 else None,
        "sortino": float(excess.mean() * TRADING_DAYS / downside) if downside > 0 else None,
        "max_drawdown": float((equity / peak - 1).min()),
        "win_rate": float((active > 0).mean()) if len(active) else None,
        "exposure": float(in_market.mean()) if in_market is not None else 1.0,
    }


# ---------------------------------------------------------------- strategies

def _sma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def signals(prices: np.ndarray, strategy: str, params: dict) -> np.ndarray:
    """Target position (0 or 1, long-only) decided at each day's close using data up to that close."""
    p = np.asarray(prices, dtype=float)
    if strategy == "buy_and_hold":
        return np.ones(len(p))
    if strategy == "ma_crossover":
        fast, slow = int(params.get("fast", 50)), int(params.get("slow", 200))
        if fast >= slow:
            raise ValueError("Fast window must be shorter than slow window")
        f, s = _sma(p, fast), _sma(p, slow)
        return np.where(np.isfinite(s) & (f > s), 1.0, 0.0)
    if strategy == "momentum":
        lookback = int(params.get("lookback", 126))
        past = np.concatenate([np.full(lookback, np.nan), p[:-lookback]]) if lookback < len(p) else np.full(len(p), np.nan)
        return np.where(np.isfinite(past) & (p / past - 1 > float(params.get("threshold", 0.0))), 1.0, 0.0)
    if strategy == "mean_reversion":
        window, entry, exit_ = int(params.get("window", 20)), float(params.get("entry_z", 1.5)), float(params.get("exit_z", 0.0))
        mean = _sma(p, window)
        sq = _sma(p * p, window)
        std = np.sqrt(np.maximum(sq - mean * mean, 0) * window / max(window - 1, 1))
        z = np.where(std > 0, (p - mean) / np.where(std > 0, std, 1), 0.0)
        pos, holding = np.zeros(len(p)), False
        for t in range(len(p)):
            if not np.isfinite(mean[t]):
                continue
            if not holding and z[t] <= -entry:
                holding = True
            elif holding and z[t] >= exit_:
                holding = False
            pos[t] = 1.0 if holding else 0.0
        return pos
    raise ValueError(f"Unknown strategy {strategy!r}")


def backtest(dates: list[str], prices: np.ndarray, benchmark: np.ndarray, strategy: str, params: dict,
             cost_bps: float = 5.0, slippage_bps: float = 2.0, rf_daily: np.ndarray | float = 0.0,
             oos_fraction: float = 0.3) -> dict:
    p = np.asarray(prices, dtype=float)
    if len(p) < 60:
        raise ValueError("Need at least 60 trading days of prices")
    sig = signals(p, strategy, params)
    r = p[1:] / p[:-1] - 1                       # r[k]: return from close k to close k+1
    # Position held over r[k] is the signal from close k-1 (executed at close k).
    pos = np.concatenate([[0.0], sig[:-2]]) if strategy != "buy_and_hold" else np.ones(len(r))
    turnover = np.abs(np.diff(np.concatenate([[0.0], pos])))
    strat = pos * r - turnover * (cost_bps + slippage_bps) / 10_000
    bench = np.asarray(benchmark, dtype=float)
    b = bench[1:] / bench[:-1] - 1
    rf = np.broadcast_to(np.asarray(rf_daily, dtype=float), p.shape)[1:] if np.ndim(rf_daily) else rf_daily
    split = int(len(r) * (1 - oos_fraction))
    def section(sl):
        rf_part = rf[sl] if np.ndim(rf) else rf
        return {"strategy": performance(strat[sl], rf_part, pos[sl]), "benchmark": performance(b[sl], rf_part)}
    eq_s, eq_b = np.cumprod(1 + strat), np.cumprod(1 + b)
    step = max(1, len(r) // 600)  # keep the chart payload small
    return {
        "full": section(slice(None)), "in_sample": section(slice(0, split)), "out_of_sample": section(slice(split, None)),
        "split_date": dates[split + 1], "trades": int((turnover > 0).sum()),
        "equity": [{"date": dates[k + 1], "strategy": float(eq_s[k]), "benchmark": float(eq_b[k]), "position": float(pos[k])}
                   for k in range(0, len(r), step)] + ([{"date": dates[-1], "strategy": float(eq_s[-1]), "benchmark": float(eq_b[-1]), "position": float(pos[-1])}] if (len(r) - 1) % step else []),
    }


# ---------------------------------------------------------------- regression / factor models

def ols(y: np.ndarray, X: np.ndarray, names: list[str]) -> dict:
    """OLS with intercept. Returns coefficients, standard errors, t-stats, R^2."""
    y = np.asarray(y, dtype=float)
    X = np.column_stack([np.ones(len(y)), np.asarray(X, dtype=float).reshape(len(y), -1)])
    n, k = X.shape
    if n <= k + 1:
        raise ValueError("Not enough observations for regression")
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    sigma2 = resid @ resid / (n - k)
    cov = sigma2 * np.linalg.pinv(X.T @ X)
    se = np.sqrt(np.diag(cov))
    ss_tot = ((y - y.mean()) ** 2).sum()
    labels = ["intercept"] + names
    return {"n": n, "r_squared": float(1 - (resid @ resid) / ss_tot) if ss_tot > 0 else None,
            "coefficients": {l: float(b) for l, b in zip(labels, beta)},
            "std_errors": {l: float(s) for l, s in zip(labels, se)},
            "t_stats": {l: float(b / s) if s > 0 else None for l, b, s in zip(labels, beta, se)}}


def capm(asset: np.ndarray, market: np.ndarray, rf: np.ndarray) -> dict:
    """Regress daily excess asset returns on excess market returns: r_i - rf = alpha + beta (r_m - rf) + e."""
    fit = ols(asset - rf, (market - rf).reshape(-1, 1), ["market"])
    beta = fit["coefficients"]["market"]
    rf_annual = float(np.mean(rf) * TRADING_DAYS)
    premium = float(np.mean(market - rf) * TRADING_DAYS)
    return {**fit, "beta": beta, "alpha_annualized": fit["coefficients"]["intercept"] * TRADING_DAYS,
            "risk_free_annual": rf_annual, "market_premium_annual": premium,
            "capm_expected_return": rf_annual + beta * premium}


# ---------------------------------------------------------------- options

def _ncdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _npdf(x: float) -> float:
    return math.exp(-x * x / 2) / math.sqrt(2 * math.pi)


def black_scholes(spot: float, strike: float, years: float, rate: float, vol: float, dividend_yield: float = 0.0) -> dict:
    """European option prices and Greeks (Black-Scholes-Merton with continuous dividend yield).
    Theta is per calendar day; vega and rho are per 1 percentage point."""
    if min(spot, strike, years, vol) <= 0:
        raise ValueError("Spot, strike, time and volatility must be positive")
    s, k, t, r, v, q = spot, strike, years, rate, vol, dividend_yield
    d1 = (math.log(s / k) + (r - q + v * v / 2) * t) / (v * math.sqrt(t))
    d2 = d1 - v * math.sqrt(t)
    dq, dr = math.exp(-q * t), math.exp(-r * t)
    call = s * dq * _ncdf(d1) - k * dr * _ncdf(d2)
    put = k * dr * _ncdf(-d2) - s * dq * _ncdf(-d1)
    gamma = dq * _npdf(d1) / (s * v * math.sqrt(t))
    vega = s * dq * _npdf(d1) * math.sqrt(t) / 100
    common = -s * dq * _npdf(d1) * v / (2 * math.sqrt(t))
    return {
        "d1": d1, "d2": d2,
        "call": {"price": call, "delta": dq * _ncdf(d1), "gamma": gamma, "vega": vega,
                 "theta": (common - r * k * dr * _ncdf(d2) + q * s * dq * _ncdf(d1)) / 365,
                 "rho": k * t * dr * _ncdf(d2) / 100},
        "put": {"price": put, "delta": -dq * _ncdf(-d1), "gamma": gamma, "vega": vega,
                "theta": (common + r * k * dr * _ncdf(-d2) - q * s * dq * _ncdf(-d1)) / 365,
                "rho": -k * t * dr * _ncdf(-d2) / 100},
        "put_call_parity_gap": (call - put) - (s * dq - k * dr),
    }


# ---------------------------------------------------------------- simulation & portfolio construction

def monte_carlo_gbm(spot: float, mu: float, sigma: float, days: int, paths: int = 2000, seed: int = 11) -> dict:
    """Geometric Brownian motion with annualized drift mu and volatility sigma."""
    if days < 1 or paths < 10 or sigma < 0 or spot <= 0:
        raise ValueError("Invalid simulation inputs")
    dt = 1 / TRADING_DAYS
    rng = np.random.default_rng(seed)
    shocks = rng.standard_normal((paths, days))
    log_paths = np.cumsum((mu - sigma ** 2 / 2) * dt + sigma * math.sqrt(dt) * shocks, axis=1)
    prices = spot * np.exp(log_paths)
    final = prices[:, -1]
    fan = np.percentile(prices, [5, 25, 50, 75, 95], axis=0)
    step = max(1, days // 250)
    idx = list(range(0, days, step)) + ([days - 1] if (days - 1) % step else [])
    returns = final / spot - 1
    return {
        "fan": [{"day": i + 1, **{f"p{p}": float(fan[j][i]) for j, p in enumerate((5, 25, 50, 75, 95))}} for i in idx],
        "final_percentiles": {f"p{p}": float(np.percentile(final, p)) for p in (5, 25, 50, 75, 95)},
        "prob_loss": float((final < spot).mean()), "expected_final": float(final.mean()),
        "var_95": float(-np.percentile(returns, 5)), "cvar_95": float(-returns[returns <= np.percentile(returns, 5)].mean()),
        "sample_paths": [[float(x) for x in prices[k, idx]] for k in range(min(20, paths))],
    }


def correlation(returns: dict[str, np.ndarray]) -> dict:
    names = list(returns)
    matrix = np.corrcoef(np.vstack([returns[n] for n in names])) if len(names) > 1 else np.ones((1, 1))
    return {"tickers": names, "matrix": [[float(x) for x in row] for row in np.atleast_2d(matrix)]}


def optimize_portfolio(returns: np.ndarray, names: list[str], rf_annual: float = 0.0, points: int = 15) -> dict:
    """Long-only mean-variance optimization from historical daily returns (rows = days, cols = assets)."""
    from scipy.optimize import minimize

    mu = returns.mean(axis=0) * TRADING_DAYS
    cov = np.cov(returns, rowvar=False) * TRADING_DAYS
    n = len(names)
    bounds = [(0.0, 1.0)] * n
    budget = {"type": "eq", "fun": lambda w: w.sum() - 1}
    w0 = np.full(n, 1 / n)
    vol = lambda w: math.sqrt(max(w @ cov @ w, 0))

    def solve(objective, extra=()):
        res = minimize(objective, w0, method="SLSQP", bounds=bounds, constraints=[budget, *extra], options={"ftol": 1e-12, "maxiter": 500})
        return res.x if res.success else None

    def describe(w):
        w = np.clip(w, 0, 1)
        w = w / w.sum()
        return {"weights": {n_: float(x) for n_, x in zip(names, w)}, "expected_return": float(w @ mu),
                "volatility": vol(w), "sharpe": float((w @ mu - rf_annual) / vol(w)) if vol(w) > 0 else None}

    min_var = solve(lambda w: w @ cov @ w)
    max_sharpe = solve(lambda w: -(w @ mu - rf_annual) / max(vol(w), 1e-12))
    frontier = []
    if min_var is not None:
        for target in np.linspace(float(min_var @ mu), float(mu.max()), points):
            w = solve(lambda w: w @ cov @ w, ({"type": "eq", "fun": lambda w, t=target: w @ mu - t},))
            if w is not None:
                d = describe(w)
                frontier.append({"expected_return": d["expected_return"], "volatility": d["volatility"]})
    return {"min_variance": describe(min_var) if min_var is not None else None,
            "max_sharpe": describe(max_sharpe) if max_sharpe is not None else None,
            "equal_weight": describe(w0), "frontier": frontier,
            "assets": [{"ticker": n_, "expected_return": float(m), "volatility": float(math.sqrt(cov[i, i]))} for i, (n_, m) in enumerate(zip(names, mu))]}
