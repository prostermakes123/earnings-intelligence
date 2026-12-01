"""Event-study calculations and historical backtesting.

Event window definition: for an earnings call on date D, the base price is the
close of the first trading session on or after D. A window of N trading days
compares that base close with the close N trading sessions later. Returns are
simple percentage changes. The benchmark-adjusted (abnormal) return subtracts
the same-window return of the configured benchmark (default SPY).
"""
from __future__ import annotations

import math
from datetime import date
from statistics import mean, median, pstdev

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import BENCHMARK_SYMBOL
from ..models import Company, EarningsCall, EventStudy, SentimentResult, StockPrice, Transcript

WINDOWS = [1, 3, 5, 10, 20]


def _series(session: Session, company_id: int) -> list[tuple[date, float]]:
    rows = session.execute(
        select(StockPrice.trading_date, StockPrice.close)
        .where(StockPrice.company_id == company_id)
        .order_by(StockPrice.trading_date)
    ).all()
    return [(row[0], float(row[1])) for row in rows]


def _base_index(series: list[tuple[date, float]], target: date) -> int | None:
    for i, (day, _) in enumerate(series):
        if day >= target:
            return i
    return None


def _benchmark_map(session: Session) -> tuple[list[date], dict[date, float]]:
    benchmark = session.scalar(select(Company).where(Company.ticker == BENCHMARK_SYMBOL))
    if benchmark is None:
        return [], {}
    series = _series(session, benchmark.id)
    return [d for d, _ in series], dict(series)


def _bench_return(series: list[tuple[date, float]], base: date, end: date) -> float | None:
    base_idx = _base_index(series, base)
    if base_idx is None:
        return None
    end_idx = _base_index(series, end)
    if end_idx is None or series[base_idx][1] == 0:
        return None
    return (series[end_idx][1] / series[base_idx][1] - 1.0) * 100.0


def compute_call_event_studies(session: Session, call: EarningsCall, windows: list[int] | None = None) -> list[dict]:
    windows = windows or WINDOWS
    series = _series(session, call.company_id)
    if not series:
        return []
    benchmark = session.scalar(select(Company).where(Company.ticker == BENCHMARK_SYMBOL))
    bench = _series(session, benchmark.id) if benchmark else []
    idx = _base_index(series, call.earnings_date)
    if idx is None:
        return []

    session.execute(delete(EventStudy).where(EventStudy.earnings_call_id == call.id))
    rows = []
    for window in windows:
        end_idx = idx + window
        if end_idx >= len(series):
            continue
        base_day, base_close = series[idx]
        end_day, end_close = series[end_idx]
        if base_close == 0:
            continue
        ret = (end_close / base_close - 1.0) * 100.0
        bench_ret = _bench_return(bench, base_day, end_day) if bench else None
        abnormal = ret - bench_ret if bench_ret is not None else None
        row = EventStudy(
            earnings_call_id=call.id,
            event_window=window,
            return_percentage=round(ret, 4),
            benchmark_return=round(bench_ret, 4) if bench_ret is not None else None,
            abnormal_return=round(abnormal, 4) if abnormal is not None else None,
        )
        session.add(row)
        rows.append(
            {
                "window": window,
                "base_date": base_day.isoformat(),
                "end_date": end_day.isoformat(),
                "return_pct": round(ret, 4),
                "benchmark_return": round(bench_ret, 4) if bench_ret is not None else None,
                "abnormal_return": round(abnormal, 4) if abnormal is not None else None,
            }
        )
    session.commit()
    return rows


def recompute_all_event_studies(session: Session) -> int:
    calls = session.scalars(select(EarningsCall).order_by(EarningsCall.earnings_date)).all()
    count = 0
    for call in calls:
        count += len(compute_call_event_studies(session, call))
    return count


