"""Macroeconomic Intelligence: FRED indicators, yield curve, release calendar, AI macro analyst."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import providers as P
from ..db import get_db

router = APIRouter(prefix="/api/macro", tags=["macro"])

# (series, label, transform, unit, frequency). transform: level | yoy (percent change vs 12 months earlier) | change
INDICATORS = [
    ("FEDFUNDS", "Effective Federal Funds Rate", "level", "%", "monthly"),
    ("CPIAUCSL", "CPI inflation (all items)", "yoy", "% y/y", "monthly"),
    ("CPILFESL", "Core CPI inflation", "yoy", "% y/y", "monthly"),
    ("PCEPI", "PCE inflation", "yoy", "% y/y", "monthly"),
    ("PCEPILFE", "Core PCE inflation", "yoy", "% y/y", "monthly"),
    ("A191RL1Q225SBEA", "Real GDP growth (annualized)", "level", "% q/q saar", "quarterly"),
    ("UNRATE", "Unemployment rate", "level", "%", "monthly"),
    ("PAYEMS", "Nonfarm payrolls change", "change", "thousands m/m", "monthly"),
    ("DGS2", "2-year Treasury yield", "level", "%", "daily"),
    ("DGS10", "10-year Treasury yield", "level", "%", "daily"),
    ("T10Y2Y", "10y minus 2y Treasury spread", "level", "pp", "daily"),
    ("UMCSENT", "Consumer sentiment (U. Michigan)", "level", "index", "monthly"),
    ("INDPRO", "Industrial production", "yoy", "% y/y", "monthly"),
    ("IPMAN", "Manufacturing output", "yoy", "% y/y", "monthly"),
    ("MANEMP", "Manufacturing employment change", "change", "thousands m/m", "monthly"),
]
CURVE = [("DGS1MO", "1M", 1 / 12), ("DGS3MO", "3M", 0.25), ("DGS6MO", "6M", 0.5), ("DGS1", "1Y", 1), ("DGS2", "2Y", 2),
         ("DGS5", "5Y", 5), ("DGS7", "7Y", 7), ("DGS10", "10Y", 10), ("DGS20", "20Y", 20), ("DGS30", "30Y", 30)]
KEY_RELEASES = ("Consumer Price Index", "Employment Situation", "Gross Domestic Product", "Personal Income and Outlays",
                "Producer Price Index", "Advance Monthly Sales for Retail and Food Services", "Industrial Production and Capacity Utilization",
                "Job Openings and Labor Turnover Survey", "Surveys of Consumers", "H.15 Selected Interest Rates", "Unemployment Insurance Weekly Claims Report")


def transformed(obs: list[tuple[str, float]], transform: str, frequency: str) -> list[tuple[str, float]]:
    if transform == "level":
        return obs
    lag = 12 if frequency == "monthly" else 4
    if transform == "yoy":
        return [(d, (v / obs[i - lag][1] - 1) * 100) for i, (d, v) in enumerate(obs) if i >= lag and obs[i - lag][1]]
    return [(d, v - obs[i - 1][1]) for i, (d, v) in enumerate(obs) if i >= 1]


def value_on_or_before(series: list[tuple[str, float]], day: str):
    best = None
    for d, v in series:
        if d <= day:
            best = (d, v)
        else:
            break
    return best


def indicator(series_id: str, label: str, transform: str, unit: str, frequency: str, history_years: int = 10) -> dict:
    obs = P.economy.get_historical_observations(series_id)
    s = transformed(obs, transform, frequency)
    if not s:
        raise P.ProviderError(f"No data for {series_id}")
    last_date = date.fromisoformat(s[-1][0])
    year_ago = value_on_or_before(s, (last_date - timedelta(days=365)).isoformat())
    five = value_on_or_before(s, (last_date - timedelta(days=365 * 5)).isoformat())
    cutoff = (last_date - timedelta(days=365 * history_years)).isoformat()
    hist = [(d, v) for d, v in s if d >= cutoff]
    if frequency == "daily":  # weekly points keep the payload small
        hist = hist[::5] + ([hist[-1]] if (len(hist) - 1) % 5 else [])
    return {"series_id": series_id, "label": label, "unit": unit, "frequency": frequency, "transform": transform,
            "date": s[-1][0], "value": s[-1][1], "previous_date": s[-2][0] if len(s) > 1 else None, "previous_value": s[-2][1] if len(s) > 1 else None,
            "year_ago_value": year_ago[1] if year_ago else None, "five_years_ago_value": five[1] if five else None,
            "history": [{"date": d, "value": round(v, 4)} for d, v in hist],
            "source_url": f"https://fred.stlouisfed.org/series/{series_id}"}


def yield_curve() -> dict:
    points = []
    today = date.today()
    for sid, label, years in CURVE:
        try:
            obs = P.economy.get_historical_observations(sid)
        except P.ProviderError:
            continue
        latest = obs[-1]
        month = value_on_or_before(obs, (date.fromisoformat(latest[0]) - timedelta(days=30)).isoformat())
        year = value_on_or_before(obs, (date.fromisoformat(latest[0]) - timedelta(days=365)).isoformat())
        points.append({"tenor": label, "years": years, "series_id": sid, "date": latest[0], "current": latest[1],
                       "month_ago": month[1] if month else None, "year_ago": year[1] if year else None})
    by = {p["tenor"]: p["current"] for p in points}
    return {"points": points, "spread_10y_2y": by["10Y"] - by["2Y"] if "10Y" in by and "2Y" in by else None,
            "spread_10y_3m": by["10Y"] - by["3M"] if "10Y" in by and "3M" in by else None,
            "inverted_10y_3m": (by["10Y"] < by["3M"]) if "10Y" in by and "3M" in by else None, "as_of": today.isoformat()}


def snapshot(compact: bool = False) -> dict:
    out, errors = [], []
    for spec in INDICATORS:
        try:
            row = indicator(*spec)
            if compact:
                row.pop("history")
            out.append(row)
        except P.ProviderError as exc:
            errors.append(f"{spec[0]}: {exc}")
    return {"indicators": out, "yield_curve": yield_curve(), "errors": errors, "as_of": datetime.now(timezone.utc).isoformat(),
            "source": "Federal Reserve Bank of St. Louis (FRED). Dates are observation periods, not publication dates."}


@router.get("/snapshot")
def get_snapshot(compact: bool = False):
    return snapshot(compact)


@router.get("/calendar")
def calendar(days: int = 30):
    start = date.today()
    try:
        rows = P.economy.get_release_calendar(start, start + timedelta(days=max(1, min(days, 90))))
    except P.NotConfigured as exc:
        return {"available": False, "reason": str(exc), "releases": []}
    except P.ProviderError as exc:
        raise HTTPException(502, str(exc))
    releases = [{"date": r.get("date"), "release": r.get("release_name"), "release_id": r.get("release_id"),
                 "key": any(k.lower() in (r.get("release_name") or "").lower() for k in KEY_RELEASES)} for r in rows]
    return {"available": True, "releases": [r for r in releases if r["date"] and r["date"] >= start.isoformat()],
            "source": "FRED release calendar (publication dates)."}


class MacroAsk(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


@router.post("/ask")
async def ask(body: MacroAsk, session: Session = Depends(get_db)):
    from ..ai import AINotConfigured, research
    try:
        return await research(body.question, session, scope="macro")
    except AINotConfigured as exc:
        raise HTTPException(503, str(exc))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
