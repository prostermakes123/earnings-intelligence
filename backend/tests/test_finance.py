"""Financial calculation tests with hand-computed expected values."""
from __future__ import annotations

import math

import numpy as np
import pytest

from app.finance import quant, valuation


# ---- valuation ---------------------------------------------------------------------

BASE = {"revenue": 1000.0, "growth": 0.1, "operating_margin": 0.2, "tax_rate": 0.25, "da_pct": 0.05,
        "capex_pct": 0.05, "nwc_pct": 0.0, "wacc": 0.1, "terminal_growth": 0.02, "net_debt": 100.0, "shares": 10.0}


def test_dcf_matches_hand_calculation():
    r = valuation.dcf(BASE)
    revenues = [1000 * 1.1 ** t for t in range(1, 6)]
    fcfs = [rev * 0.2 * 0.75 for rev in revenues]  # D&A and capex cancel, no NWC
    pv = sum(f / 1.1 ** t for t, f in enumerate(fcfs, 1))
    tv = fcfs[-1] * 1.02 / 0.08
    ev = pv + tv / 1.1 ** 5
    assert math.isclose(r["enterprise_value"], ev)
    assert math.isclose(r["value_per_share"], (ev - 100) / 10)


def test_dcf_rejects_terminal_growth_at_or_above_wacc():
    with pytest.raises(ValueError):
        valuation.dcf({**BASE, "terminal_growth": 0.1})


def test_sensitivity_center_equals_base_case():
    grid = valuation.sensitivity(BASE)
    assert math.isclose(grid["value_per_share"][2][2], valuation.dcf(BASE)["value_per_share"])


def test_comparable_valuation_uses_median_multiples():
    peers = [{"pe": 10, "ev_ebitda": 8, "ev_revenue": 2}, {"pe": 20, "ev_ebitda": 12, "ev_revenue": 4}, {"pe": 30, "ev_ebitda": None, "ev_revenue": 3}]
    out = valuation.comparable_valuation({"net_income": 50, "ebitda": 100, "revenue": 400, "net_debt": 200, "shares": 10}, peers)
    assert out["pe"]["implied_price"] == 20 * 50 / 10
    assert out["ev_ebitda"]["implied_price"] == (10 * 100 - 200) / 10
    assert out["ev_revenue"]["implied_price"] == (3 * 400 - 200) / 10


# ---- quant ---------------------------------------------------------------------------

def test_black_scholes_reference_values():
    r = quant.black_scholes(100, 100, 1, 0.05, 0.2)
    assert math.isclose(r["call"]["price"], 10.4506, abs_tol=1e-4)
    assert math.isclose(r["put"]["price"], 5.5735, abs_tol=1e-4)
    assert abs(r["put_call_parity_gap"]) < 1e-9
    assert math.isclose(r["call"]["delta"], 0.6368, abs_tol=1e-4)


def test_backtest_has_no_lookahead():
    # Price jumps 10% on day 100. A strategy that "knows" would capture it; ours acts a day after the signal.
    prices = np.full(200, 100.0)
    prices[100:] = 110.0
    sig_prices = prices.copy()
    dates = [f"d{i:03d}" for i in range(200)]
    out = quant.backtest(dates, sig_prices, prices, "momentum", {"lookback": 1, "threshold": 0.05}, cost_bps=0, slippage_bps=0)
    assert out["full"]["strategy"]["cumulative_return"] == 0.0  # signal at day-100 close cannot earn day-100 jump
    hold = quant.backtest(dates, prices, prices, "buy_and_hold", {}, cost_bps=0, slippage_bps=0)
    assert math.isclose(hold["full"]["strategy"]["cumulative_return"], 0.1)


def test_backtest_charges_costs_on_turnover():
    prices = np.linspace(100, 120, 120)
    out = quant.backtest([str(i) for i in range(120)], prices, prices, "buy_and_hold", {}, cost_bps=10, slippage_bps=0)
    r0 = prices[1] / prices[0] - 1  # entry cost of 10 bps is charged once, on the first day
    expected = 1.2 * (1 + r0 - 0.001) / (1 + r0) - 1
    assert math.isclose(out["full"]["strategy"]["cumulative_return"], expected, rel_tol=1e-12)


def test_performance_metrics():
    r = np.array([0.01, -0.02, 0.03, -0.01])
    m = quant.performance(r)
    assert math.isclose(m["cumulative_return"], 1.01 * 0.98 * 1.03 * 0.99 - 1)
    assert math.isclose(m["max_drawdown"], -0.02)
    assert m["win_rate"] == 0.5


def test_capm_recovers_known_beta():
    rng = np.random.default_rng(3)
    market = rng.normal(0.0004, 0.01, 2000)
    rf = np.full(2000, 0.0001)
    asset = rf + 0.0002 + 1.5 * (market - rf) + rng.normal(0, 0.002, 2000)
    out = quant.capm(asset, market, rf)
    assert abs(out["beta"] - 1.5) < 0.02 and out["r_squared"] > 0.9


def test_gbm_monte_carlo_median_tracks_drift():
    out = quant.monte_carlo_gbm(100, 0.0, 0.2, 252, paths=4000)
    # median of GBM with mu=0 is exp(-sigma^2/2 * T) * S0
    assert abs(out["final_percentiles"]["p50"] - 100 * math.exp(-0.02)) < 1.5


def test_optimizer_weights_sum_to_one_and_prefer_low_variance():
    rng = np.random.default_rng(5)
    returns = np.column_stack([rng.normal(0.0003, 0.005, 1000), rng.normal(0.0003, 0.02, 1000)])
    out = quant.optimize_portfolio(returns, ["LOW", "HIGH"])
    w = out["min_variance"]["weights"]
    assert math.isclose(sum(w.values()), 1.0, abs_tol=1e-6) and w["LOW"] > 0.8
