"""Paper trading agent tests. Everything runs on a temporary SQLite database with explicitly synthetic market data;
no network, no AI, no real orders."""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import fin_models, models  # noqa: F401  (register tables)
from app.db import Base
from app.paper_trading import ai_analyst, engine, market_scanner as ms, order_executor as ox, portfolio_manager as pm, scheduler
from app.paper_trading.config import DEFAULTS, agent_row, load, save
from app.paper_trading.models import (PaperAccount, PaperOrder, PaperPosition, PaperRiskEvent, PaperTrade, PaperTradeDecision)
from app.paper_trading.risk_manager import evaluate_entry
from app.paper_trading.signal_generator import STRATEGIES, compute, rsi, sma

NOW = datetime(2026, 12, 21, 15, 0)        # Monday 10:00 New York: regular session, inside the entry window
TODAY = date(2026, 12, 21)
SETTINGS = dict(DEFAULTS)


@pytest.fixture()
def session(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'paper.db'}")
    Base.metadata.create_all(eng)
    maker = sessionmaker(bind=eng, expire_on_commit=False)
    s = maker()
    s.maker = maker  # for "restart" tests
    yield s
    s.close()
    eng.dispose()


def quote(price, now=NOW, minutes_old=1, **kw):
    return {"price": price, "as_of": (now - timedelta(minutes=minutes_old)).isoformat() + "+00:00", "volume": 1e6, **kw}


LIQ = {"avg_volume": 5_000_000, "avg_dollar_volume": 5e8, "volatility": 0.02}


def buy(s, acct, ticker="AAA", qty=100, price=100.0, key=None, bracket=None):
    o = ox.submit(s, acct, key=key or f"t:{ticker}:{qty}:{price}", ticker=ticker, side="BUY", order_type="market", quantity=qty,
                  session_date=TODAY, now=NOW, strategy="momentum", bracket=bracket or {})
    status = ox.execute(s, acct, o, quote(price), LIQ, SETTINGS, NOW, TODAY, True, ticker, "Technology")
    return o, status


def sell(s, acct, ticker="AAA", qty=100, price=110.0, key=None):
    o = ox.submit(s, acct, key=key or f"s:{ticker}:{qty}:{price}", ticker=ticker, side="SELL", order_type="market", quantity=qty,
                  session_date=TODAY, now=NOW, strategy="momentum")
    return o, ox.execute(s, acct, o, quote(price), LIQ, SETTINGS, NOW, TODAY, True)


# ------------------------------------------------------------------ 1-2 account

def test_initial_account_has_100k(session):
    acct = pm.ensure_account(session)
    assert acct.starting_balance == Decimal("100000") and acct.cash == Decimal("100000") and acct.status == "active"
    assert pm.positions(session, acct) == []


def test_account_persists_across_restart(session):
    acct = pm.ensure_account(session)
    buy(session, acct, qty=10)
    cash, acct_id = acct.cash, acct.id
    session.close()
    fresh = session.maker()  # new session = backend restart
    again = pm.ensure_account(fresh)
    assert again.id == acct_id and again.cash == cash and fresh.query(PaperAccount).count() == 1
    fresh.close()


# ------------------------------------------------------------------ 3-7 accounting

def test_buy_books_position_cash_and_trade(session):
    acct = pm.ensure_account(session)
    o, status = buy(session, acct, qty=100, price=100.0)
    assert status == "FILLED"
    t = session.scalar(select(PaperTrade))
    pos = session.scalar(select(PaperPosition))
    assert t.price > Decimal("100")  # simulated fill pays spread + slippage, never the bare quote
    assert acct.cash == Decimal("100000") - t.gross_value - t.fees
    assert pos.quantity == 100 and pos.cost_basis == t.gross_value + t.fees
    assert t.slippage_cost == pm.money((t.price - Decimal("100")) * 100)


def test_sell_realized_pl_and_reconciliation(session):
    acct = pm.ensure_account(session)
    buy(session, acct, qty=100, price=100.0)
    b = session.scalar(select(PaperTrade).where(PaperTrade.side == "BUY"))
    _, status = sell(session, acct, qty=40, price=110.0)
    assert status == "FILLED"
    s = session.scalar(select(PaperTrade).where(PaperTrade.side == "SELL"))
    expected = pm.money((s.gross_value - s.fees) - pm.money(b.gross_value * 40 / 100))
    assert s.realized_pl == expected and acct.realized_pl == expected
    pos = session.scalar(select(PaperPosition))
    assert pos.quantity == 60
    rec = pm.reconcile(session, acct)
    assert rec["ok"], rec
    sell(session, acct, qty=60, price=90.0, key="close")
    assert session.scalar(select(PaperPosition)) is None
    assert pm.reconcile(session, acct)["ok"]


