"""Alerts, daily briefings, the AI earnings report, and the background automation loop."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import smtplib
import threading
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import providers as P
from ..db import SessionLocal, get_db
from ..fin_models import AlertRule, DailyBriefing, NewsArticle, WatchlistEntry, utcnow
from ..models import Notification
from ..pipeline import get_local_user
from . import news as earnings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["alerts and briefings"])

SMTP = {k: os.getenv(k, "") for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "ALERT_EMAIL_TO", "ALERT_EMAIL_FROM")}
BRIEFING_HOUR_UTC = int(os.getenv("ECI_BRIEFING_HOUR_UTC", "12"))
AUTOMATION_ENABLED = os.getenv("ECI_AUTOMATION", "1") != "0"
ALERT_INTERVAL = timedelta(minutes=int(os.getenv("ECI_ALERT_INTERVAL_MINUTES", "30")))
automation_state = {"enabled": AUTOMATION_ENABLED, "last_alert_check": None, "last_briefing": None, "last_error": None}

RULE_TYPES = {
    "price_above": "Price rises above threshold", "price_below": "Price falls below threshold",
    "daily_move": "Daily move of at least threshold %", "watchlist_move": "Any watchlist stock moves at least threshold % (params.watchlist_id)",
    "earnings_upcoming": "Company reports within threshold days", "earnings_surprise": "EPS surprise of at least threshold % (absolute)",
    "news": "New articles mention the company", "pe_above": "P/E (TTM) rises above threshold", "pe_below": "P/E (TTM) falls below threshold",
    "portfolio_move": "Portfolio value moves at least threshold % in a day (params.portfolio_id, or all)",
    "economic_release": "New observation for a FRED series (params.series_id)",
}
NEEDS_TICKER = {"price_above", "price_below", "daily_move", "earnings_upcoming", "earnings_surprise", "news", "pe_above", "pe_below"}
COOLDOWN = timedelta(hours=20)


def email_configured() -> bool:
    return bool(SMTP["SMTP_HOST"] and SMTP["ALERT_EMAIL_TO"])


def send_email(subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, SMTP["ALERT_EMAIL_FROM"] or SMTP["SMTP_USER"] or SMTP["ALERT_EMAIL_TO"], SMTP["ALERT_EMAIL_TO"]
    msg.set_content(body)
    with smtplib.SMTP(SMTP["SMTP_HOST"], int(SMTP["SMTP_PORT"] or 587), timeout=20) as server:
        server.starttls()
        if SMTP["SMTP_USER"]:
            server.login(SMTP["SMTP_USER"], SMTP["SMTP_PASSWORD"])
        server.send_message(msg)


class RuleBody(BaseModel):
    rule_type: str
    ticker: str | None = None
    threshold: float | None = None
    params: dict = {}
    email: bool = False
    active: bool = True


def rule_out(r: AlertRule) -> dict:
    return {"id": r.id, "rule_type": r.rule_type, "description": RULE_TYPES.get(r.rule_type, r.rule_type), "ticker": r.ticker,
            "threshold": r.threshold, "params": json.loads(r.params_json or "{}"), "active": r.active, "email": r.email,
            "last_triggered_at": r.last_triggered_at.isoformat() + "Z" if r.last_triggered_at else None}


def check_rule_body(body: RuleBody) -> dict:
    if body.rule_type not in RULE_TYPES:
        raise HTTPException(422, f"rule_type must be one of {sorted(RULE_TYPES)}")
    ticker = None
    if body.rule_type in NEEDS_TICKER:
        try:
            ticker = P.clean_ticker(body.ticker or "")
        except ValueError as exc:
            raise HTTPException(422, str(exc))
    if body.rule_type not in ("news", "economic_release") and body.threshold is None:
        raise HTTPException(422, "This alert needs a threshold")
    if body.rule_type == "economic_release" and not str(body.params.get("series_id") or "").strip():
        raise HTTPException(422, "Give params.series_id, e.g. CPIAUCSL")
    if body.email and not email_configured():
        raise HTTPException(422, "Email is not configured: set SMTP_HOST and ALERT_EMAIL_TO in backend/.env")
    return {"rule_type": body.rule_type, "ticker": ticker, "threshold": body.threshold, "params_json": json.dumps(body.params),
            "email": body.email, "active": body.active}


@router.get("/alerts")
def list_alerts(session: Session = Depends(get_db)):
    return {"rules": [rule_out(r) for r in session.scalars(select(AlertRule).order_by(AlertRule.created_at.desc())).all()],
            "types": RULE_TYPES, "email_configured": email_configured(), "automation": automation_state,
            "check_interval_minutes": ALERT_INTERVAL.total_seconds() / 60}


@router.post("/alerts")
def create_alert(body: RuleBody, session: Session = Depends(get_db)):
    r = AlertRule(**check_rule_body(body))
    session.add(r)
    session.commit()
    return rule_out(r)


@router.put("/alerts/{rid}")
def update_alert(rid: int, body: RuleBody, session: Session = Depends(get_db)):
    r = session.get(AlertRule, rid)
    if r is None:
        raise HTTPException(404, "Alert not found")
    for k, v in check_rule_body(body).items():
        setattr(r, k, v)
    session.commit()
    return rule_out(r)


@router.delete("/alerts/{rid}")
def delete_alert(rid: int, session: Session = Depends(get_db)):
    r = session.get(AlertRule, rid)
    if r is None:
        raise HTTPException(404, "Alert not found")
    session.delete(r)
    session.commit()
    return {"deleted": rid}


def evaluate(session: Session, r: AlertRule) -> str | None:
    """Return an alert message if the rule fires now, else None. Updates the rule's state."""
    state = json.loads(r.last_state_json or "{}")
    params = json.loads(r.params_json or "{}")
    cooling = r.last_triggered_at is not None and utcnow() - r.last_triggered_at < COOLDOWN
    t, th = r.ticker, r.threshold
    msg = None
    if r.rule_type in ("price_above", "price_below", "daily_move"):
        q = P.market.get_quote(t)
        if q.get("price") is None:
            return None
        if r.rule_type == "price_above" and q["price"] > th:
            msg = f"{t} is at {q['price']:.2f}, above your {th:g} alert."
        elif r.rule_type == "price_below" and q["price"] < th:
            msg = f"{t} is at {q['price']:.2f}, below your {th:g} alert."
        elif r.rule_type == "daily_move" and q.get("change_pct") is not None and abs(q["change_pct"]) * 100 >= th:
            msg = f"{t} moved {q['change_pct'] * 100:+.2f}% today (alert at {th:g}%)."
        return None if cooling else msg
    if r.rule_type == "watchlist_move":
        stmt = select(WatchlistEntry.ticker)
        if params.get("watchlist_id"):
            stmt = stmt.where(WatchlistEntry.watchlist_id == int(params["watchlist_id"]))
        movers = []
        for ticker in dict.fromkeys(session.scalars(stmt).all()):
            q = P.market.get_quote(ticker)
            if q.get("change_pct") is not None and abs(q["change_pct"]) * 100 >= th:
                movers.append(f"{ticker} {q['change_pct'] * 100:+.2f}%")
        return None if cooling or not movers else f"Watchlist movers of at least {th:g}%: " + ", ".join(movers)
    if r.rule_type == "earnings_upcoming":
        rows = P.market.get_earnings_calendar(date.today(), date.today() + timedelta(days=int(th)), t)
        if rows:
            day = rows[0]["date"]
            if state.get("notified_for") != day:
                state["notified_for"] = day
                msg = f"{t} is scheduled to report on {day} ({rows[0].get('hour') or 'time not given'})."
    elif r.rule_type == "earnings_surprise":
        hist = P.market.get_earnings(t)
        if hist and hist[0].get("surprisePercent") is not None and state.get("period") != hist[0].get("period"):
            state["period"] = hist[0]["period"]
            if abs(hist[0]["surprisePercent"]) >= th:
                msg = f"{t} reported EPS {hist[0]['actual']} vs {hist[0]['estimate']} consensus for {hist[0]['period']} ({hist[0]['surprisePercent']:+.1f}% surprise)."
    elif r.rule_type == "news":
        items = P.news_source.get_company_news(t, 2)
        latest = max((a.get("datetime") or 0 for a in items), default=0)
        since = state.get("last_ts")
        fresh = [a for a in items if since is not None and (a.get("datetime") or 0) > since]
        state["last_ts"] = max(latest, since or 0)
        if fresh:
            top = max(fresh, key=lambda a: a.get("datetime") or 0)
            msg = f"{len(fresh)} new article(s) on {t}. Latest: {top.get('source')}: {top.get('headline')}"
    elif r.rule_type in ("pe_above", "pe_below"):
        pe = P.market.get_metrics(t).get("peTTM")
        if pe is not None and not cooling and ((r.rule_type == "pe_above" and pe > th) or (r.rule_type == "pe_below" and pe < th)):
            msg = f"{t} P/E (TTM) is {pe:.1f}, {'above' if r.rule_type == 'pe_above' else 'below'} your {th:g} alert."
    elif r.rule_type == "portfolio_move":
        from .portfolio import portfolios_summary, snapshot, _portfolio
        if params.get("portfolio_id"):
            s = snapshot(session, _portfolio(session, int(params["portfolio_id"])))["summary"]
            change = s["day_change_pct"]
        else:
            s = portfolios_summary(session)
            change = s["day_change"] / (s["total_value"] - s["day_change"]) if s["day_change"] is not None and s["total_value"] - s["day_change"] else None
        if change is not None and abs(change) * 100 >= th and not cooling:
            msg = f"Portfolio value moved {change * 100:+.2f}% today (alert at {th:g}%)."
    elif r.rule_type == "economic_release":
        latest = P.economy.get_indicator(str(params["series_id"]).upper())
        if state.get("date") and state["date"] != latest["date"]:
            msg = f"New {latest['series_id']} observation for {latest['date']}: {latest['value']} (previous {latest['previous_value']})."
        state["date"] = latest["date"]
    r.last_state_json = json.dumps(state)
    return msg


