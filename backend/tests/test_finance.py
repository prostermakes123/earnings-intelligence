"""Financial calculation tests with hand-computed expected values."""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import numpy as np
import pytest

from app.finance import portfolio as pf
from app.finance import quant, valuation


def tx(day, kind, ticker=None, quantity=None, price=None, amount=None, fees=0, id_=0):
    return {"trade_date": date(2026, 1, day), "kind": kind, "ticker": ticker, "quantity": quantity, "price": price,
            "amount": amount, "fees": fees, "id": id_}


# ---- portfolio accounting --------------------------------------------------------

def test_average_cost_realized_gain_and_split():
    ledger = pf.build_ledger([
        tx(1, "buy", "AAA", 10, 100), tx(2, "buy", "AAA", 10, 200),
        tx(3, "sell", "AAA", 5, 300, fees=10), tx(4, "split", "AAA", 2),
    ])
    pos = ledger.positions["AAA"]
    # avg 150; sell 5 -> proceeds 1500-10, cost removed 750 -> realized 740
    assert pos.realized == Decimal("740")
    assert pos.quantity == Decimal("30") and pos.cost == Decimal("2250")
    assert pos.avg_cost == Decimal("75")


def test_sell_more_than_held_is_rejected():
    with pytest.raises(ValueError):
        pf.build_ledger([tx(1, "buy", "AAA", 1, 10), tx(2, "sell", "AAA", 2, 10)])


def test_holdings_summary_without_cash_ledger():
    ledger = pf.build_ledger([tx(1, "buy", "AAA", 10, 100, fees=5), tx(2, "dividend", "AAA", amount=20)])
    out = pf.holdings(ledger, {"AAA": {"price": 110.0, "previous_close": 100.0}})
    s = out["summary"]
    assert s["total_value"] == 1100.0 and s["cash"] is None
    assert math.isclose(s["unrealized"], 95.0) and s["dividends"] == 20.0
    assert math.isclose(s["total_gain"], 115.0) and math.isclose(s["total_return_pct"], 115 / 1005)
    assert math.isclose(s["day_change"], 100.0)


def test_holdings_summary_with_cash_ledger():
    ledger = pf.build_ledger([tx(1, "deposit", amount=2000), tx(2, "buy", "AAA", 10, 100)])
    s = pf.holdings(ledger, {"AAA": {"price": 120.0, "previous_close": None}})["summary"]
    assert s["cash"] == 1000.0 and s["total_value"] == 2200.0
    assert s["total_gain"] == 200.0 and s["total_return_pct"] == 0.1 and s["day_change"] is None


def test_time_weighted_return_neutralizes_contributions():
    txs = [tx(1, "buy", "AAA", 1, 100), tx(3, "buy", "AAA", 1, 110)]
    closes = {"AAA": {"2026-01-01": 100, "2026-01-02": 110, "2026-01-03": 110, "2026-01-04": 121}}
    series = pf.valuation_series(txs, closes, sorted(closes["AAA"]))
    twr, curve = pf.time_weighted_return(series)
    assert math.isclose(twr, 0.21)  # +10%, 0%, +10%
    assert curve[0]["cumulative"] == 0.0


def test_xirr_matches_simple_annual_growth():
    flows = [(date(2025, 1, 1), -1000.0), (date(2026, 1, 1), 1100.0)]
    assert math.isclose(pf.xirr(flows), 0.1, rel_tol=1e-6)
    assert pf.xirr([(date(2025, 1, 1), 100.0)]) is None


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