def test_unrealized_pl(session):
    acct = pm.ensure_account(session)
    buy(session, acct, qty=100, price=100.0)
    pos = session.scalar(select(PaperPosition))
    pos.last_price = Decimal("120")
    session.commit()
    v = pm.valuation(session, acct)
    assert v["unrealized_pl"] == Decimal("12000.0000") - pos.cost_basis
    assert v["equity"] == acct.cash + Decimal("12000.0000")


def test_insufficient_cash_rejects_order(session):
    acct = pm.ensure_account(session)
    o, status = buy(session, acct, qty=2000, price=100.0)  # $200,000 > $100,000 (liquidity cap allows the size)
    assert status == "rejected"
    session.refresh(o)
    assert o.status == "REJECTED" and "cash" in o.reject_reason
    assert acct.cash == Decimal("100000") and session.query(PaperTrade).count() == 0


# ------------------------------------------------------------------ 9-12 risk

def risk_kwargs(**over):
    base = dict(settings=SETTINGS, equity=100_000.0, cash=100_000.0, positions=[], pending_buys=[], ticker="AAA", sector="Technology",
                price=100.0, atr=2.0, avg_volume=5e6, avg_dollar_volume=5e8, quote_problem=None, agent_state="RUNNING", emergency=False,
                entries_blocked=False, market={"trading_window": True, "reason": "open"}, regime_state="risk_on",
                ai={"valid": True, "verdict": "support", "confidence": 0.8}, open_order_tickers=set())
    return {**base, **over}


def test_max_position_size_enforced():
    r = evaluate_entry(**risk_kwargs())
    # risk budget: $1,000 / (2 x ATR $2) = 250 shares = $25,000 -> capped at 10% of equity = 100 shares
    assert r["approved"] and r["sizing"]["quantity"] == 100 and r["sizing"]["binding_constraint"] == "max_position_size"


def test_sector_exposure_limit():
    held = [{"ticker": "BBB", "sector": "Technology", "value": 24_900.0}]
    r = evaluate_entry(**risk_kwargs(positions=held, cash=75_100.0))
    assert not r["approved"]
    assert "maximum sector exposure" in r["reason"]


def test_duplicate_order_prevented(session):
    acct = pm.ensure_account(session)
    kw = dict(key="dup", ticker="AAA", side="BUY", order_type="market", quantity=1, session_date=TODAY, now=NOW)
    assert ox.submit(session, acct, **kw) is not None
    assert ox.submit(session, acct, **kw) is None
    assert session.query(PaperOrder).count() == 1
    r = evaluate_entry(**risk_kwargs(open_order_tickers={"AAA"}))
    assert not r["approved"] and "already open" in r["reason"]


def test_daily_loss_limit_blocks_entries(session):
    acct = pm.ensure_account(session)
    buy(session, acct, qty=500, price=100.0)
    pm.snapshot(session, acct, NOW - timedelta(days=3), TODAY - timedelta(days=3))  # previous session close at ~100k
    session.commit()
    data = FakeData({"AAA": 88.0})  # 500 x -$12 = -$6,000 (-6%)
    engine.run_monitor(session, data, NOW, "RUNNING", False, SETTINGS)
    session.refresh(acct)
    assert acct.entries_blocked_date == TODAY
    assert session.query(PaperRiskEvent).filter(PaperRiskEvent.kind == "daily_loss_limit").count() == 1
    assert not evaluate_entry(**risk_kwargs(entries_blocked=True))["approved"]


# ------------------------------------------------------------------ 13-14 protective orders

def test_stop_loss_executes(session):
    acct = pm.ensure_account(session)
    buy(session, acct, qty=100, price=100.0, bracket={"stop": 95.0, "take_profit": 110.0})
    orders = {o.order_type: o for o in ox.open_orders(session, acct)}
    assert set(orders) == {"stop", "take_profit"}
    engine.run_monitor(session, FakeData({"AAA": 94.0}), NOW + timedelta(minutes=5), "RUNNING", False, SETTINGS)
    assert session.scalar(select(PaperPosition)) is None
    t = session.scalar(select(PaperTrade).where(PaperTrade.side == "SELL"))
    assert t.order_type == "stop" and t.price < Decimal("94") and t.realized_pl < 0  # gap below the stop fills below it
    session.refresh(orders["take_profit"])
    assert orders["take_profit"].status == "CANCELLED"


