"""HTTP-level tests: real routing, validation and database, with every external provider replaced by a fake."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app
from app.routers import news

init_db()
client = TestClient(app)  # not used as a context manager, so startup (seeding, background loops) never runs


def test_tests_use_a_throwaway_database():
    from app.db import engine
    assert "earnings.db" not in str(engine.url)


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


@pytest.mark.parametrize("path", ["/api/portfolios", "/api/portfolios/summary", "/api/personal/summary", "/api/personal/budget"])
def test_removed_portfolio_and_personal_finance_endpoints_are_gone(path):
    assert client.get(path).status_code == 404


def test_alert_rules_validate_and_round_trip():
    assert client.post("/api/alerts", json={"rule_type": "portfolio_move", "threshold": 2, "params": {}}).status_code == 422
    assert client.post("/api/alerts", json={"rule_type": "price_above", "ticker": "AAPL", "params": {}}).status_code == 422  # no threshold
    r = client.post("/api/alerts", json={"rule_type": "price_above", "ticker": "aapl", "threshold": 250, "params": {}, "email": False, "active": True})
    assert r.status_code == 200, r.text
    rule = r.json()
    assert rule["ticker"] == "AAPL"
    assert any(a["id"] == rule["id"] for a in client.get("/api/alerts").json()["rules"])
    assert client.delete(f"/api/alerts/{rule['id']}").status_code == 200
    assert client.delete(f"/api/alerts/{rule['id']}").status_code == 404


def test_paper_trading_controls_and_guards():
    acct = client.get("/api/paper-trading/account").json()
    assert acct["cash"] == acct["starting_balance"] and acct["open_positions"] == 0
    assert client.post("/api/paper-trading/cycle").status_code == 409            # agent stopped
    assert client.post("/api/paper-trading/pause").status_code == 409            # cannot pause a stopped agent
    assert client.post("/api/paper-trading/start").status_code == 200
    assert client.post("/api/paper-trading/reset", json={"confirm": "RESET"}).status_code == 409  # must stop first
    assert client.post("/api/paper-trading/emergency-stop").status_code == 200
    assert client.get("/api/paper-trading/account").json()["agent"]["state"] == "STOPPED"
    assert client.post("/api/paper-trading/reset", json={"confirm": "reset"}).status_code == 422
    r = client.post("/api/paper-trading/reset", json={"confirm": "RESET"})
    assert r.status_code == 200 and r.json()["archived_account_id"] == acct["id"]


def test_paper_trading_settings_reject_out_of_range_values():
    ranges = client.get("/api/paper-trading/settings").json()["ranges"]
    key, bounds = next(iter(ranges.items()))
    assert client.post("/api/paper-trading/settings", json={key: bounds["max"] * 10 + 1}).status_code == 422
    assert client.post("/api/paper-trading/settings", json={"not_a_setting": 1}).status_code == 422
    ok = client.post("/api/paper-trading/settings", json={key: bounds["min"]})
    assert ok.status_code == 200 and ok.json()["settings"][key] == bounds["min"]


def test_paper_agents_are_created_and_isolated():
    assert client.post("/api/paper-trading/agents", json={"name": "", "profile": "aggressive"}).status_code == 422
    assert client.post("/api/paper-trading/agents", json={"name": "x", "profile": "yolo"}).status_code == 422
    assert client.post("/api/paper-trading/agents", json={"name": "x", "starting_balance": 10}).status_code == 422
    r = client.post("/api/paper-trading/agents", json={"name": "Risky", "profile": "aggressive", "starting_balance": 25000})
    assert r.status_code == 200
    aid = r.json()["id"]
    base = f"/api/paper-trading/a/{aid}"
    acct = client.get(f"{base}/account").json()
    assert acct["starting_balance"] == 25000 and acct["agent"]["profile"] == "aggressive" and acct["agent"]["state"] == "STOPPED"
    one = client.get("/api/paper-trading/account").json()
    assert one["id"] != acct["id"] and client.get(f"/api/paper-trading/account?account_id={acct['id']}").status_code == 404
    st = client.get(f"{base}/settings").json()
    assert st["profile"] == "aggressive" and "long_threshold" in st["settings"] and st["fixed"]["selling_options"] is False
    assert client.post(f"{base}/settings", json={"short_threshold": 0.45, "long_threshold": 0.44}).status_code == 422
    assert client.post(f"{base}/start").status_code == 200
    assert client.get(f"{base}/account").json()["agent"]["state"] == "RUNNING"
    assert client.post(f"{base}/stop").status_code == 200
    ids = [a["id"] for a in client.get("/api/paper-trading/agents").json()["agents"]]
    assert 1 in ids and aid in ids
    assert client.get("/api/paper-trading/a/999/account").status_code == 404
    q = client.get(f"{base}/quant").json()
    assert q["profile"] == "aggressive" and "training" in q and q["live"]["predictions"] == 0 and not q["live"]["blocked"]
    cmp = client.get("/api/paper-trading/compare").json()["agents"]
    assert {1, aid} <= {a["id"] for a in cmp} and all("curve" in a and "max_drawdown" in a for a in cmp)


# ---- stock search on Future Earnings (Finnhub and Gemini faked)

@pytest.fixture()
def fake_finnhub(monkeypatch):
    calls = []
    soon, later = (date.today() + timedelta(days=20)).isoformat(), (date.today() + timedelta(days=110)).isoformat()

    async def finnhub(client, path, params):
        calls.append(path)
        if path == "/search":
            return {"result": [{"symbol": "NKE", "description": "NIKE INC", "type": "Common Stock"},
                               {"symbol": "NKE.MX", "description": "NIKE INC", "type": "Common Stock"},
                               {"symbol": "NKEW", "description": "NIKE WARRANT", "type": "Warrant"}]}
        if path == "/calendar/earnings":
            return {"earningsCalendar": [{"symbol": "NKE", "date": later}, {"symbol": "NKE", "date": soon, "hour": "amc"}]}
        raise AssertionError(path)

    async def screen_market_caps(client, session, tickers, floor=0):
        known = {"NKE": {"status": "accepted", "company": "Nike Inc", "market_cap": 4.7e10, "reason": "ok"}}
        return {t: known.get(t, {"status": "unverified", "company": t, "market_cap": 0, "reason": "no profile"}) for t in tickers}, 1

    async def build_preview(client, item, screen, old):
        calls.append("gemini")
        return {"ticker": "NKE", "company": screen["company"], "earnings_date": item["date"], "last_refreshed": news.datetime.now(news.timezone.utc).isoformat()}

    monkeypatch.setattr(news, "FINNHUB_API_KEY", "test-key")
    monkeypatch.setattr(news, "finnhub", finnhub)
    monkeypatch.setattr(news, "screen_market_caps", screen_market_caps)
    monkeypatch.setattr(news, "build_preview", build_preview)
    monkeypatch.setattr(news, "_search_cache", {})
    return calls, soon


def test_symbol_search_keeps_only_us_listed_stock_types(fake_finnhub):
    r = client.get("/api/news/symbols", params={"q": "nike"})
    assert r.json()["results"] == [{"symbol": "NKE", "name": "NIKE INC", "type": "Common Stock"}]


def test_analyze_uses_earliest_report_and_caches(fake_finnhub):
    calls, soon = fake_finnhub
    first = client.post("/api/news/analyze/nke").json()
    assert first["earnings_date"] == soon and first["next_report_found"] and not first["cached"]
    assert client.post("/api/news/analyze/NKE").json()["cached"] is True
    assert calls.count("gemini") == 1
    assert client.post("/api/news/analyze/NKE", params={"refresh": True}).json()["cached"] is False
    assert calls.count("gemini") == 2


def test_analyze_rejects_bad_and_unknown_tickers(fake_finnhub):
    assert client.post("/api/news/analyze/not a ticker!").status_code in (404, 422)
    assert client.post("/api/news/analyze/ZZZZQ").status_code == 404


def test_analyze_needs_a_finnhub_key(fake_finnhub, monkeypatch):
    monkeypatch.setattr(news, "FINNHUB_API_KEY", "")
    assert client.post("/api/news/analyze/NKE").status_code == 503
