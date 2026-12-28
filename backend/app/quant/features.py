"""Point-in-time features for the quant model.

Every value in row t uses only information available at the close of day t: bars up to t, earnings releases
filed on or before t (and their reaction only once the day after has closed), and fundamentals from filings
filed on or before t. The label is the return over the next HORIZON trading days, which is never a feature.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date

import numpy as np

HORIZON = 5
NAN = np.nan

FEATURES = [
    # trend and momentum
    "r1", "r5", "r21", "r63", "r126", "dist_sma20", "dist_sma50", "dist_sma200", "sma50_slope", "hi252", "lo252",
    # oscillators
    "rsi14", "rsi2", "macd_hist", "bb_pctb", "stoch14",
    # volatility
    "vol20", "vol_ratio", "atr_pct", "range_pct",
    # volume
    "volume_z", "up_volume10", "dollar_volume_log",
    # candles
    "body", "upper_wick", "lower_wick", "gap", "close_loc", "inside_bar", "engulf_bull", "engulf_bear", "hammer",
    "shooting_star", "doji", "streak", "body3",
    # market
    "mkt_r5", "mkt_r21", "mkt_dist200", "rel21", "rel63", "vix", "vix_chg5",
    # earnings (SEC 8-K item 2.02 dates)
    "days_since_earnings", "earnings_reaction",
    # fundamentals (SEC XBRL, by filing date)
    "revenue_yoy", "eps_yoy", "operating_margin", "operating_margin_chg",
]

LABELS = {
    "r1": "1-day return", "r5": "5-day return", "r21": "1-month return", "r63": "3-month return", "r126": "6-month return",
    "dist_sma20": "Distance from 20-day average", "dist_sma50": "Distance from 50-day average", "dist_sma200": "Distance from 200-day average",
    "sma50_slope": "50-day average slope", "hi252": "Distance from 52-week high", "lo252": "Distance from 52-week low",
    "rsi14": "RSI (14)", "rsi2": "RSI (2)", "macd_hist": "MACD histogram", "bb_pctb": "Bollinger %B", "stoch14": "Stochastic (14)",
    "vol20": "20-day volatility", "vol_ratio": "Short vs long volatility", "atr_pct": "ATR % of price", "range_pct": "Today's range",
    "volume_z": "Volume vs normal", "up_volume10": "Up-day volume share", "dollar_volume_log": "Dollar volume (size)",
    "body": "Candle body", "upper_wick": "Upper wick", "lower_wick": "Lower wick", "gap": "Opening gap", "close_loc": "Close within range",
    "inside_bar": "Inside bar", "engulf_bull": "Bullish engulfing", "engulf_bear": "Bearish engulfing", "hammer": "Hammer",
    "shooting_star": "Shooting star", "doji": "Doji", "streak": "Up/down streak", "body3": "3-day candle bodies",
    "mkt_r5": "S&P 500 5-day return", "mkt_r21": "S&P 500 1-month return", "mkt_dist200": "S&P 500 vs 200-day average",
    "rel21": "1-month return vs S&P 500", "rel63": "3-month return vs S&P 500", "vix": "VIX", "vix_chg5": "VIX 5-day change",
    "days_since_earnings": "Days since earnings", "earnings_reaction": "Last earnings reaction",
    "revenue_yoy": "Revenue growth (YoY)", "eps_yoy": "EPS growth (YoY)", "operating_margin": "Operating margin",
    "operating_margin_chg": "Operating margin change",
}


def _shift(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, NAN)
    if n < len(x):
        out[n:] = x[:-n] if n else x
    return out


def _sma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, NAN)
    if len(x) >= n:
        c = np.cumsum(np.insert(np.nan_to_num(x), 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def _ema(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, NAN)
    if len(x) < n:
        return out
    a = 2 / (n + 1)
    out[n - 1] = np.mean(x[:n])
    for i in range(n, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def _window(x: np.ndarray, n: int, fn) -> np.ndarray:
    out = np.full_like(x, NAN)
    if len(x) >= n:
        out[n - 1:] = fn(np.lib.stride_tricks.sliding_window_view(x, n), axis=1)
    return out


def _rsi(c: np.ndarray, n: int) -> np.ndarray:
    d = np.diff(c, prepend=NAN)
    up, dn = np.where(d > 0, d, 0.0), np.where(d < 0, -d, 0.0)
    out = np.full_like(c, NAN)
    if len(c) <= n:
        return out
    au, ad = up[1:n + 1].mean(), dn[1:n + 1].mean()
    for i in range(n, len(c)):
        if i > n:
            au, ad = (au * (n - 1) + up[i]) / n, (ad * (n - 1) + dn[i]) / n
        out[i] = 100.0 if ad == 0 else 100 - 100 / (1 + au / ad)
    return out


def _align(dates: list[str], bars: list[dict] | None, key: str = "adj_close") -> np.ndarray:
    """Another series' value on each date (carried forward from its last earlier date, never from a later one)."""
    if not bars:
        return np.full(len(dates), NAN)
    ds = [b["date"] for b in bars]
    vals = [float(b.get(key) or b.get("close") or NAN) for b in bars]
    out = np.full(len(dates), NAN)
    for i, d in enumerate(dates):
        j = bisect_right(ds, d) - 1
        if j >= 0:
            out[i] = vals[j]
    return out