def run_alert_check(session: Session) -> dict:
    user = get_local_user(session)
    fired, errors = [], []
    for r in session.scalars(select(AlertRule).where(AlertRule.active.is_(True))).all():
        try:
            msg = evaluate(session, r)
        except Exception as exc:
            errors.append(f"#{r.id} {r.rule_type} {r.ticker or ''}: {exc}")
            continue
        if msg:
            r.last_triggered_at = utcnow()
            session.add(Notification(user_id=user.id, notification_type=f"alert:{r.rule_type}", severity="warning" if "move" in r.rule_type else "info",
                                     message=msg, link="/alerts"))
            fired.append({"rule_id": r.id, "message": msg})
            if r.email and email_configured():
                try:
                    send_email(f"Finance Intelligence alert: {r.ticker or r.rule_type}", msg)
                except Exception as exc:
                    errors.append(f"#{r.id} email failed: {exc}")
        session.commit()
    automation_state["last_alert_check"] = datetime.now(timezone.utc).isoformat()
    return {"fired": fired, "errors": errors, "checked_at": automation_state["last_alert_check"]}


@router.post("/alerts/check")
def check_now(session: Session = Depends(get_db)):
    return run_alert_check(session)


# ------------------------------------------------------------------ briefings

def build_briefing(session: Session) -> dict:
    from .macro import snapshot as macro_snapshot
    from .markets import INDICES, YIELDS
    from .portfolio import portfolios_summary
    from .research import store_articles
    sections, errors = {}, []

    def safe(name, fn):
        try:
            sections[name] = fn()
        except Exception as exc:
            errors.append(f"{name}: {exc}")
            sections[name] = None

    def market():
        quotes = P.market.get_quotes([s for s, _ in INDICES + YIELDS])
        return [{**quotes[s], "label": label} for s, label in INDICES + YIELDS]
    safe("market", market)

    def headlines():
        store_articles(session, P.news_source.get_market_news("general"), "general")
        rows = session.scalars(select(NewsArticle).where(NewsArticle.published_at >= utcnow() - timedelta(days=1))
                               .order_by(NewsArticle.published_at.desc()).limit(10)).all()
        return [{"headline": a.headline, "source": a.source, "url": a.url, "published_at": a.published_at.isoformat() + "Z"} for a in rows]
    safe("headlines", headlines)
    tickers = list(dict.fromkeys(session.scalars(select(WatchlistEntry.ticker)).all()))

    def watchlist():
        quotes = P.market.get_quotes(tickers)
        rows = [q for q in quotes.values() if q.get("change_pct") is not None]
        return sorted(rows, key=lambda q: -abs(q["change_pct"]))
    safe("watchlist", watchlist)

    def earnings_section():
        recent = [earnings.unpack(r) for r in session.scalars(select(earnings.EarningsNewsEvent).where(
            earnings.EarningsNewsEvent.earnings_date >= date.today() - timedelta(days=6))).all()]
        upcoming = [earnings.unpack(r) for r in session.scalars(select(earnings.UpcomingEarningsEvent).where(
            earnings.UpcomingEarningsEvent.earnings_date > date.today())).all()]
        cal = P.market.get_earnings_calendar(date.today(), date.today() + timedelta(days=7)) if P.FINNHUB_API_KEY else []
        mine = [c for c in cal if c.get("symbol") in set(tickers)]
        return {"recent": [{k: e.get(k) for k in ("ticker", "company", "earnings_date", "expectations", "price_reaction")} for e in recent],
                "upcoming_megacap": [{k: e.get(k) for k in ("ticker", "company", "earnings_date", "eps_estimate", "revenue_estimate")} for e in upcoming],
                "upcoming_watchlist": [{k: c.get(k) for k in ("symbol", "date", "hour", "epsEstimate", "revenueEstimate")} for c in mine]}
    safe("earnings", earnings_section)

    def developments():
        out = []
        for t in tickers[:8]:
            for a in sorted(P.news_source.get_company_news(t, 2), key=lambda a: -(a.get("datetime") or 0))[:2]:
                out.append({"ticker": t, "headline": a.get("headline"), "source": a.get("source"), "url": a.get("url"),
                            "published_at": datetime.fromtimestamp(a.get("datetime") or 0, tz=timezone.utc).isoformat()})
        return out
    safe("developments", developments)

    def macro():
        snap = macro_snapshot(compact=True)
        cutoff = (date.today() - timedelta(days=45)).isoformat()
        return {"recent_releases": [i for i in snap["indicators"] if i["date"] >= cutoff and i["frequency"] != "daily"],
                "rates": [i for i in snap["indicators"] if i["frequency"] == "daily"], "yield_curve": snap["yield_curve"]}
    safe("macro", macro)
    safe("portfolio", lambda: portfolios_summary(session))

    def upcoming_events():
        from .macro import calendar
        cal = calendar(7)
        return {"economic_releases": [r for r in cal["releases"] if r["key"]] if cal["available"] else [],
                "economic_calendar_note": None if cal["available"] else cal["reason"]}
    safe("upcoming", upcoming_events)
    return {"sections": sections, "errors": errors, "generated_at": datetime.now(timezone.utc).isoformat()}


