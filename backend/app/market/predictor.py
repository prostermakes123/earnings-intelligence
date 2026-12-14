"""Next-day return predictor: engineered price features + walk-forward Random Forest,
a long/short backtest against buy-and-hold, and Monte Carlo (block bootstrap) evaluation."""
from __future__ import annotations

import numpy as np
from sklearn.ensemble import RandomForestRegressor

TRADING_DAYS = 252
WARMUP = 50                # longest lookback (SMA50) before the first usable row
TRAIN_FRACTION = 0.6       # history the first model is trained on
RETRAIN_EVERY = 63         # refit roughly once a quarter on everything seen so far
MC_PATHS = 1000
MC_BLOCK = 10              # bootstrap blocks keep short-run autocorrelation intact
FEATURES = [
    "ret_1d", "ret_2d", "ret_3d", "ret_4d", "ret_5d",
    "px_vs_sma5", "px_vs_sma20", "px_vs_sma50", "sma5_vs_sma20",
    "vol_5d", "vol_20d", "volume_ratio",
]


def _sma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    c = np.cumsum(np.insert(x, 0, 0.0))
    out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def _rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = np.lib.stride_tricks.sliding_window_view(x, n).std(axis=1, ddof=1)
    return out


def build_features(closes: np.ndarray, volumes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Row t uses data up to and including day t; target t is the return from t to t+1 (NaN on the last day)."""
    ret = np.full(len(closes), np.nan)
    ret[1:] = closes[1:] / closes[:-1] - 1
    lag = lambda k: np.concatenate([np.full(k, np.nan), ret[:-k]]) if k else ret
    sma5, sma20, sma50 = _sma(closes, 5), _sma(closes, 20), _sma(closes, 50)
    avg_vol = _sma(volumes, 20)
    with np.errstate(divide="ignore", invalid="ignore"):
        volume_ratio = np.where(avg_vol > 0, volumes / avg_vol - 1, 0.0)
    X = np.column_stack([
        *(lag(k) for k in range(5)),
        closes / sma5 - 1, closes / sma20 - 1, closes / sma50 - 1, sma5 / sma20 - 1,
        _rolling_std(np.nan_to_num(ret), 5), _rolling_std(np.nan_to_num(ret), 20), volume_ratio,
    ])
    y = np.append(ret[1:], np.nan)
    return X, y


def _model() -> RandomForestRegressor:
    # Shallow trees + big leaves: daily returns are mostly noise, so fight overfitting hard.
    return RandomForestRegressor(n_estimators=200, max_depth=5, min_samples_leaf=40,
                                 max_features=0.5, random_state=42, n_jobs=-1)


def _perf(daily: np.ndarray) -> dict:
    equity = np.cumprod(1 + daily)
    years = len(daily) / TRADING_DAYS
    vol = daily.std(ddof=1) * np.sqrt(TRADING_DAYS)
    peak = np.maximum.accumulate(np.insert(equity, 0, 1.0))[1:]
    return {
        "total_return": float(equity[-1] - 1),
        "cagr": float(equity[-1] ** (1 / years) - 1) if years > 0 and equity[-1] > 0 else None,
        "volatility": float(vol),
        "sharpe": float(daily.mean() * TRADING_DAYS / vol) if vol > 0 else None,
        "max_drawdown": float((equity / peak - 1).min()),
    }


def monte_carlo(strategy: np.ndarray, benchmark: np.ndarray, paths: int = MC_PATHS,
                block: int = MC_BLOCK, seed: int = 7) -> dict:
    """Paired circular block bootstrap: both series resampled on the same days, so comparisons stay fair."""
    n = len(strategy)
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(paths, -(-n // block)))
    idx = ((starts[:, :, None] + np.arange(block)) % n).reshape(paths, -1)[:, :n]
    strat_eq = np.cumprod(1 + strategy[idx], axis=1)
    bench_final = np.prod(1 + benchmark[idx], axis=1)
    strat_final = strat_eq[:, -1]
    q = lambda a: {f"p{p}": float(np.percentile(a, p) - 1) for p in (5, 25, 50, 75, 95)}
    fan = np.percentile(strat_eq, [5, 50, 95], axis=0)
    return {
        "paths": paths,
        "block_days": block,
        "strategy_final": q(strat_final),
        "benchmark_final": q(bench_final),
        "prob_beats_benchmark": float((strat_final > bench_final).mean()),
        "prob_loss": float((strat_final < 1).mean()),
        "fan": {"p5": fan[0].tolist(), "p50": fan[1].tolist(), "p95": fan[2].tolist()},
    }


def run_predictor(rows: list[dict], cost_bps: float = 5.0) -> dict:
    """rows: daily bars oldest-first with trading_date, close, volume (as fetch_daily returns them)."""
    closes = np.array([r["close"] for r in rows], dtype=float)
    volumes = np.array([r["volume"] for r in rows], dtype=float)
    dates = [r["trading_date"].isoformat() for r in rows]
    X, y = build_features(closes, volumes)
    usable = np.arange(WARMUP, len(rows))
    usable = usable[np.isfinite(X[usable]).all(axis=1)]
    labeled = usable[np.isfinite(y[usable])]
    if len(labeled) < 300:
        raise ValueError(f"Need at least ~350 trading days of history; got {len(rows)}.")

    # Walk-forward: predictions for block [s, s+RETRAIN_EVERY) come from a model fit only on rows
    # before s. Row s-1's target is day s's return, already known at day s's close: no look-ahead.
    split = int(len(labeled) * TRAIN_FRACTION)
    test = labeled[split:]
    preds = np.empty(len(test))
    for i in range(0, len(test), RETRAIN_EVERY):
        train = labeled[labeled < test[i]]
        model = _model().fit(X[train], y[train])
        block = test[i:i + RETRAIN_EVERY]
        preds[i:i + len(block)] = model.predict(X[block])

    actual = y[test]
    position = np.sign(preds)
    turnover = np.abs(np.diff(np.insert(position, 0, 0.0)))
    strategy = position * actual - turnover * cost_bps / 10_000
    benchmark = actual
    traded = position != 0
    hit_rate = float((np.sign(actual[traded]) == position[traded]).mean()) if traded.any() else None
    ic = float(np.corrcoef(preds, actual)[0, 1]) if preds.std() > 0 else None

    # Live call: refit on every labeled row, predict the newest bar's next-day return.
    final = _model().fit(X[labeled], y[labeled])
    latest = usable[-1]
    next_pred = float(final.predict(X[latest:latest + 1])[0])
    importances = sorted(zip(FEATURES, final.feature_importances_), key=lambda kv: -kv[1])

    return {
        "params": {"cost_bps": cost_bps, "train_fraction": TRAIN_FRACTION, "retrain_every_days": RETRAIN_EVERY,
                   "model": "RandomForestRegressor(200 trees, depth 5, leaf 40)"},
        "history": {"start": dates[0], "end": dates[-1], "bars": len(rows)},
        "test_period": {"start": dates[test[0] + 1], "end": dates[test[-1] + 1], "days": len(test),
                        "train_days_initial": int(split)},
        "strategy": {**_perf(strategy), "hit_rate": hit_rate, "information_coefficient": ic,
                     "long_days": int((position > 0).sum()), "short_days": int((position < 0).sum()),
                     "trades": int((turnover > 0).sum())},
        "buy_and_hold": _perf(benchmark),
        "equity": [
            {"date": dates[t + 1], "strategy": float(s), "buy_and_hold": float(b)}
            for t, s, b in zip(test, np.cumprod(1 + strategy), np.cumprod(1 + benchmark))
        ],
        "monte_carlo": monte_carlo(strategy, benchmark),
        "next_day": {"as_of": dates[latest], "predicted_return": next_pred,
                     "signal": "long" if next_pred > 0 else "short" if next_pred < 0 else "flat"},
        "feature_importance": [{"feature": f, "importance": float(v)} for f, v in importances],
    }