def _stats(returns: list[float], benchmark: list[float], cost_bps: float) -> dict:
    if not returns:
        return {"n": 0}
    net = [r - 2 * cost_bps / 100.0 for r in returns]
    n = len(net)
    avg = mean(net)
    sd = pstdev(net) if n > 1 else 0.0
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    curve = []
    for value in net:
        equity *= 1 + value / 100.0
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1.0)
        curve.append(equity)
    return {
        "n": n,
        "mean_return": round(avg, 4),
        "median_return": round(median(net), 4),
        "win_rate": round(sum(1 for r in net if r > 0) / n, 4),
        "stdev": round(sd, 4),
        "ci95_low": round(avg - 1.96 * sd / math.sqrt(n), 4),
        "ci95_high": round(avg + 1.96 * sd / math.sqrt(n), 4),
        "min_return": round(min(net), 4),
        "max_return": round(max(net), 4),
        "max_drawdown": round(max_dd, 4),
        "benchmark_mean": round(mean(benchmark), 4) if benchmark else None,
        "excess_mean": round(avg - mean(benchmark), 4) if benchmark else None,
        "equity_curve": [round(v, 4) for v in curve],
    }


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3 or len(xs) != len(ys):
        return None
    mx, my = mean(xs), mean(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
    if den == 0:
        return None
    return round(num / den, 4)


def run_backtest(
    session: Session,
    window: int = 5,
    min_samples: int = 5,
    cost_bps: float = 5.0,
) -> dict:
    calls = session.execute(
        select(EarningsCall, Company, SentimentResult, Transcript)
        .join(Company, Company.id == EarningsCall.company_id)
        .join(Transcript, Transcript.earnings_call_id == EarningsCall.id)
        .join(SentimentResult, SentimentResult.transcript_id == Transcript.id)
        .where(Company.is_benchmark.is_(False))
        .order_by(EarningsCall.earnings_date)
    ).all()

    bench_series = _series(
        session,
        session.scalar(select(Company.id).where(Company.ticker == BENCHMARK_SYMBOL)) or -1,
    )
    price_cache: dict[int, list[tuple[date, float]]] = {}
    bench_cache: dict[date, float] = dict(bench_series)

    history: dict[int, list[tuple[date, float]]] = {}
    for call, company, result, _ in calls:
        history.setdefault(company.id, []).append((call.earnings_date, result.overall_score))

    events = []
    for call, company, result, transcript in calls:
        if company.id not in price_cache:
            price_cache[company.id] = _series(session, company.id)
        series = price_cache[company.id]
        if not series:
            continue
        idx = _base_index(series, call.earnings_date)
        if idx is None or idx + window >= len(series):
            continue
        base_day, base_close = series[idx]
        end_day, end_close = series[idx + window]
        if base_close == 0:
            continue
        ret = (end_close / base_close - 1.0) * 100.0

        bench_ret = None
        if bench_cache:
            b_idx = _base_index(bench_series, base_day)
            e_idx = _base_index(bench_series, end_day)
            if b_idx is not None and e_idx is not None and bench_series[b_idx][1]:
                bench_ret = (bench_series[e_idx][1] / bench_series[b_idx][1] - 1.0) * 100.0

        previous = [s for d, s in history.get(company.id, []) if d < call.earnings_date]
        delta = result.overall_score - previous[-1] if previous else None

        events.append(
            {
                "call_id": call.id,
                "transcript_id": transcript.id,
                "ticker": company.ticker,
                "company": company.company_name,
                "date": call.earnings_date.isoformat(),
                "score": result.overall_score,
                "management_score": result.management_score,
                "delta": round(delta, 4) if delta is not None else None,
                "return_pct": round(ret, 4),
                "benchmark_return": round(bench_ret, 4) if bench_ret is not None else None,
            }
        )

    groups: dict[str, dict] = {}
    definitions = [
        ("positive", "Positive sentiment (score ≥ +0.20)", lambda e: e["score"] >= 0.2),
        ("neutral", "Neutral sentiment (−0.20 to +0.20)", lambda e: -0.2 < e["score"] < 0.2),
        ("negative", "Negative sentiment (score ≤ −0.20)", lambda e: e["score"] <= -0.2),
        ("improving", "Improving sentiment (Δ ≥ +0.15)", lambda e: e["delta"] is not None and e["delta"] >= 0.15),
        ("deteriorating", "Deteriorating sentiment (Δ ≤ −0.15)", lambda e: e["delta"] is not None and e["delta"] <= -0.15),
        ("mgmt_positive", "Management positive (≥ +0.20)", lambda e: (e["management_score"] or 0) >= 0.2),
        ("mgmt_negative", "Management negative (≤ −0.20)", lambda e: (e["management_score"] or 0) <= -0.2),
    ]
    for key, label, predicate in definitions:
        subset = [e for e in events if predicate(e)]
        if not subset:
            continue
        returns = [e["return_pct"] for e in subset]
        benchmarks = [e["benchmark_return"] for e in subset if e["benchmark_return"] is not None]
        groups[key] = {
            "label": label,
            "sufficient_data": len(subset) >= min_samples,
            **_stats(returns, benchmarks, cost_bps),
        }

    scores = [e["score"] for e in events]
    returns = [e["return_pct"] for e in events]
    correlation = _pearson(scores, returns)

    return {
        "params": {
            "window_trading_days": window,
            "min_samples": min_samples,
            "transaction_cost_bps": cost_bps,
            "benchmark": BENCHMARK_SYMBOL,
            "universe": "all analyzed earnings calls with price history",
        },
        "events": events,
        "groups": groups,
        "correlation": correlation,
        "sample_size": len(events),
        "note": (
            "Historical association only. Returns are simple close-to-close changes net of round-trip costs. "
            "This is not a trading recommendation and does not control for all confounding factors."
        ),
    }