BRIEFING_PROMPT = """Write a concise morning briefing from the JSON data below (market data, headlines, watchlist, earnings,
macro, the user's portfolio). Use only figures present in the data; attribute news to its outlet; no predictions or advice.
Return JSON {"summary": str (3-5 sentences), "highlights": [str] (max 6), "watch_today": [str] (max 4)}."""


async def generate_briefing(session: Session, trigger: str = "manual", with_ai: bool = True) -> DailyBriefing:
    from ..ai import ask_json
    content = await asyncio.to_thread(build_briefing, session)
    if with_ai and earnings.GEMINI_API_KEY:
        try:
            ai, model = await ask_json(BRIEFING_PROMPT + "\n\n" + json.dumps(content["sections"], default=str)[:60000])
            content["ai_summary"] = {**ai, "model": model, "label": "AI-generated from the data in this briefing"}
        except Exception as exc:
            content["errors"].append(f"AI summary: {exc}")
    row = DailyBriefing(briefing_date=date.today(), trigger=trigger, content_json=json.dumps(content, default=str))
    session.add(row)
    session.commit()
    automation_state["last_briefing"] = datetime.now(timezone.utc).isoformat()
    return row


def briefing_out(b: DailyBriefing) -> dict:
    return {"id": b.id, "briefing_date": b.briefing_date.isoformat(), "trigger": b.trigger, "created_at": b.created_at.isoformat() + "Z",
            **json.loads(b.content_json)}


