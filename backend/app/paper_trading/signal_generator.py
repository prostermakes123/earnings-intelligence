"""Technical indicators and deterministic strategy rules.

Every rule reads only bars up to index i (no look-ahead), so the same functions drive live trading and the
historical evaluation. Prices are split/dividend adjusted (adj_close; high/low scaled by the same factor).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

NAN = float("nan")


def sma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def ema(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        a = 2 / (n + 1)
        out[n - 1] = x[:n].mean()
        for i in range(n, len(x)):
            out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def rsi(x: np.ndarray, n: int = 14) -> np.ndarray:
    """Wilder's RSI."""
    out = np.full(len(x), np.nan)
    if len(x) <= n:
        return out
    d = np.diff(x)
    gain, loss = np.maximum(d, 0), np.maximum(-d, 0)
    g, l = gain[:n].mean(), loss[:n].mean()
    out[n] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    for i in range(n + 1, len(x)):
        g = (g * (n - 1) + gain[i - 1]) / n
        l = (l * (n - 1) + loss[i - 1]) / n
        out[i] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    return out


def rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    for i in range(n - 1, len(x)):
        out[i] = x[i - n + 1:i + 1].std(ddof=0)
    return out


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int = 14) -> np.ndarray:
    """Wilder's Average True Range."""
    out = np.full(len(close), np.nan)
    if len(close) <= n:
        return out
    prev = np.concatenate([[close[0]], close[:-1]])
    tr = np.maximum(high - low, np.maximum(np.abs(high - prev), np.abs(low - prev)))
    out[n] = tr[1:n + 1].mean()
    for i in range(n + 1, len(close)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def lag_return(x: np.ndarray, n: int, skip: int = 0) -> np.ndarray:
    """x[i-skip] / x[i-skip-n] - 1."""
    out = np.full(len(x), np.nan)
    start = n + skip
    if len(x) > start:
        out[start:] = x[n:len(x) - skip] / x[:len(x) - start] - 1
    return out


def compute(bars: list[dict], bench: list[dict] | None = None) -> dict:
    """Indicator arrays aligned with bars. bench (benchmark bars) adds relative strength."""
    close = np.array([b["adj_close"] for b in bars], dtype=float)
    raw = np.array([b["close"] for b in bars], dtype=float)
    factor = np.divide(close, raw, out=np.ones_like(close), where=raw > 0)
    high = np.array([(b.get("high") or b["close"]) for b in bars], dtype=float) * factor
    low = np.array([(b.get("low") or b["close"]) for b in bars], dtype=float) * factor
    volume = np.array([b.get("volume") or 0.0 for b in bars], dtype=float)
    ind = {"dates": [b["date"] for b in bars], "close": close, "high": high, "low": low, "volume": volume,
           "sma20": sma(close, 20), "sma50": sma(close, 50), "sma200": sma(close, 200), "ema20": ema(close, 20),
           "rsi14": rsi(close, 14), "atr14": atr(high, low, close, 14)}
    ema12, ema26 = ema(close, 12), ema(close, 26)
    macd = ema12 - ema26
    sig = np.full(len(close), np.nan)
    valid = np.where(np.isfinite(macd))[0]
    if len(valid) >= 9:
        sig[valid] = ema(macd[valid], 9)
    sd = rolling_std(close, 20)
    rets = np.concatenate([[np.nan], close[1:] / close[:-1] - 1])
    ind.update({"macd": macd, "macd_signal": sig, "macd_hist": macd - sig, "bb_mid": ind["sma20"], "bb_upper": ind["sma20"] + 2 * sd,
                "bb_lower": ind["sma20"] - 2 * sd, "ret21": lag_return(close, 21), "ret63": lag_return(close, 63),
                "mom_6_1": lag_return(close, 126, skip=21), "avg_volume20": sma(volume, 20), "avg_dollar_volume20": sma(volume * raw, 20),
                "volatility20": rolling_std(np.nan_to_num(rets), 20)})
    ind["rs63"] = np.full(len(close), np.nan)
    ind["rs21"] = np.full(len(close), np.nan)
    if bench:
        bmap = {b["date"]: b["adj_close"] for b in bench}
        bclose = np.array([bmap.get(d, np.nan) for d in ind["dates"]], dtype=float)
        for i in range(1, len(bclose)):  # carry the benchmark forward over missing dates
            if not np.isfinite(bclose[i]):
                bclose[i] = bclose[i - 1]
        ind["rs63"] = lag_return(close, 63) - lag_return(bclose, 63)
        ind["rs21"] = lag_return(close, 21) - lag_return(bclose, 21)
    return ind


def snapshot(ind: dict, i: int) -> dict:
    keys = ("close", "sma20", "sma50", "sma200", "ema20", "rsi14", "macd", "macd_signal", "macd_hist", "bb_upper", "bb_lower", "atr14",
            "ret21", "ret63", "mom_6_1", "rs63", "rs21", "avg_volume20", "avg_dollar_volume20", "volatility20")
    out = {}
    for k in keys:
        v = float(ind[k][i])
        out[k] = round(v, 6) if math.isfinite(v) else None
    out["date"] = ind["dates"][i]
    return out


def ok(*vals) -> bool:
    return all(v is not None and math.isfinite(v) for v in vals)


def clip01(x: float) -> float:
    return max(0.0, min(1.0, x))


# ------------------------------------------------------------------ strategies
# entry(ind, i, ctx, params) -> (strength 0..1, rationale) or None
# exit(ind, i, ctx, params, days_held) -> reason or None

def ma_entry(ind, i, ctx, p):
    c, s50, s200, e20 = ind["close"][i], ind["sma50"][i], ind["sma200"][i], ind["ema20"][i]
    if not ok(c, s50, s200, e20) or i < p["cross_lookback"]:
        return None
    crossed = any(ind["sma50"][j - 1] <= ind["sma200"][j - 1] and ind["sma50"][j] > ind["sma200"][j]
                  for j in range(i - p["cross_lookback"] + 1, i + 1) if ok(ind["sma50"][j - 1], ind["sma200"][j - 1]))
    if crossed and c > s50 and e20 > s50:
        return clip01(0.5 + (s50 / s200 - 1) * 20), f"50-day average crossed above the 200-day within {p['cross_lookback']} sessions; price {c:.2f} above both"
    return None


def ma_exit(ind, i, ctx, p, days):
    if ok(ind["sma50"][i], ind["sma200"][i]) and ind["sma50"][i] < ind["sma200"][i]:
        return "50-day average fell below the 200-day"
    if ok(ind["sma200"][i]) and ind["close"][i] < ind["sma200"][i]:
        return "Price closed below the 200-day average"
    return None


def mom_entry(ind, i, ctx, p):
    m, c, s200, h = ind["mom_6_1"][i], ind["close"][i], ind["sma200"][i], ind["macd_hist"][i]
    if ok(m, c, s200, h) and m > p["min_momentum"] and c > s200 and h > 0:
        return clip01(m / (3 * p["min_momentum"])), f"6-month momentum (skipping the last month) {m:.1%} with price above the 200-day average and positive MACD histogram"
    return None


def mom_exit(ind, i, ctx, p, days):
    if ok(ind["mom_6_1"][i]) and ind["mom_6_1"][i] < 0:
        return "6-1 month momentum turned negative"
    if ok(ind["sma200"][i]) and ind["close"][i] < ind["sma200"][i]:
        return "Price closed below the 200-day average"
    return None


def mr_entry(ind, i, ctx, p):
    r, c, lo, s200 = ind["rsi14"][i], ind["close"][i], ind["bb_lower"][i], ind["sma200"][i]
    if ok(r, c, lo, s200) and r < p["rsi_entry"] and c < lo and c > s200:
        return clip01((p["rsi_entry"] - r) / p["rsi_entry"] + 0.4), f"Oversold pullback in an uptrend: RSI {r:.1f}, price below the lower Bollinger band, above the 200-day average"
    return None


def mr_exit(ind, i, ctx, p, days):
    if ok(ind["rsi14"][i]) and ind["rsi14"][i] > p["rsi_exit"]:
        return f"RSI recovered above {p['rsi_exit']}"
    if ok(ind["sma20"][i]) and ind["close"][i] > ind["sma20"][i]:
        return "Price recovered above the 20-day average"
    return None


def rs_entry(ind, i, ctx, p):
    rs63, rs21, c, s50 = ind["rs63"][i], ind["rs21"][i], ind["close"][i], ind["sma50"][i]
    if ok(rs63, rs21, c, s50) and rs63 > p["min_rs"] and rs21 > 0 and c > s50:
        return clip01(rs63 / (3 * p["min_rs"])), f"Outperforming the S&P 500 by {rs63:.1%} over 3 months and {rs21:.1%} over 1 month"
    return None


def rs_exit(ind, i, ctx, p, days):
    if ok(ind["rs63"][i]) and ind["rs63"][i] < 0:
        return "3-month relative strength vs the S&P 500 turned negative"
    return None


def earn_entry(ind, i, ctx, p):
    e = ctx.get("earnings")
    c, s50, r21 = ind["close"][i], ind["sma50"][i], ind["ret21"][i]
    if not e or e.get("surprise_pct") is None or not ok(c, s50, r21):
        return None
    if e["surprise_pct"] >= p["min_surprise_pct"] and e["days_since_period_end"] <= p["max_days_since_quarter"] and c > s50 and r21 > 0:
        return (clip01(0.4 + e["surprise_pct"] / 50),
                f"EPS beat by {e['surprise_pct']:.1f}% for the quarter ended {e['period']}; price up {r21:.1%} over a month and above the 50-day average")
    return None


def earn_exit(ind, i, ctx, p, days):
    if ok(ind["sma50"][i]) and ind["close"][i] < ind["sma50"][i]:
        return "Price closed below the 50-day average"
    return None


def multifactor_score(ind, i, f: dict) -> tuple[float, dict] | None:
    c, s50, s200, h, r, rs = (ind[k][i] for k in ("close", "sma50", "sma200", "macd_hist", "rsi14", "rs63"))
    if not ok(c, s50, s200, h, r):
        return None
    tech = [c > s50, s50 > s200, h > 0, 45 <= r <= 70] + ([rs > 0] if ok(rs) else [])
    fund_checks = {"revenue_growth": lambda v: v > 8, "eps_growth": lambda v: v > 10, "operating_margin": lambda v: v > 15,
                   "forward_pe": lambda v: 0 < v < 35, "debt_to_equity": lambda v: v < 1.5}
    fund = [fn(f[k]) for k, fn in fund_checks.items() if f.get(k) is not None]
    if len(fund) < 3:
        return None
    t, fu = sum(tech) / len(tech), sum(fund) / len(fund)
    return 0.5 * t + 0.5 * fu, {"technical_score": round(t, 3), "fundamental_score": round(fu, 3), "fundamental_checks": len(fund)}


def mf_entry(ind, i, ctx, p):
    res = multifactor_score(ind, i, ctx.get("fundamentals") or {})
    if res and res[0] >= p["min_score"]:
        return res[0], f"Multi-factor score {res[0]:.2f} (technical {res[1]['technical_score']:.2f}, fundamental {res[1]['fundamental_score']:.2f})"
    return None


def mf_exit(ind, i, ctx, p, days):
    if ok(ind["sma50"][i]) and ind["close"][i] < ind["sma50"][i]:
        return "Price closed below the 50-day average"
    res = multifactor_score(ind, i, ctx.get("fundamentals") or {})
    if res and res[0] < p["exit_score"]:
        return f"Multi-factor score fell to {res[0]:.2f}"
    return None


@dataclass
class Strategy:
    key: str
    name: str
    description: str
    entry: Callable
    exit: Callable
    params: dict = field(default_factory=dict)
    backtestable: bool = True
    needs: tuple = ()


STRATEGIES = {s.key: s for s in [
    Strategy("ma_crossover", "Moving-average crossover", "Buy a fresh 50/200-day golden cross with price above both averages; exit on a death cross or a close below the 200-day.",
             ma_entry, ma_exit, {"cross_lookback": 10, "max_hold_days": 120}),
    Strategy("momentum", "Momentum", "Buy strong 6-1 month momentum in an uptrend with positive MACD; exit when momentum turns negative or price breaks the 200-day.",
             mom_entry, mom_exit, {"min_momentum": 0.15, "max_hold_days": 90}),
    Strategy("mean_reversion", "Mean reversion", "Buy oversold pullbacks (RSI and lower Bollinger band) in stocks above their 200-day average; exit on recovery.",
             mr_entry, mr_exit, {"rsi_entry": 30, "rsi_exit": 55, "max_hold_days": 15}),
    Strategy("relative_strength", "Relative strength", "Buy stocks outperforming the S&P 500 over 3 and 1 months while above the 50-day average; exit when 3-month relative strength turns negative.",
             rs_entry, rs_exit, {"min_rs": 0.05, "max_hold_days": 90}),
    Strategy("earnings_momentum", "Earnings momentum", "Buy after a recent EPS beat with positive price follow-through; exit below the 50-day average or after the holding limit.",
             earn_entry, earn_exit, {"min_surprise_pct": 5.0, "max_days_since_quarter": 75, "max_hold_days": 60}, backtestable=False, needs=("earnings",)),
    Strategy("ai_multifactor", "AI-assisted multi-factor", "Combine technical trend checks with growth, margin, valuation and leverage checks; the AI analyst reviews news and context before entry.",
             mf_entry, mf_exit, {"min_score": 0.75, "exit_score": 0.4, "max_hold_days": 120}, backtestable=False, needs=("fundamentals",)),
]}
