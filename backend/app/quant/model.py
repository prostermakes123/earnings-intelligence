"""The quant model: two gradient-boosted tree models on point-in-time features (features.py), blended.

  market model     P(the stock is higher in HORIZON trading days). Pooled over all names, it mostly learns market timing.
  selection model  P(the stock beats the median stock of the universe over the same days): stock picking.
  blend            P(up) = market + (selection - 0.5), clipped to [0.01, 0.99]. This drives calls and puts.

Training pools every ticker in the universe over ten years of daily bars. Validation is walk-forward over twelve
quarterly windows: each window is scored by models trained only on data ending HORIZON days before it starts (an
embargo, so overlapping labels cannot leak). Per window the report gives the blend's AUC against the real outcome,
accuracy against the base rate and hit rates of its call and put signals, and for the selection model the daily
cross-sectional rank correlation with the outcome (IC) and the return spread between its top and bottom fifth.
The gate (GATE, fixed before the results were seen) needs: blend AUC >= 0.515, a positive mean IC with a t-statistic
of at least 1.65 across windows (one-sided 5%), and a positive mean spread. Directional trades require it.

Survivorship bias: the universe is today's large caps, so the tests contain no delisted companies. Fill costs are not
in these numbers. Treat the metrics as an upper bound.
"""
from __future__ import annotations

import json
import logging
import math
import threading
from datetime import datetime

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import roc_auc_score

from ..config import DATA_DIR
from . import altdata
from .features import FEATURES, HORIZON, LABELS, frame

log = logging.getLogger("quant")
MODEL_DIR = DATA_DIR / "quant"
MODEL_FILE, REPORT_FILE = MODEL_DIR / "model.joblib", MODEL_DIR / "report.json"
GATE = {"min_auc": 0.515, "min_ic_t": 1.65, "min_spread": 0.0}
FOLDS, TEST_DAYS, WARMUP, HISTORY = 12, 63, 252, "10y"
state = {"running": False, "started_at": None, "finished_at": None, "error": None, "progress": ""}
_loaded: dict = {"mtime": None, "bundle": None}
_lock = threading.Lock()


def new_model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(learning_rate=0.05, max_iter=250, max_leaf_nodes=15, min_samples_leaf=300,
                                          l2_regularization=1.0, random_state=0)


def ticker_frame(data, ticker: str, period: str, bench, vix, quote=None, today=None) -> dict:
    from ..paper_trading.market_scanner import with_live_price
    bars = data.get_bars(ticker, period)
    if quote and today:
        bars = with_live_price(bars, quote, today)
    return frame(bars, bench, vix, altdata.earnings_dates(ticker), altdata.fundamentals_history(ticker))


def build_dataset(data, tickers: list[str], progress=None) -> dict:
    bench, vix = data.get_bars("SPY", HISTORY), data.get_bars("^VIX", HISTORY)
    Xs, fwd, dates, names = [], [], [], []
    for n, t in enumerate(tickers):
        if progress:
            progress(f"Features {n + 1}/{len(tickers)}: {t}")
        try:
            fr = ticker_frame(data, t, HISTORY, bench, vix)
        except Exception as exc:
            log.info("quant: %s skipped (%s)", t, exc)
            continue
        idx = np.arange(WARMUP, len(fr["dates"]))
        idx = idx[np.isfinite(fr["fwd"][idx])]
        if not len(idx):
            continue
        Xs.append(fr["X"][idx])
        fwd.append(fr["fwd"][idx])
        dates += [fr["dates"][i] for i in idx]
        names += [t] * len(idx)
    if not Xs:
        raise ValueError("No price history available to train on")
    udates = sorted(set(dates))
    pos = {d: i for i, d in enumerate(udates)}
    f = np.concatenate(fwd)
    di = np.array([pos[d] for d in dates])
    return {"X": np.vstack(Xs), "fwd": f, "y": (f > 0).astype(int), "date_idx": di, "dates": udates, "tickers": np.array(names), **relative(f, di)}


def relative(fwd: np.ndarray, date_idx: np.ndarray) -> dict:
    """Each return minus the median return of all names on the same date."""
    rel = fwd.copy()
    order = np.argsort(date_idx, kind="mergesort")
    bounds = np.flatnonzero(np.diff(date_idx[order])) + 1
    for g in np.split(order, bounds):
        rel[g] = fwd[g] - np.median(fwd[g])
    return {"fwd_rel": rel, "y_rel": (rel > 0).astype(int)}


def blend(p_market: np.ndarray, p_selection: np.ndarray) -> np.ndarray:
    return np.clip(p_market + (p_selection - 0.5), 0.01, 0.99)


def _rank(a: np.ndarray) -> np.ndarray:
    r = np.empty(len(a))
    r[np.argsort(a, kind="mergesort")] = np.arange(len(a))
    return r


