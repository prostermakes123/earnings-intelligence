"""Several agents, the aggressive options agent and the quant model. Synthetic data only: no network, no real orders."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest

from app.paper_trading import aggressive as ag
from app.paper_trading import config as cfg
from app.paper_trading import market_scanner as ms
from app.paper_trading import order_executor as ox
from app.paper_trading import portfolio_manager as pm
from app.paper_trading import scheduler
from app.paper_trading.models import PaperOrder, PaperTrade
from app.quant import altdata, features, model, options
from tests.test_paper_trading import NOW, TODAY, FakeData, quote, session, synthetic_bars  # noqa: F401  (fixture)

S = dict(cfg.AGGRESSIVE_DEFAULTS)
OCC = "AAA270115C00100000"


def opt_quote(bid=2.0, ask=2.2, minutes_old=1, volume=500, oi=1000, **kw):
    return {**quote((bid + ask) / 2, minutes_old=minutes_old), "bid": bid, "ask": ask, "volume": volume, "open_interest": oi,
            "symbol": OCC, "strike": 100.0, "expiry": "2027-01-15", **kw}


def aggressive_agent(session):
    cfg.agent_row(session, 1)
    row = cfg.create_agent(session, "Risky", "aggressive")
    return row.id, pm.ensure_account(session, row.id)


def buy_option(session, acct, contracts=2, q=None, bracket=None):
    q = q or opt_quote()
    o = ox.submit(session, acct, key=f"o:{contracts}", ticker=OCC, side="BUY", order_type="limit", quantity=contracts * 100, session_date=TODAY,
                  now=NOW, strategy="directional", limit=q["ask"],
                  bracket=bracket or {"asset_type": "option", "underlying": "AAA", "right": "call", "strike": 100.0, "expiry": "2027-01-15",
                                      "stop": 1.1, "take_profit": 4.4, "sector": "Technology", "name": "AAA 100 call"})
    return o, ag.execute_option(session, acct, o, q, S, NOW, TODAY, True)


# ------------------------------------------------------------------ several agents

def test_agents_have_separate_accounts_settings_and_state(session):
    a1 = pm.ensure_account(session)
    aid, a2 = aggressive_agent(session)
    assert aid == 2 and a2.id != a1.id and a2.agent_id == 2
    assert pm.active_account(session).id == a1.id and pm.active_account(session, 2).id == a2.id
    assert cfg.load(session, 2)["long_threshold"] == S["long_threshold"] and "long_threshold" not in cfg.load(session, 1)
    scheduler.start(session, 2)
    assert cfg.agent_row(session, 2).state == "RUNNING" and cfg.agent_row(session, 1).state == "STOPPED"
    scheduler.stop(session, 2)
    new, old = pm.reset_account(session, NOW, 2)
    assert old.id == a2.id and new.agent_id == 2 and pm.active_account(session).id == a1.id  # agent #1 untouched
    with pytest.raises(cfg.UnknownAgent):
        cfg.agent_row(session, 99)


def test_aggressive_settings_validation(session):
    aid, _ = aggressive_agent(session)
    with pytest.raises(ValueError):
        cfg.save(session, {"short_threshold": 0.5, "long_threshold": 0.5}, aid)
    with pytest.raises(ValueError):
        cfg.save(session, {"selling_options": True}, aid)  # fixed: no option selling
    with pytest.raises(ValueError):
        cfg.save(session, {"risk_per_trade_pct": 0.5}, aid)  # outside its range
    assert cfg.save(session, {"risk_per_trade_pct": 0.05}, aid)["risk_per_trade_pct"] == 0.05
    with pytest.raises(ValueError):
        cfg.create_agent(session, "x", "yolo")


# ------------------------------------------------------------------ option fills and accounting

def test_option_fill_buys_at_ask_sells_at_bid():
    b = ag.simulate_option_fill(side="BUY", order_type="limit", units=300, quote=opt_quote(), settings=S, limit=2.2)
    assert b["filled"] and b["price"] == 2.2 and b["quantity"] == 300 and b["fees"] == round(3 * S["commission_per_contract"], 2)
    assert not ag.simulate_option_fill(side="BUY", order_type="limit", units=100, quote=opt_quote(ask=2.5), settings=S, limit=2.2)["filled"]
    s = ag.simulate_option_fill(side="SELL", order_type="market", units=200, quote=opt_quote(), settings=S)
    assert s["filled"] and s["price"] == 2.0
    assert not ag.simulate_option_fill(side="SELL", order_type="market", units=100, quote=opt_quote(bid=0.0), settings=S)["filled"]
    assert not ag.simulate_option_fill(side="SELL", order_type="stop", units=100, quote=opt_quote(), settings=S, stop=1.5)["filled"]
    assert ag.simulate_option_fill(side="SELL", order_type="stop", units=100, quote=opt_quote(bid=1.4, ask=1.6), settings=S, stop=1.5)["filled"]


def test_option_position_accounting_and_protective_orders(session):
    _, acct = aggressive_agent(session)
    o, status = buy_option(session, acct, contracts=2)
    assert status == "FILLED"
    pos = pm.positions(session, acct)[0]
    assert pos.asset_type == "option" and pos.underlying == "AAA" and pos.option_right == "call" and pos.expiry == date(2027, 1, 15)
    assert pos.quantity == 200 and float(pos.cost_basis) == pytest.approx(2.2 * 200 + 2 * S["commission_per_contract"])
    assert float(acct.cash) == pytest.approx(100_000 - 440 - 1.3)
    kinds = {x.order_type for x in ox.open_orders(session, acct, OCC, "SELL")}
    assert kinds == {"stop", "take_profit"}  # premium stop-loss and take-profit
    stop = next(x for x in ox.open_orders(session, acct, OCC, "SELL") if x.order_type == "stop")
    assert ag.execute_option(session, acct, stop, opt_quote(bid=1.0, ask=1.2), S, NOW, TODAY, True) == "FILLED"
    assert not pm.positions(session, acct)
    t = session.query(PaperTrade).filter_by(account_id=acct.id, side="SELL").one()
    assert float(t.realized_pl) == pytest.approx(200 * 1.0 - 1.3 - (440 + 1.3), abs=0.01)
    assert pm.reconcile(session, acct)["ok"]


def test_stale_or_one_sided_option_quote_never_fills(session):
    _, acct = aggressive_agent(session)
    o = ox.submit(session, acct, key="stale", ticker=OCC, side="BUY", order_type="limit", quantity=100, session_date=TODAY, now=NOW, limit=2.2,
                  bracket={"asset_type": "option", "underlying": "AAA", "right": "call", "strike": 100.0, "expiry": "2027-01-15"})
    assert ag.execute_option(session, acct, o, opt_quote(minutes_old=90), S, NOW, TODAY, True).startswith("not executed: Stale")
    assert ag.execute_option(session, acct, o, {"error": "No two-sided quote"}, S, NOW, TODAY, True).startswith("not executed")
    assert ag.execute_option(session, acct, o, opt_quote(), S, NOW, TODAY, False) == "market closed"
    assert not pm.positions(session, acct)


@pytest.mark.parametrize("close,expected", [(112.0, 12.0), (95.0, 0.0)])
def test_expired_option_settles_at_intrinsic_value(session, close, expected):
    _, acct = aggressive_agent(session)
    buy_option(session, acct, contracts=1, bracket={"asset_type": "option", "underlying": "AAA", "right": "call", "strike": 100.0,
                                                   "expiry": "2026-12-18", "sector": "Technology"})
    bars = synthetic_bars(n=30, end=date(2026, 12, 18))
    bars[-1] = {**bars[-1], "close": close, "adj_close": close}
    assert ag.settle_expired(session, acct, FakeData({}, {"AAA": bars}), TODAY, NOW) == 1
    assert not pm.positions(session, acct)
    t = session.query(PaperTrade).filter_by(account_id=acct.id, side="SELL").one()
    assert float(t.price) == expected and float(t.gross_value) == pytest.approx(expected * 100)
    assert all(o.status != "PENDING" for o in session.query(PaperOrder).filter_by(account_id=acct.id).all())
    assert pm.reconcile(session, acct)["ok"]


# ------------------------------------------------------------------ risk

def risk(**over):
    leg = {"symbol": OCC, "kind": "option", "quote": opt_quote()}
    kw = dict(s=S, equity=100_000.0, cash=100_000.0, positions=[], pending=[], underlying="AAA", legs=[leg], cost=2_000.0, agent_state="RUNNING",
              emergency=False, entries_blocked=False, market={"trading_window": True, "reason": "open"}, calendar={"agrees": True, "detail": ""},
              orders_today=0, needs_model=True, model_validated=True, veto=[], crosscheck=None, blocked=set(), now=NOW, today=TODAY)
    kw.update(over)
    r = ag.evaluate(**kw)
    return r, {c["check"].split(":")[0] for c in r["checks"] if not c["passed"]}


def test_aggressive_risk_checks():
    assert risk()[0]["approved"]
    assert risk(model_validated=False)[1] == {"model_validated"}
    assert risk(model_validated=False, needs_model=False)[0]["approved"]  # straddles do not need the model
    assert "cash_buffer" in risk(cash=10_500.0)[1]
    assert "max_options_premium" in risk(positions=[{"underlying": "BBB", "kind": "option", "cost": 39_000.0, "value": 30_000.0}])[1]
    assert "max_position_size" in risk(cost=9_000.0)[1]
    assert "no_duplicate" in risk(positions=[{"underlying": "AAA", "kind": "stock", "cost": 1.0, "value": 1.0}])[1]
    assert "daily_order_limit" in risk(orders_today=S["max_orders_per_day"])[1]
    assert {"price_data", "liquidity"} <= risk(legs=[{"symbol": OCC, "kind": "option", "quote": opt_quote(minutes_old=120)}])[1]
    assert "liquidity" in risk(legs=[{"symbol": OCC, "kind": "option", "quote": opt_quote(bid=1.0, ask=2.0)}])[1]  # 67% spread
    assert "filing_veto" in risk(veto=["delisting notice"])[1]
    assert "second_source_price" in risk(crosscheck={"ok": False, "detail": "5% apart"})[1]
    assert "agent_state" in risk(agent_state="PAUSED")[1]
    assert "calendar_cross_check" in risk(calendar={"agrees": False, "detail": "disagree"})[1]
    assert "blocked_ticker" in risk(blocked={"AAA"})[1]
    assert ag.budget(S, 100_000, 100_000, 0, 1.5) == pytest.approx(4_500)
    assert ag.budget(S, 100_000, 11_000, 0, 1.0) == pytest.approx(1_000)  # never into the 10% cash buffer


def test_exposure_volatility_and_live_checks():
    calls = [{"underlying": t, "kind": "option", "cost": 100.0, "value": 100.0, "direction": "up", "sector": "Health"} for t in "BCDEF"]
    assert "max_same_direction" in risk(positions=calls, direction="up")[1]          # 5 names already bet up
    assert risk(positions=calls, direction="down")[0]["approved"]                     # a put is still allowed
    assert risk(positions=calls, direction="neutral")[0]["approved"]                  # and so is a straddle
    straddle = [{"underlying": "B", "kind": "option", "cost": 1.0, "value": 1.0, "direction": d, "sector": "Health"} for d in ("up", "down")]
    assert ag._exposure(straddle, [])["B"]["direction"] == "neutral"
    tech = [{"underlying": "T", "kind": "option", "cost": 1.0, "value": 29_000.0, "direction": "up", "sector": "Technology"}]
    s = {**S, "max_invested_pct": 0.95, "max_options_premium_pct": 0.9}
    assert "max_sector_exposure" in risk(s=s, positions=tech, sector="Technology", direction="down")[1]
    assert risk(s=s, positions=tech, sector="Energy", direction="down")[0]["approved"]
    assert "option_price_vs_volatility" in risk(vol={"iv": 0.60, "rv": 0.30})[1]   # 2x realized: too expensive
    assert risk(vol={"iv": 0.40, "rv": 0.30})[0]["approved"]
    assert risk(vol={"iv": None, "rv": 0.30})[0]["approved"]                        # unknown IV: skipped, and logged
    assert "model_live" in risk(live={"blocked": True, "reason": "live AUC low"})[1]
    assert risk(live={"blocked": True}, needs_model=False)[0]["approved"]           # straddles and drift do not need the model


def test_live_tracking_records_once_resolves_and_blocks(session):
    from app.quant import tracking
    days = [date(2026, 10, 1) + timedelta(days=i) for i in range(60)]
    iso = [d.isoformat() for d in days]
    rng = np.random.default_rng(1)
    frames, s = {}, {**S, "live_min_days": 20}
    for k in range(12):
        t = f"T{k}"
        frames[t] = {"dates": iso, "close": 100 * np.cumprod(1 + rng.normal(0, 0.01, len(days)))}
    for i, d in enumerate(days[:40]):  # forecasts that are always wrong: high when the stock then falls
        sig = {}
        for t, fr in frames.items():
            up = fr["close"][i + 5] > fr["close"][i]
            sig[t] = {"p_model": 0.3 if up else 0.7, "p_market": 0.5, "p_selection": 0.5, "as_of": iso[i]}
        assert tracking.record(session, sig, "x") == 12
        assert tracking.record(session, sig, "x") == 0  # once per stock per day
    assert tracking.resolve(session, frames, days[-1]) == 40 * 12
    st = tracking.stats(session, s)
    assert st["days"] == 40 and st["auc"] == 0.0 and st["blocked"] and "paused" in st["reason"]
    assert not tracking.stats(session, {**s, "live_min_days": 50})["blocked"]  # too early to judge
    assert not tracking.stats(session, {**s, "live_check": False})["blocked"]


def test_agent_locks_are_independent():
    a, b = scheduler.lock_for(1), scheduler.lock_for(2)
    assert a is scheduler.lock_for(1) and a is not b
    with a:
        assert not b.locked()


def test_combined_probability_is_bounded():
    p = ag.combined_probability(0.6, S, {"score": 1.0}, {"buyers": ["a", "b", "c"], "sellers": []}, {"adding": list("abcdef"), "cutting": []})
    assert p["news"] == S["news_weight"] and p["congress"] == 2 * S["congress_weight"] and p["smart_money"] == 3 * S["smart_money_weight"]
    assert p["final"] == round(0.6 + S["news_weight"] + 2 * S["congress_weight"] + 3 * S["smart_money_weight"], 4)
    assert ag.combined_probability(0.99, S, {"score": 1}, None, None)["final"] == 0.99


# ------------------------------------------------------------------ features and the model

def test_features_have_no_lookahead():
    bars = synthetic_bars(n=400, drift=0.001)
    rng = np.random.default_rng(1)
    for b in bars:
        b["close"] = b["adj_close"] = b["close"] * (1 + rng.normal(0, 0.01))
        b["high"], b["low"], b["open"] = b["close"] * 1.01, b["close"] * 0.99, b["close"] * (1 + rng.normal(0, 0.003))
    ev = [date.fromisoformat(bars[300]["date"])]
    fund = [{"end": "2026-06-30", "filed": bars[320]["date"], "revenue_yoy": 12.0, "eps_yoy": 5.0, "operating_margin": 30.0}]
    full = features.frame(bars, bars, None, ev, fund)
    for k in (250, 300, 301, 320, 321, 399):
        part = features.frame(bars[:k + 1], bars[:k + 1], None, ev, fund)
        np.testing.assert_allclose(part["X"][-1], full["X"][k], equal_nan=True, err_msg=f"row {k}")
    col = features.FEATURES.index
    assert np.isnan(full["X"][300][col("earnings_reaction")]) and np.isfinite(full["X"][301][col("earnings_reaction")])
    assert full["X"][300][col("days_since_earnings")] == 0
    assert np.isnan(full["X"][320][col("revenue_yoy")]) and full["X"][321][col("revenue_yoy")] == 12.0  # filed strictly before
    assert np.isnan(full["fwd"][-1]) and full["fwd"][0] == pytest.approx(full["close"][5] / full["close"][0] - 1)


def _synthetic_ds(signal: float, n_dates=900, n_names=40, seed=0):
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n_dates * n_names, len(features.FEATURES)))
    di = np.repeat(np.arange(n_dates), n_names)
    fwd = signal * X[:, 0] * 0.01 + rng.normal(0, 0.02, size=len(X))
    return {"X": X, "fwd": fwd, "y": (fwd > 0).astype(int), "date_idx": di, "dates": [f"d{i:04d}" for i in range(n_dates)],
            "tickers": np.tile(np.arange(n_names), n_dates), **model.relative(fwd, di)}


def test_walk_forward_gate_accepts_signal_and_rejects_noise():
    for signal, expect in ((1.0, True), (0.0, False)):
        folds = model.walk_forward(_synthetic_ds(signal), folds=6, test_days=60)
        summ = model.summarize(folds)
        assert model.gate(summ)["validated"] is expect, (signal, summ)
        assert all(f["train_until"] < f["test_from"] for f in folds)


def test_relative_label_is_demeaned_per_date():
    fwd, di = np.array([0.01, 0.03, 0.05, -0.02, 0.0, 0.02]), np.array([0, 0, 0, 1, 1, 1])
    r = model.relative(fwd, di)
    np.testing.assert_allclose(r["fwd_rel"], [-0.02, 0.0, 0.02, -0.02, 0.0, 0.02], atol=1e-12)
    assert list(r["y_rel"]) == [0, 0, 1, 0, 0, 1]


def test_full_aggressive_cycle_buys_a_call_on_a_strong_signal(session, monkeypatch):
    aid, acct = aggressive_agent(session)
    scheduler.start(session, aid)

    class Up:
        def predict_proba(self, X):
            return np.column_stack([np.full(len(X), 0.3), np.full(len(X), 0.7)])

    monkeypatch.setattr(model, "load", lambda: {"market": Up(), "selection": Up(), "features": features.FEATURES, "validated": True,
                                                "trained_at": "2026-12-20T00:00:00Z"})
    for name, value in (("earnings_dates", []), ("fundamentals_history", []), ("screen_metrics", {})):
        monkeypatch.setattr(altdata, name, lambda *a, v=value, **k: v)
    monkeypatch.setattr(altdata, "congress_trades", lambda now: {"by_ticker": {}})
    monkeypatch.setattr(altdata, "smart_money", lambda: {"by_ticker": {}})
    monkeypatch.setattr(altdata, "news_signal", lambda t, now: {"score": 0.0, "veto": [], "top": []})
    monkeypatch.setattr(altdata, "second_source_price", lambda t: None)
    monkeypatch.setattr(altdata, "calendar_check", lambda now, o: {"agrees": True, "detail": "ok"})
    monkeypatch.setattr(ag, "universe", lambda s, settings: ["AAA"])
    monkeypatch.setattr(ag, "upcoming_earnings", lambda *a: {})
    c = {**opt_quote(), "spot": 100.0, "underlying": "AAA"}
    monkeypatch.setattr(options, "pick_contract", lambda *a, **k: (c, ""))
    monkeypatch.setattr(options, "quote", lambda sym: opt_quote())
    data = FakeData({}, {"AAA": synthetic_bars(drift=0.002)})
    out = ag.run_cycle(session, data, NOW, "RUNNING", False, agent_id=aid)
    assert out["orders"] == 1, out
    pos = pm.positions(session, acct)[0]
    assert pos.ticker == OCC and pos.strategy == "directional" and pos.asset_type == "option"
    contracts = int(pos.quantity) // 100
    eq = 100_000
    assert contracts == int(min(eq * S["risk_per_trade_pct"] * 1.5, eq * S["max_position_pct"]) // (2.2 * 100 + S["commission_per_contract"]))
    assert out["orders"] == 1 and ag.last_scan[aid]["signals"][0]["p"] == 0.9  # blend of 0.7 and 0.7: 0.7 + 0.2
    assert pm.reconcile(session, acct)["ok"]
    assert not pm.positions(session, pm.ensure_account(session, 1))  # agent #1 untouched
    # a second cycle does not double up on the same name
    assert ag.run_cycle(session, data, NOW + timedelta(minutes=10), "RUNNING", False, agent_id=aid)["orders"] == 0
