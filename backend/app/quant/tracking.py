"""Live scorekeeping for the quant model: every forecast is stored once per stock per day, scored when its
outcome is known, and the running out-of-sample accuracy can block model trades (the live check)."""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
from sklearn.metrics import roc_auc_score
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..paper_trading.models import PaperQuantPrediction as Pred
from .features import HORIZON


def record(session: Session, signals: dict, trained_at: str | None) -> int:
    """Store the first forecast of the day for each stock. signals: ticker -> {p_model, p_market, p_selection, as_of}."""
    rows = [(t, x) for t, x in signals.items() if x.get("p_model") is not None and x.get("as_of")]
    if not rows:
        return 0
    days = {date.fromisoformat(str(x["as_of"])[:10]) for _, x in rows}
    have = set(session.execute(select(Pred.as_of, Pred.ticker).where(Pred.as_of.in_(days))).all())
    n = 0
    for t, x in rows:
        d = date.fromisoformat(str(x["as_of"])[:10])
        if (d, t) in have:
            continue
        session.add(Pred(as_of=d, ticker=t, p=float(x["p_model"]), p_market=x.get("p_market"), p_selection=x.get("p_selection"),
                         model_trained_at=trained_at))
        n += 1
    session.commit()
    return n


def resolve(session: Session, frames: dict, today: date) -> int:
    """Score forecasts whose HORIZON-th trading day has a final close (a bar dated before today)."""
    n = 0
    for r in session.scalars(select(Pred).where(Pred.resolved_on.is_(None), Pred.as_of <= today - timedelta(days=HORIZON))).all():
        fr = frames.get(r.ticker)
        if not fr:
            continue
        dates = [str(d)[:10] for d in fr["dates"]]
        try:
            i = dates.index(r.as_of.isoformat())
        except ValueError:
            continue
        j = i + HORIZON
        if j >= len(dates) or dates[j] >= today.isoformat():
            continue
        c0, c1 = float(fr["close"][i]), float(fr["close"][j])
        if math.isfinite(c0) and math.isfinite(c1) and c0 > 0:
            r.fwd_return, r.resolved_on = c1 / c0 - 1, today
            n += 1
    session.commit()
    return n


def _auc(y: np.ndarray, p: np.ndarray) -> float | None:
    return float(roc_auc_score(y, p)) if len(y) and len(np.unique(y)) == 2 else None


def stats(session: Session, s: dict) -> dict:
    """Live accuracy so far, plus whether it should block model trades."""
    rows = session.execute(select(Pred.as_of, Pred.p, Pred.p_selection, Pred.fwd_return).where(Pred.fwd_return.is_not(None))
                           .order_by(Pred.as_of)).all()
    pending = session.scalar(select(Pred.id).where(Pred.resolved_on.is_(None)).limit(1)) is not None
    out = {"predictions": len(rows), "days": 0, "auc": None, "recent_auc": None, "base_rate": None, "long_hit_rate": None, "long_n": 0,
           "short_hit_rate": None, "short_n": 0, "ic": None, "first": None, "last": None, "pending": pending, "blocked": False,
           "min_days": s["live_min_days"], "min_auc": s["live_min_auc"], "enabled": s["live_check"]}
    if rows:
        d = np.array([r.as_of for r in rows])
        p = np.array([r.p for r in rows], dtype=float)
        f = np.array([r.fwd_return for r in rows], dtype=float)
        y = (f > 0).astype(int)
        days = sorted(set(d))
        recent = d >= days[max(0, len(days) - 20)]
        long, short = p >= s["long_threshold"], p <= s["short_threshold"]
        ics = []
        for day in days:  # stock picking: same-day rank correlation of the selection score with the return
            m = (d == day) & np.array([r.p_selection is not None for r in rows])
            if m.sum() >= 10:
                ps = np.array([rows[k].p_selection for k in np.flatnonzero(m)], dtype=float)
                ic = np.corrcoef(np.argsort(np.argsort(ps)), np.argsort(np.argsort(f[m])))[0, 1]
                if math.isfinite(ic):
                    ics.append(ic)
        out.update(days=len(days), auc=_auc(y, p), recent_auc=_auc(y[recent], p[recent]), base_rate=float(y.mean()),
                   long_hit_rate=float(y[long].mean()) if long.any() else None, long_n=int(long.sum()),
                   short_hit_rate=float(1 - y[short].mean()) if short.any() else None, short_n=int(short.sum()),
                   ic=float(np.mean(ics)) if ics else None, first=days[0].isoformat(), last=days[-1].isoformat())
    if not s["live_check"]:
        out["reason"] = "Live check turned off"
    elif out["days"] < s["live_min_days"]:
        out["reason"] = f"{out['days']} of {s['live_min_days']} trading days of live results: too early to judge"
    else:
        out["blocked"] = out["auc"] is None or out["auc"] < s["live_min_auc"]
        out["reason"] = (f"Live AUC {out['auc'] or 0:.3f} over {out['days']} days is below {s['live_min_auc']}: model trades paused"
                         if out["blocked"] else f"Live AUC {out['auc']:.3f} over {out['days']} days (needs {s['live_min_auc']})")
    return out