def score_window(p: np.ndarray, y: np.ndarray, fwd: np.ndarray, date_idx: np.ndarray, long_t: float = 0.6, short_t: float = 0.4) -> dict:
    ics, spreads = [], []
    for d in np.unique(date_idx):
        m = date_idx == d
        if m.sum() < 10:
            continue
        pp, ff = p[m], fwd[m]
        if np.std(pp) > 0 and np.std(ff) > 0:
            ics.append(float(np.corrcoef(_rank(pp), _rank(ff))[0, 1]))
        q = max(1, int(m.sum() * 0.2))
        order = np.argsort(pp)
        spreads.append(float(ff[order[-q:]].mean() - ff[order[:q]].mean()))
    longs, shorts = p >= long_t, p <= short_t
    return {"n": int(len(y)), "auc": float(roc_auc_score(y, p)) if len(np.unique(y)) == 2 else None,
            "accuracy": float(((p > 0.5) == (y == 1)).mean()), "base_rate": float(y.mean()),
            "ic": float(np.mean(ics)) if ics else None, "spread": float(np.mean(spreads)) if spreads else None,
            "long_signals": int(longs.sum()), "long_hit_rate": float(y[longs].mean()) if longs.any() else None,
            "long_avg_return": float(fwd[longs].mean()) if longs.any() else None,
            "short_signals": int(shorts.sum()), "short_hit_rate": float(1 - y[shorts].mean()) if shorts.any() else None,
            "short_avg_return": float(fwd[shorts].mean()) if shorts.any() else None}


def walk_forward(ds: dict, folds: int = FOLDS, test_days: int = TEST_DAYS, embargo: int = HORIZON, make=new_model) -> list[dict]:
    n = len(ds["dates"])
    start = n - folds * test_days
    if start - embargo < WARMUP // 2:
        raise ValueError("Not enough history for walk-forward validation")
    out = []
    for k in range(folds):
        ts, te = start + k * test_days, min(n, start + (k + 1) * test_days)
        train = ds["date_idx"] < ts - embargo
        test = (ds["date_idx"] >= ts) & (ds["date_idx"] < te)
        if not test.any() or train.sum() < 1000:
            continue
        mm = make().fit(ds["X"][train], ds["y"][train])
        ms_ = make().fit(ds["X"][train], ds["y_rel"][train])
        pm_, ps = mm.predict_proba(ds["X"][test])[:, 1], ms_.predict_proba(ds["X"][test])[:, 1]
        di = ds["date_idx"][test]
        out.append({"fold": k + 1, "train_until": ds["dates"][ts - embargo - 1], "test_from": ds["dates"][ts], "test_to": ds["dates"][te - 1],
                    "train_rows": int(train.sum()),
                    "direction": score_window(blend(pm_, ps), ds["y"][test], ds["fwd"][test], di),
                    "market_only_auc": float(roc_auc_score(ds["y"][test], pm_)) if len(np.unique(ds["y"][test])) == 2 else None,
                    "selection": score_window(ps, ds["y_rel"][test], ds["fwd_rel"][test], di),
                    "_models": (mm, ms_), "_test": test})
    return out


def summarize(folds: list[dict]) -> dict:
    def mean(part, k):
        v = [f[part][k] for f in folds if f[part].get(k) is not None]
        return float(np.mean(v)) if v else None
    ics = [f["selection"]["ic"] for f in folds if f["selection"].get("ic") is not None]
    ic_t = float(np.mean(ics) / (np.std(ics, ddof=1) / np.sqrt(len(ics)))) if len(ics) > 2 and np.std(ics) > 0 else None
    d = {k: mean("direction", k) for k in ("auc", "accuracy", "base_rate", "long_hit_rate", "short_hit_rate", "long_avg_return", "short_avg_return")}
    d["long_signals"] = sum(f["direction"]["long_signals"] for f in folds)
    d["short_signals"] = sum(f["direction"]["short_signals"] for f in folds)
    d["market_only_auc"] = float(np.mean([f["market_only_auc"] for f in folds if f["market_only_auc"] is not None])) if folds else None
    return {"direction": d, "selection": {"ic": mean("selection", "ic"), "ic_t": ic_t, "spread": mean("selection", "spread"),
                                          "positive_ic_windows": sum(1 for x in ics if x > 0), "positive_spread_windows":
                                          sum(1 for f in folds if (f["selection"].get("spread") or 0) > 0), "windows": len(folds)}}


def gate(summary: dict) -> dict:
    d, sel, reasons = summary["direction"], summary["selection"], []
    if d.get("auc") is None or d["auc"] < GATE["min_auc"]:
        reasons.append(f"blended out-of-sample AUC {d.get('auc') or 0:.3f} is below {GATE['min_auc']}")
    if sel.get("ic") is None or sel["ic"] <= 0 or sel.get("ic_t") is None or sel["ic_t"] < GATE["min_ic_t"]:
        reasons.append(f"stock-picking IC {sel.get('ic') or 0:+.4f} (t = {sel.get('ic_t') or 0:.2f}) is not significantly positive "
                       f"(needs t >= {GATE['min_ic_t']})")
    if sel.get("spread") is None or sel["spread"] <= GATE["min_spread"]:
        reasons.append(f"top-minus-bottom fifth spread {(sel.get('spread') or 0):+.3%} is not positive")
    return {"validated": not reasons,
            "reasons": reasons or ["Beats chance out of sample: market direction (AUC), stock picking (IC, significant) and the top-minus-bottom spread"]}