@router.post("/briefings/generate")
async def generate(with_ai: bool = True, session: Session = Depends(get_db)):
    return briefing_out(await generate_briefing(session, "manual", with_ai))


@router.get("/briefings")
def list_briefings(session: Session = Depends(get_db)):
    rows = session.scalars(select(DailyBriefing).order_by(DailyBriefing.created_at.desc()).limit(60)).all()
    return {"briefings": [{"id": b.id, "briefing_date": b.briefing_date.isoformat(), "trigger": b.trigger, "created_at": b.created_at.isoformat() + "Z"} for b in rows],
            "schedule": {"enabled": AUTOMATION_ENABLED, "hour_utc": BRIEFING_HOUR_UTC}}


@router.get("/briefings/latest")
def latest_briefing(session: Session = Depends(get_db)):
    b = session.scalar(select(DailyBriefing).order_by(DailyBriefing.created_at.desc()))
    return briefing_out(b) if b else None


@router.get("/briefings/{bid}")
def get_briefing(bid: int, session: Session = Depends(get_db)):
    b = session.get(DailyBriefing, bid)
    if b is None:
        raise HTTPException(404, "Briefing not found")
    return briefing_out(b)


# ------------------------------------------------------------------ AI earnings report

class ReportBody(BaseModel):
    ticker: str
    earnings_date: date