def test_take_profit_executes(session):
    acct = pm.ensure_account(session)
    buy(session, acct, qty=100, price=100.0, bracket={"stop": 95.0, "take_profit": 110.0})
    engine.run_monitor(session, FakeData({"AAA": 111.0}), NOW + timedelta(minutes=5), "PAUSED", False, SETTINGS)  # exits work while paused
    t = session.scalar(select(PaperTrade).where(PaperTrade.side == "SELL"))
    assert t.order_type == "take_profit" and t.price >= Decimal("110") and t.realized_pl > 0
    assert session.scalar(select(PaperPosition)) is None


# ------------------------------------------------------------------ 15-18 history and control

def test_trade_history_persists_and_survives_reset(session):
    acct = pm.ensure_account(session)
    buy(session, acct, qty=10)
    sell(session, acct, qty=10)
    ids = [t.id for t in session.scalars(select(PaperTrade)).all()]
    scheduler.stop(session)
    new, old = pm.reset_account(session, NOW)
    assert old.status == "archived" and new.id != old.id and new.cash == Decimal("100000")
    assert [t.id for t in session.scalars(select(PaperTrade).where(PaperTrade.account_id == old.id)).all()] == ids
    assert pm.reconcile(session, old)["ok"]


def test_pause_and_resume(session):
    with pytest.raises(ValueError):
        scheduler.pause(session)
    assert scheduler.start(session)["state"] == "RUNNING"
    assert scheduler.pause(session)["state"] == "PAUSED"
    assert not evaluate_entry(**risk_kwargs(agent_state="PAUSED"))["approved"]
    assert scheduler.resume(session)["state"] == "RUNNING"


def test_emergency_stop_cancels_orders_and_blocks_execution(session):
    scheduler.start(session)
    acct = pm.ensure_account(session)
    buy(session, acct, qty=100, price=100.0, bracket={"stop": 95.0, "take_profit": 110.0})
    pending = ox.submit(session, acct, key="pending", ticker="BBB", side="BUY", order_type="limit", quantity=10, session_date=TODAY, now=NOW, limit=1.0)
    st = scheduler.emergency_stop(session)
    assert st["state"] == "STOPPED" and st["emergency_stop"]
    assert ox.open_orders(session, acct) == []
    session.refresh(pending)
    assert pending.status == "CANCELLED"
    trades = session.query(PaperTrade).count()
    engine.run_monitor(session, FakeData({"AAA": 80.0}), NOW, "STOPPED", True, SETTINGS)
    assert session.query(PaperTrade).count() == trades
    with pytest.raises(ValueError):
        scheduler.resume(session)  # only an explicit start clears an emergency stop
    assert scheduler.start(session)["emergency_stop"] is False


def test_reset_archives_instead_of_deleting(session):
    acct = pm.ensure_account(session)
    buy(session, acct, qty=10)
    new, old = pm.reset_account(session, NOW)
    assert session.get(PaperAccount, old.id).status == "archived"
    assert session.query(PaperPosition).filter(PaperPosition.account_id == old.id).count() == 1  # frozen, not deleted
    assert pm.active_account(session).id == new.id


# ------------------------------------------------------------------ 19-20 data and AI failures

def test_market_data_unavailable_or_stale(session):
    acct = pm.ensure_account(session)
    o = ox.submit(session, acct, key="x", ticker="AAA", side="BUY", order_type="market", quantity=1, session_date=TODAY, now=NOW)
    assert ox.execute(session, acct, o, {"error": "provider down"}, LIQ, SETTINGS, NOW, TODAY, True).startswith("not executed")
    assert ox.execute(session, acct, o, quote(100, minutes_old=90), LIQ, SETTINGS, NOW, TODAY, True).startswith("not executed: Stale")
    assert ox.execute(session, acct, o, quote(100), LIQ, SETTINGS, NOW, TODAY, False) == "market closed"
    assert session.query(PaperTrade).count() == 0
    r = evaluate_entry(**risk_kwargs(quote_problem="Price unavailable", price=None))
    assert not r["approved"]