def train(data, tickers: list[str], now: datetime, progress=None) -> dict:
    ds = build_dataset(data, tickers, progress)
    if progress:
        progress(f"Walk-forward validation on {len(ds['y']):,} rows")
    folds = walk_forward(ds)
    summary = summarize(folds)
    verdict = gate(summary)
    importance = {"market": [], "selection": []}
    if folds:  # permutation importance on the newest test window, by AUC
        last = folds[-1]
        pick = np.flatnonzero(last["_test"])
        if len(pick) > 4000:
            pick = np.random.default_rng(0).choice(pick, 4000, replace=False)
        for name, m, y in (("market", last["_models"][0], ds["y"]), ("selection", last["_models"][1], ds["y_rel"])):
            if len(np.unique(y[pick])) == 2:
                pi = permutation_importance(m, ds["X"][pick], y[pick], scoring="roc_auc", n_repeats=3, random_state=0)
                importance[name] = sorted(({"feature": f, "label": LABELS.get(f, f), "importance": float(v)} for f, v in zip(FEATURES, pi.importances_mean)),
                                          key=lambda r: -r["importance"])[:12]
    if progress:
        progress("Fitting the final models on all data")
    final = (new_model().fit(ds["X"], ds["y"]), new_model().fit(ds["X"], ds["y_rel"]))
    report = {"trained_at": now.isoformat() + "Z", "horizon_days": HORIZON, "rows": int(len(ds["y"])), "tickers": int(len(set(ds["tickers"]))),
              "first_date": ds["dates"][0], "last_labeled_date": ds["dates"][-1], "features": len(FEATURES), "gate": GATE,
              "summary": summary, "verdict": verdict, "folds": [{k: v for k, v in f.items() if not k.startswith("_")} for f in folds],
              "importance": importance,
              "caveats": ["Universe is today's large caps: no delisted stocks (survivorship bias).",
                          "No trading costs in these numbers; option spreads cost more than stock spreads.",
                          "Each test window is predicted by models trained only on data ending 5 trading days before it.",
                          "Hit rates count 5-day stock moves; an option also needs the move to beat its premium and time decay.",
                          "News, Congress and 13F adjustments are applied live only; they have no point-in-time history to test on."]}
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({"market": final[0], "selection": final[1], "features": FEATURES, "horizon": HORIZON, "trained_at": report["trained_at"],
                 "validated": verdict["validated"]}, MODEL_FILE)
    REPORT_FILE.write_text(json.dumps(report, indent=1, default=str))
    return report


def train_async(data_factory, tickers_factory, now_factory) -> dict:
    """Start training in a thread unless one is running. Factories are called inside the thread."""
    with _lock:
        if state["running"]:
            return state
        state.update(running=True, started_at=now_factory().isoformat() + "Z", error=None, progress="Starting")

    def run():
        try:
            train(data_factory(), tickers_factory(), now_factory(), progress=lambda m: state.update(progress=m))
            state["error"] = None
        except Exception as exc:
            log.exception("quant training failed")
            state["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            state.update(running=False, finished_at=now_factory().isoformat() + "Z", progress="")

    threading.Thread(target=run, daemon=True, name="quant-train").start()
    return state


def load() -> dict | None:
    if not MODEL_FILE.exists():
        return None
    mtime = MODEL_FILE.stat().st_mtime
    if _loaded["mtime"] != mtime:
        _loaded["bundle"], _loaded["mtime"] = joblib.load(MODEL_FILE), mtime
    return _loaded["bundle"]


def report() -> dict | None:
    return json.loads(REPORT_FILE.read_text()) if REPORT_FILE.exists() else None


def age_days(now: datetime) -> float | None:
    b = load()
    if not b:
        return None
    return (now - datetime.fromisoformat(b["trained_at"].rstrip("Z"))).total_seconds() / 86400


def predict_frame(fr: dict) -> dict | None:
    b = load()
    if b is None or b.get("features") != FEATURES or "market" not in b:
        return None
    x = fr["X"][-1:]
    pm_, ps = float(b["market"].predict_proba(x)[0, 1]), float(b["selection"].predict_proba(x)[0, 1])
    vals = {f: (None if not math.isfinite(v) else round(float(v), 5)) for f, v in zip(FEATURES, x[0])}
    return {"p_up": float(blend(np.array([pm_]), np.array([ps]))[0]), "p_market": pm_, "p_selection": ps, "as_of": fr["dates"][-1],
            "validated": bool(b["validated"]), "trained_at": b["trained_at"], "features": vals}


def predict(data, ticker: str, quote=None, today=None, bench=None, vix=None) -> dict | None:
    bench = bench if bench is not None else data.get_bars("SPY", "2y")
    vix = vix if vix is not None else data.get_bars("^VIX", "2y")
    return predict_frame(ticker_frame(data, ticker, "2y", bench, vix, quote, today))