def ohlcv(bars: list[dict]) -> dict:
    """Split-and-dividend adjusted OHLCV arrays (open/high/low scaled by adj_close/close)."""
    close = np.array([float(b.get("close") or NAN) for b in bars])
    adj = np.array([float(b.get("adj_close") or b.get("close") or NAN) for b in bars])
    f = np.where(close > 0, adj / close, 1.0)
    get = lambda k: np.array([float(b.get(k) if b.get(k) is not None else NAN) for b in bars]) * f  # noqa: E731
    o, h, l_ = get("open"), get("high"), get("low")
    o = np.where(np.isfinite(o) & (o > 0), o, adj)
    h = np.where(np.isfinite(h) & (h > 0), np.maximum(h, adj), adj)
    l_ = np.where(np.isfinite(l_) & (l_ > 0), np.minimum(l_, adj), adj)
    v = np.array([float(b.get("volume") or 0.0) for b in bars])
    return {"dates": [b["date"] for b in bars], "open": o, "high": h, "low": l_, "close": adj, "raw_close": close, "volume": v}


def frame(bars: list[dict], bench: list[dict] | None = None, vix: list[dict] | None = None,
          earnings_dates: list[date] | None = None, fundamentals: list[dict] | None = None) -> dict:
    """Feature matrix for one ticker: {"dates", "X" (n x len(FEATURES)), "close", "fwd" (next-HORIZON return, NaN at the end)}."""
    a = ohlcv(bars)
    dates, o, h, l_, c, v = a["dates"], a["open"], a["high"], a["low"], a["close"], a["volume"]
    n = len(c)
    f: dict[str, np.ndarray] = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        r = c / _shift(c, 1) - 1
        for k, lag in (("r1", 1), ("r5", 5), ("r21", 21), ("r63", 63), ("r126", 126)):
            f[k] = c / _shift(c, lag) - 1
        s20, s50, s200 = _sma(c, 20), _sma(c, 50), _sma(c, 200)
        f["dist_sma20"], f["dist_sma50"], f["dist_sma200"] = c / s20 - 1, c / s50 - 1, c / s200 - 1
        f["sma50_slope"] = s50 / _shift(s50, 10) - 1
        f["hi252"] = c / _window(h, 252, np.max) - 1
        f["lo252"] = c / _window(l_, 252, np.min) - 1
        f["rsi14"], f["rsi2"] = _rsi(c, 14), _rsi(c, 2)
        macd = _ema(c, 12) - _ema(c, 26)
        sig = np.full_like(macd, NAN)
        ok = np.where(np.isfinite(macd))[0]
        if len(ok) >= 9:
            sig[ok] = _ema(macd[ok], 9)
        f["macd_hist"] = (macd - sig) / c
        sd20 = _window(c, 20, np.std)
        f["bb_pctb"] = (c - (s20 - 2 * sd20)) / (4 * sd20)
        lo14, hi14 = _window(l_, 14, np.min), _window(h, 14, np.max)
        f["stoch14"] = (c - lo14) / (hi14 - lo14)
        f["vol20"] = _window(r, 20, np.std) * np.sqrt(252)
        f["vol_ratio"] = _window(r, 5, np.std) / _window(r, 60, np.std)
        tr = np.maximum(h - l_, np.maximum(np.abs(h - _shift(c, 1)), np.abs(l_ - _shift(c, 1))))
        f["atr_pct"] = _sma(tr, 14) / c
        rng = h - l_
        f["range_pct"] = rng / c
        lv = np.log(np.where(v > 0, v, NAN))
        f["volume_z"] = (lv - _shift(_sma(lv, 20), 1)) / _shift(_window(lv, 20, np.std), 1)
        upv = np.where(r > 0, v, 0.0)
        f["up_volume10"] = _sma(upv, 10) / _sma(v, 10)
        f["dollar_volume_log"] = np.log10(_sma(a["raw_close"] * v, 20))
        rr = np.where(rng > 0, rng, NAN)
        body = (c - o) / rr
        f["body"] = body
        f["upper_wick"] = (h - np.maximum(o, c)) / rr
        f["lower_wick"] = (np.minimum(o, c) - l_) / rr
        f["gap"] = o / _shift(c, 1) - 1
        f["close_loc"] = (c - l_) / rr
        ph, pl, po, pc = _shift(h, 1), _shift(l_, 1), _shift(o, 1), _shift(c, 1)
        f["inside_bar"] = ((h <= ph) & (l_ >= pl)).astype(float)
        f["engulf_bull"] = ((pc < po) & (c > o) & (o <= pc) & (c >= po)).astype(float)
        f["engulf_bear"] = ((pc > po) & (c < o) & (o >= pc) & (c <= po)).astype(float)
        f["hammer"] = ((f["lower_wick"] >= 0.6) & (np.abs(body) <= 0.3) & (f["dist_sma20"] < 0)).astype(float)
        f["shooting_star"] = ((f["upper_wick"] >= 0.6) & (np.abs(body) <= 0.3) & (f["dist_sma20"] > 0)).astype(float)
        f["doji"] = (np.abs(body) <= 0.1).astype(float)
        streak = np.zeros(n)
        for i in range(1, n):
            if r[i] > 0:
                streak[i] = max(0, streak[i - 1]) + 1
            elif r[i] < 0:
                streak[i] = min(0, streak[i - 1]) - 1
        f["streak"] = np.clip(streak, -10, 10)
        bpc = (c - o) / c
        f["body3"] = bpc + _shift(bpc, 1) + _shift(bpc, 2)
        m = _align(dates, bench)
        f["mkt_r5"], f["mkt_r21"] = m / _shift(m, 5) - 1, m / _shift(m, 21) - 1
        f["mkt_dist200"] = m / _sma(m, 200) - 1
        f["rel21"], f["rel63"] = f["r21"] - f["mkt_r21"], f["r63"] - (m / _shift(m, 63) - 1)
        vx = _align(dates, vix, "close")
        f["vix"], f["vix_chg5"] = vx, vx / _shift(vx, 5) - 1

    # earnings: the reaction (close before the release day to close of the day after) is known only from the day after
    f["days_since_earnings"] = np.full(n, NAN)
    f["earnings_reaction"] = np.full(n, NAN)
    if earnings_dates:
        idx = sorted({bisect_right(dates, d.isoformat()) - 1 + (0 if d.isoformat() in dates else 1) for d in earnings_dates})
        idx = [i for i in idx if 0 < i < n]  # index of the release day (or the next trading day)
        for e in idx:
            for t in range(e, min(n, e + 121)):
                f["days_since_earnings"][t] = t - e  # overwritten by later events
            if e + 1 < n:
                react = c[e + 1] / c[e - 1] - 1
                for t in range(e + 1, min(n, e + 64)):
                    f["earnings_reaction"][t] = react
    # fundamentals: the newest quarter whose filing date is on or before t
    for k in ("revenue_yoy", "eps_yoy", "operating_margin", "operating_margin_chg"):
        f[k] = np.full(n, NAN)
    if fundamentals:
        rows = sorted((r for r in fundamentals if r.get("filed")), key=lambda r: (r["filed"], r.get("end") or ""))
        filed = [r["filed"] for r in rows]
        for t, d in enumerate(dates):
            j = bisect_left(filed, d) - 1  # filed strictly before t: a filing can arrive after the close
            if j < 0:
                continue
            row = rows[j]
            prev = rows[j - 1] if j > 0 else None
            f["revenue_yoy"][t] = row.get("revenue_yoy") if row.get("revenue_yoy") is not None else NAN
            f["eps_yoy"][t] = row.get("eps_yoy") if row.get("eps_yoy") is not None else NAN
            om = row.get("operating_margin")
            f["operating_margin"][t] = om if om is not None else NAN
            if om is not None and prev and prev.get("operating_margin") is not None:
                f["operating_margin_chg"][t] = om - prev["operating_margin"]

    X = np.column_stack([f[k] for k in FEATURES]).astype(float)
    X[~np.isfinite(X)] = NAN
    fwd = np.full(n, NAN)
    if n > HORIZON:
        fwd[:-HORIZON] = c[HORIZON:] / c[:-HORIZON] - 1
    return {"dates": dates, "X": X, "close": c, "fwd": fwd, "ret1": r}