def test_ai_invalid_or_unavailable_blocks_entry():
    assert not ai_analyst.validate({"verdict": "strong buy", "confidence": 2})["valid"]
    assert not ai_analyst.validate("not json")["valid"]
    good = ai_analyst.validate({"verdict": "support", "confidence": 0.7, "summary": "s", "news_assessment": "n", "key_risks": [], "catalysts": [], "facts_used": []})
    assert good["valid"]
    for ai in (None, {"valid": False, "error": "GEMINI_API_KEY is not set"}, {**good, "verdict": "neutral"}, {**good, "confidence": 0.3}):
        r = evaluate_entry(**risk_kwargs(ai=ai))
        assert not r["approved"] and any(c["check"] == "ai_review" and not c["passed"] for c in r["checks"])


def test_ai_review_tries_light_model_first_then_falls_back(monkeypatch):
    from app.routers import news
    tried = []

    async def gemini(client, prompt, model):
        tried.append(model)
        if model == news.GEMINI_ARTICLE_MODEL:
            raise RuntimeError("429 quota")
        return {"verdict": "support", "confidence": 0.7, "summary": "s", "news_assessment": "n", "key_risks": [], "catalysts": [], "facts_used": []}

    monkeypatch.setattr(news, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(news, "gemini", gemini)
    monkeypatch.setattr(news, "gemini_paused", lambda model: False)
    monkeypatch.setattr(ai_analyst, "PAPER_AI_MODEL", "")
    out = ai_analyst.review({"ticker": "TEST"})
    assert tried[0] == news.GEMINI_ARTICLE_MODEL and tried[1] == news.GEMINI_MODEL
    assert out["valid"] and out["model"] == news.GEMINI_MODEL

# ------------------------------------------------------------------ deterministic simulations (synthetic data)

def synthetic_bars(n=320, start=100.0, drift=0.0, end=date(2026, 12, 18), volume=5e6):
    days, d = [], end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    days.reverse()
    out, p = [], start
    for i, day in enumerate(days):
        p = start * (1 + drift) ** i * (1 + 0.004 * math.sin(i / 3))
        out.append({"date": day.isoformat(), "open": p, "high": p * 1.01, "low": p * 0.99, "close": p, "adj_close": p, "volume": volume})
    return out


class FakeData:
    """Explicitly synthetic market data."""
    def __init__(self, prices: dict, bars: dict | None = None, now: datetime = NOW):
        self.prices, self.bars, self.now = prices, bars or {}, now

    def get_quote(self, t):
        if t == "^VIX":
            return quote(15.0, self.now)
        if t in self.prices:
            return quote(self.prices[t], self.now)
        if t in self.bars:
            return quote(self.bars[t][-1]["close"] * 1.002, self.now)
        raise RuntimeError(f"no data for {t}")

    def get_bars(self, t, period="2y"):
        if t in self.bars:
            return self.bars[t]
        if t in ("SPY", "^GSPC", "^IXIC"):
            return synthetic_bars(drift=0.0005)
        if t in self.prices:
            return synthetic_bars(start=self.prices[t])
        raise RuntimeError(f"no data for {t}")

    def get_earnings(self, t):
        return []

    def get_company_news(self, t, days=3):
        return []

    def get_profile(self, t):
        return {"finnhubIndustry": "Technology", "name": f"{t} Inc"}


def cycle_setup(session, monkeypatch):
    monkeypatch.setattr(ms, "universe", lambda s, settings: ["AAA", "BBB"])
    scheduler.start(session)
    return FakeData({}, {"AAA": synthetic_bars(drift=0.003), "BBB": synthetic_bars(drift=0.0)})


def test_full_cycle_places_and_fills_an_order(session, monkeypatch):
    data = cycle_setup(session, monkeypatch)
    calls = []

    def fake_ai(ctx):
        calls.append(ctx["ticker"])
        return ai_analyst.validate({"verdict": "support", "confidence": 0.8, "summary": "Synthetic test review.", "news_assessment": "no relevant news supplied",
                                    "key_risks": [], "catalysts": [], "facts_used": ["relative strength"]})
    summary = engine.run_cycle(session, data, NOW, "RUNNING", False, fake_ai)
    assert summary["orders"] == 1 and summary["reconciled"]
    assert calls == ["AAA"]
    pos = session.scalar(select(PaperPosition))
    assert pos.ticker == "AAA" and pos.stop_price < pos.avg_price < pos.take_profit_price
    d = session.scalar(select(PaperTradeDecision).where(PaperTradeDecision.action == "BUY"))
    assert d.outcome == "submitted" and json.loads(d.ai_json)["verdict"] == "support" and d.exit_conditions
    assert all(c["passed"] for c in json.loads(d.risk_json))
    acct = pm.active_account(session)
    assert float(pos.quantity * pos.avg_price) <= 0.10 * 100_000 + 1  # position size limit
    assert pm.reconcile(session, acct)["ok"]
    # second cycle in the same session must not re-buy AAA (held + idempotency key)
    engine.run_cycle(session, data, NOW + timedelta(minutes=5), "RUNNING", False, fake_ai)
    assert session.query(PaperTrade).filter(PaperTrade.side == "BUY").count() == 1


def test_full_cycle_rejects_when_ai_fails(session, monkeypatch):
    data = cycle_setup(session, monkeypatch)
    summary = engine.run_cycle(session, data, NOW, "RUNNING", False, lambda ctx: {"valid": False, "error": "AI request failed: timeout"})
    assert summary["orders"] == 0 and session.query(PaperOrder).count() == 0
    d = session.scalar(select(PaperTradeDecision).where(PaperTradeDecision.action == "BUY"))
    assert d.outcome == "rejected" and "AI review unavailable" in d.rejection_reason


def test_cycle_outside_market_hours_places_nothing(session, monkeypatch):
    data = cycle_setup(session, monkeypatch)
    saturday = datetime(2026, 12, 19, 15, 0)
    data.now = saturday
    summary = engine.run_cycle(session, data, saturday, "RUNNING", False, lambda ctx: pytest.fail("AI must not be called"))
    assert summary["orders"] == 0 and session.query(PaperOrder).count() == 0


def test_market_calendar():
    assert ms.market_status(NOW, SETTINGS)["trading_window"]
    assert not ms.market_status(datetime(2026, 12, 25, 15, 0))["open"]          # Christmas
    assert not ms.market_status(datetime(2026, 12, 19, 15, 0))["open"]          # Saturday
    assert not ms.market_status(datetime(2026, 12, 21, 14, 0))["open"]          # 09:00 New York
    assert ms.market_status(datetime(2026, 12, 21, 14, 35), SETTINGS)["open"] and not ms.market_status(datetime(2026, 12, 21, 14, 35), SETTINGS)["trading_window"]
    assert not ms.market_status(datetime(2026, 12, 24, 18, 30))["open"]         # 13:30 on an early-close day
    assert ms.market_status(datetime(2028, 3, 1, 15, 0))["open"]                # rule-based calendar: no year limit
    assert not ms.market_status(datetime(2028, 4, 14, 15, 0))["open"]           # Good Friday 2028


def test_indicators_hand_values():
    x = np.arange(1, 31, dtype=float)
    assert sma(x, 5)[4] == 3.0 and math.isnan(sma(x, 5)[3])
    assert rsi(x, 14)[-1] == 100.0
    bars = synthetic_bars(n=260, drift=0.001)
    ind = compute(bars)
    assert math.isclose(ind["sma20"][-1], np.mean([b["adj_close"] for b in bars[-20:]]))


def test_strategy_simulation_has_no_lookahead():
    settings = {**SETTINGS}
    bars = synthetic_bars(n=600, drift=0.002)
    key = "momentum"
    base = engine.simulate_strategy(bars, None, key, STRATEGIES[key].params, settings)
    assert base, "synthetic uptrend should produce momentum trades"
    cut = base[0]["exit_date"]
    altered = [dict(b) for b in bars]
    for b in altered:
        if b["date"] > cut:  # wreck the future after the first trade closed
            for k in ("open", "high", "low", "close", "adj_close"):
                b[k] *= 0.5
    again = engine.simulate_strategy(altered, None, key, STRATEGIES[key].params, settings)
    assert again[0] == base[0]


def test_settings_validation(session):
    with pytest.raises(ValueError):
        save(session, {"max_position_pct": 5})
    with pytest.raises(ValueError):
        save(session, {"margin": True})
    assert save(session, {"max_open_positions": 5})["max_open_positions"] == 5
    assert load(session)["max_open_positions"] == 5 and agent_row(session).state == "STOPPED"


# ------------------------------------------------------------------ daily summary

def test_daily_summary_sent_once_after_close(session):
    from app.models import Notification
    from app.paper_trading import daily_summary
    scheduler.start(session)
    acct = pm.ensure_account(session)
    buy(session, acct, qty=10, price=100.0)
    sell(session, acct, qty=10, price=110.0)
    assert daily_summary.send_if_due(session, datetime(2026, 12, 21, 20, 30), email=False) is None   # 15:30 ET: still open
    assert daily_summary.send_if_due(session, datetime(2026, 12, 21, 21, 5), email=False) is None    # 16:05 ET: too soon after close
    s = daily_summary.send_if_due(session, datetime(2026, 12, 21, 21, 20), email=False)             # 16:20 ET
    assert s and s["fills"] == 2 and "SELL 10 AAA" in s["text"] and "simulated" in s["text"]
    assert daily_summary.send_if_due(session, datetime(2026, 12, 21, 23, 0), email=False) is None    # never twice
    n = session.scalars(select(Notification)).all()
    assert len(n) == 1 and n[0].notification_type == "paper_daily_summary:2026-12-21" and n[0].link == "/paper/history"
    assert daily_summary.send_if_due(session, datetime(2026, 12, 19, 22, 0), email=False) is None    # Saturday: no session


def test_daily_summary_covers_every_agent(session):
    from app.models import Notification
    from app.paper_trading import config as cfg, daily_summary
    pm.ensure_account(session)                     # agent #1 idle: no summary
    row = cfg.create_agent(session, "Risky", "aggressive")
    scheduler.start(session, row.id)
    acct = pm.ensure_account(session, row.id)
    buy(session, acct, qty=5, price=100.0)
    s = daily_summary.send_if_due(session, datetime(2026, 12, 21, 21, 20), email=False)
    assert s and "Risky" in s["subject"] and s["fills"] == 1
    n = session.scalars(select(Notification)).all()
    assert [x.notification_type for x in n] == [f"paper_daily_summary:2026-12-21:a{row.id}"]
    assert daily_summary.send_if_due(session, datetime(2026, 12, 21, 22, 0), email=False) is None


def test_daily_summary_skipped_when_idle(session):
    from app.paper_trading import daily_summary
    pm.ensure_account(session)  # agent STOPPED, no fills
    assert daily_summary.send_if_due(session, datetime(2026, 12, 21, 21, 20), email=False) is None


def test_holiday_rules_match_published_nyse_calendars():
    d = date
    published = {  # NYSE holiday schedules (2025 excludes the unscheduled Jan 9 closure)
        2022: {d(2022, 1, 17), d(2022, 2, 21), d(2022, 4, 15), d(2022, 5, 30), d(2022, 6, 20), d(2022, 7, 4), d(2022, 9, 5),
               d(2022, 11, 24), d(2022, 12, 26)},  # Jan 1 on a Saturday: not observed
        2025: {d(2025, 1, 1), d(2025, 1, 20), d(2025, 2, 17), d(2025, 4, 18), d(2025, 5, 26), d(2025, 6, 19), d(2025, 7, 4),
               d(2025, 9, 1), d(2025, 11, 27), d(2025, 12, 25)},
        2026: {d(2026, 1, 1), d(2026, 1, 19), d(2026, 2, 16), d(2026, 4, 3), d(2026, 5, 25), d(2026, 6, 19), d(2026, 7, 3),
               d(2026, 9, 7), d(2026, 11, 26), d(2026, 12, 25)},
        2027: {d(2027, 1, 1), d(2027, 1, 18), d(2027, 2, 15), d(2027, 3, 26), d(2027, 5, 31), d(2027, 6, 18), d(2027, 7, 5),
               d(2027, 9, 6), d(2027, 11, 25), d(2027, 12, 24)},
    }
    for year, days in published.items():
        assert ms.holidays(year) == days, year
    assert ms.early_closes(2025) == {d(2025, 7, 3), d(2025, 11, 28), d(2025, 12, 24)}
    assert ms.early_closes(2026) == {d(2026, 11, 27), d(2026, 12, 24)}
    assert ms.early_closes(2027) == {d(2027, 11, 26)}
    assert ms.holidays(2028) >= {d(2028, 1, 17), d(2028, 4, 14), d(2028, 7, 4), d(2028, 12, 25)}
    assert all(h.weekday() < 5 and h.year == y for y in range(2022, 2101) for h in ms.holidays(y))