EARNINGS_REPORT_PROMPT = """Write a structured earnings report from the data below. Separate three kinds of content:
"reported" (figures the company reported, from the data), "estimates" (analyst consensus figures, from the data), and
"interpretation" (your analysis). Never invent estimates or guidance figures; if guidance is not in the data, say it was not available.
Return JSON with keys executive_summary, eps_performance, revenue_performance, guidance_analysis, vs_expectations,
business_developments, news_sentiment, positive_factors, negative_factors, historical_comparison. Each value is an object
{"reported": [str], "estimates": [str], "interpretation": str}."""


@router.post("/earnings/report")
async def earnings_report(body: ReportBody, session: Session = Depends(get_db)):
    from ..ai import AINotConfigured, ask_json
    from .markets import earnings_history
    ticker = P.clean_ticker(body.ticker) if P.TICKER_RE.match(body.ticker or "") else None
    row = session.scalar(select(earnings.EarningsNewsEvent).where(earnings.EarningsNewsEvent.ticker == ticker,
                                                                  earnings.EarningsNewsEvent.earnings_date == body.earnings_date)) if ticker else None
    if row is None:
        raise HTTPException(404, "Earnings event not found")
    event = earnings.unpack(row)
    try:
        history = await asyncio.to_thread(earnings_history, ticker)
    except P.ProviderError:
        history = None
    context = {
        "company": event.get("company"), "ticker": ticker, "report_date": event.get("earnings_date"), "timing": event.get("announcement_hour"),
        "reported": {"eps": event.get("eps_actual"), "revenue": event.get("revenue_actual")},
        "consensus_estimates": {"eps": event.get("eps_estimate"), "revenue": event.get("revenue_estimate")},
        "price_reaction": event.get("price_reaction"), "prior_quarters": (history or {}).get("quarters"),
        "news_synthesis_ai": event.get("synthesis"),
        "articles": [{"source": a.get("source"), "headline": a.get("headline"), "analysis": a.get("analysis")} for a in event.get("articles", [])[:8]],
    }
    try:
        result, model = await ask_json(EARNINGS_REPORT_PROMPT + "\n\nDATA:\n" + json.dumps(context, default=str)[:60000])
    except AINotConfigured as exc:
        raise HTTPException(503, str(exc))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    event["ai_report"] = {**result, "model": model, "generated_at": datetime.now(timezone.utc).isoformat()}
    row.payload_json = json.dumps(event, ensure_ascii=False)
    session.commit()
    return event["ai_report"]


# ------------------------------------------------------------------ background loop

async def automation_loop() -> None:
    """Every ALERT_INTERVAL: evaluate alerts; once a day after BRIEFING_HOUR_UTC: scheduled briefing; keep the screener fresh."""
    if not AUTOMATION_ENABLED:
        return
    await asyncio.sleep(60)
    while True:
        try:
            with SessionLocal() as session:
                await asyncio.to_thread(run_alert_check, session)
                now = datetime.now(timezone.utc)
                done_today = session.scalar(select(DailyBriefing.id).where(DailyBriefing.briefing_date == now.date(), DailyBriefing.trigger == "scheduled"))
                if now.hour >= BRIEFING_HOUR_UTC and not done_today:
                    await generate_briefing(session, "scheduled")
            if P.FINNHUB_API_KEY:
                from .markets import run_screener_refresh
                threading.Thread(target=run_screener_refresh, daemon=True).start()
        except Exception as exc:
            log.exception("Automation cycle failed")
            automation_state["last_error"] = str(exc)
        await asyncio.sleep(ALERT_INTERVAL.total_seconds())
