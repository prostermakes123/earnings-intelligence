"""Alternative data through the trader-skill parsers (app/quant/skills), fetched with the app's cached, throttled clients.

  earnings_dates        SEC 8-K filings with item 2.02 (results of operations): the earnings release dates
  fundamentals_history  SEC XBRL quarterly figures as first filed (trader-analyst), so each value is dated when it became public
  news_signal           Finnhub + Yahoo headlines scored with the app's finance lexicon, and recent 8-K items (trader-news)
  congress_trades       House Periodic Transaction Reports of the last 45 days (trader-pelosi)
  smart_money           quarter-on-quarter 13F changes of the tracked funds (trader-copycat)
  second_source_price   Finnhub price to cross-check the Yahoo quote; calendar_check uses trader-alerts' NYSE calendar
  screen_company        a rule screen over the fundamentals (trader-screener)

Nothing here is generated: every value is parsed from a public filing or feed, and a source that fails returns
nothing rather than a guess.
"""
from __future__ import annotations

import io
import logging
import math
import os
import shutil
import subprocess
import tempfile
from datetime import date, datetime, timedelta, timezone

from .. import providers as P
from ..nlp.lexicon import score_text
from .skills import alerts, edgar13f, facts, news, ptr, screen

log = logging.getLogger("quant")
P._throttles.setdefault("house", P._Throttle(0.5))
P._throttles.setdefault("stooq", P._Throttle(0.5))

VETO_ITEMS = {"1.03": "bankruptcy or receivership", "3.01": "delisting notice", "4.02": "past financial statements no longer reliable"}
CONGRESS_DAYS = 45


def _cik(ticker: str) -> int | None:
    try:
        c = P.sec.get_cik(ticker)
    except Exception:
        return None
    return c["cik"] if c else None


def _safe(fn, default):
    try:
        return fn()
    except Exception as exc:  # a missing source is reported as missing, never filled in
        log.info("alt data unavailable: %s", exc)
        return default


# ------------------------------------------------------------------ earnings dates (SEC 8-K item 2.02)

def _dates_2_02(rec: dict) -> set[str]:
    out = set()
    for form, items, filed in zip(rec.get("form", []), rec.get("items", []), rec.get("filingDate", [])):
        if form == "8-K" and "2.02" in (items or ""):
            out.add(filed)
    return out


def earnings_dates(ticker: str) -> list[date]:
    cik = _cik(ticker)
    if cik is None:
        return []

    def recent():
        subs = P.sec._get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
        return {"dates": sorted(_dates_2_02(subs["filings"]["recent"])), "files": [f["name"] for f in subs["filings"].get("files") or []][:2]}

    head = _safe(lambda: P.cached(f"quant:earn8k:{cik}", timedelta(hours=12), "sec", recent), {"dates": [], "files": []})
    dates = set(head["dates"])
    for name in head["files"]:  # older pages never change
        dates |= set(_safe(lambda: P.cached(f"quant:earn8k:{name}", timedelta(days=60), "sec",
                                            lambda: sorted(_dates_2_02(P.sec._get(f"https://data.sec.gov/submissions/{name}").json()))), []))
    return [date.fromisoformat(d) for d in sorted(dates)]


# ------------------------------------------------------------------ fundamentals (SEC XBRL via trader-analyst)

def _first_filed_only(cf: dict) -> dict:
    """Keep, for every period, only the fact from the filing that first reported it: its value and its date are then
    what the market could know at that date (trader-analyst otherwise prefers restated values from later filings)."""
    gaap = (cf.get("facts") or {}).get("us-gaap") or {}
    wanted = {c for concepts in facts.CONCEPTS.values() for c in concepts}
    out = {}
    for concept in wanted & set(gaap):
        units = {}
        for unit, rows in (gaap[concept].get("units") or {}).items():
            first: dict = {}
            for f in rows:
                if f.get("form", "").split("/")[0] not in ("10-Q", "10-K", "20-F", "40-F"):
                    continue
                key = (f.get("start"), f["end"])
                if key not in first or (f.get("filed", ""), f.get("accn", "")) < (first[key].get("filed", ""), first[key].get("accn", "")):
                    first[key] = f
            units[unit] = list(first.values())
        out[concept] = {"units": units}
    return {"entityName": cf.get("entityName"), "cik": cf.get("cik"), "facts": {"us-gaap": out}}


def fundamentals_history(ticker: str) -> list[dict]:
    cik = _cik(ticker)
    if cik is None:
        return []

    def fetch():
        cf = P.sec._get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json").json()
        try:
            res = facts.analyse(_first_filed_only(cf), quarters=40)
        except facts.FactsError:
            return []
        keep = ("end", "filed", "revenue", "revenue_yoy", "eps_diluted", "eps_yoy", "net_income_yoy", "gross_margin", "operating_margin", "net_margin")
        return [{k: r.get(k) for k in keep} for r in res["rows"]]

    return _safe(lambda: P.cached(f"quant:fund:{cik}", timedelta(days=3), "sec", fetch), [])


def screen_metrics(ticker: str) -> dict:
    """The newest quarter in the screener's metric names (trader-analyst metrics_row style)."""
    rows = fundamentals_history(ticker)
    if not rows:
        return {"ticker": ticker}
    cur = max(rows, key=lambda r: r["end"])
    return {"ticker": ticker, "period_end": cur["end"], "revenue_growth_yoy": cur.get("revenue_yoy"), "eps_growth_yoy": cur.get("eps_yoy"),
            "net_income_growth_yoy": cur.get("net_income_yoy"), "gross_margin": cur.get("gross_margin"),
            "operating_margin": cur.get("operating_margin"), "net_margin": cur.get("net_margin")}


PEAD_SCREEN = {"name": "Post-earnings drift quality gate", "missing": "skip",
               "rules": [{"metric": "revenue_growth_yoy", "op": ">=", "value": 0}, {"metric": "eps_growth_yoy", "op": ">=", "value": 0}]}


def screen_company(ticker: str, spec: dict = PEAD_SCREEN) -> dict:
    screen.check_rules(spec)
    return screen.screen([screen_metrics(ticker)], spec)[0]


# ------------------------------------------------------------------ news (trader-news parsers + the app's lexicon)

def _iso(d) -> str | None:
    if d is None:
        return None
    if isinstance(d, (int, float)):
        d = datetime.fromtimestamp(d, tz=timezone.utc)
    return d.astimezone(timezone.utc).isoformat()


def news_items(ticker: str, days: int = 3) -> dict:
    def fetch():
        out, problems = [], []
        try:
            for a in P.news_source.get_company_news(ticker, days):
                out.append({"title": a.get("headline") or "", "summary": (a.get("summary") or "")[:400], "source": a.get("source") or "Finnhub",
                            "link": a.get("url"), "time": _iso(a.get("datetime"))})
        except Exception as exc:
            problems.append(f"Finnhub: {exc}")
        try:
            raw = P._get("yahoo", news.YAHOO % news.yahoo_symbol(ticker), headers={"User-Agent": news.BROWSER_UA}).content
            for it in news.parse_rss(raw, ticker):
                out.append({"title": it["title"], "summary": (it.get("summary") or "")[:400], "source": it["source"], "link": it["link"], "time": _iso(it["time"])})
        except Exception as exc:
            problems.append(f"Yahoo RSS: {exc}")
        filings = []
        cik = _cik(ticker)
        if cik is not None:
            try:
                atom = P.sec._get(news.SEC_FEED % (cik, "8-K", 10)).content
                filings = [{"title": f["title"], "items": f["items"], "important": f["important"], "link": f["link"], "time": _iso(f["time"])}
                           for f in news.parse_sec_atom(atom, ticker)]
            except Exception as exc:
                problems.append(f"SEC 8-K feed: {exc}")
        seen, headlines = set(), []
        for it in sorted(out, key=lambda x: x["time"] or "", reverse=True):
            key = it["title"].strip().lower()
            if key and key not in seen:
                seen.add(key)
                headlines.append(it)
        return {"headlines": headlines[:40], "filings": filings, "problems": problems}

    return _safe(lambda: P.cached(f"quant:news:{ticker}:{days}", timedelta(minutes=30), "news", fetch),
                 {"headlines": [], "filings": [], "problems": ["news unavailable"]})


def news_signal(ticker: str, now: datetime, days: int = 3) -> dict:
    """Recency-weighted headline sentiment in [-1, 1] and any veto-level 8-K items filed in the window."""
    data = news_items(ticker, days)
    cutoff = now.replace(tzinfo=timezone.utc) - timedelta(days=days)
    total = weight = 0.0
    scored = []
    for h in data["headlines"]:
        t = datetime.fromisoformat(h["time"]) if h.get("time") else None
        if t is None or t < cutoff:
            continue
        s = score_text(f"{h['title']}. {h.get('summary') or ''}")
        age_h = max(0.0, (now.replace(tzinfo=timezone.utc) - t).total_seconds() / 3600)
        w = math.exp(-age_h / 36)
        total += w * s.score
        weight += w
        scored.append({"title": h["title"], "source": h["source"], "link": h.get("link"), "time": h["time"], "score": round(s.score, 3)})
    filings = [f for f in data["filings"] if f.get("time") and datetime.fromisoformat(f["time"]) >= cutoff]
    veto = sorted({VETO_ITEMS[i] for f in filings for i in f["items"] if i in VETO_ITEMS})
    return {"score": round(total / weight, 4) if weight else None, "headlines": len(scored), "top": scored[:6],
            "filings": filings[:5], "veto": veto, "problems": data["problems"]}


# ------------------------------------------------------------------ Congress trades (trader-pelosi)

def _pdftotext() -> str | None:
    exe = shutil.which("pdftotext")
    if exe:
        return exe
    for guess in (r"C:\Program Files\Git\mingw64\bin\pdftotext.exe", r"C:\Program Files (x86)\Git\mingw64\bin\pdftotext.exe"):
        if os.path.isfile(guess):
            return guess
    return None


def _pdf_text(pdf: bytes) -> str | None:
    exe = _pdftotext()
    if exe:
        fd, path = tempfile.mkstemp(suffix=".pdf")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(pdf)
            out = subprocess.run([exe, "-layout", path, "-"], capture_output=True, timeout=60)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.decode("utf-8", "replace")
        finally:
            os.unlink(path)
    try:
        from pypdf import PdfReader
        return "\n".join(p.extract_text(extraction_mode="layout") or "" for p in PdfReader(io.BytesIO(pdf)).pages) or None
    except Exception:
        return None


def _ptr_rows(filing: dict) -> dict:
    def fetch():
        text = _pdf_text(P._get("house", filing["url"]).content)
        if not text:
            return {"rows": [], "error": "no text layer (a scanned paper filing)"}
        rep = ptr.parse_ptr_text(text, filing["filed"])
        return {"rows": [{k: r.get(k) for k in ("ticker", "asset", "asset_type", "type", "date", "amount", "owner")} for r in rep["rows"]]}

    return P.cached(f"quant:ptr:{filing['doc_id']}", timedelta(days=365), "house", fetch)


def congress_trades(now: datetime) -> dict:
    """{ticker: {"buyers": [member], "sellers": [member], "trades": [...]}} for trades in the last 45 days."""
    def build():
        since = (now - timedelta(days=CONGRESS_DAYS)).date()
        rows = []
        for year in sorted({now.year, since.year}):
            data = P._get("house", ptr.INDEX_URL % (year, "FD")).content
            rows += ptr.select(ptr.parse_index(ptr.read_index_bytes(data), year), kind="P", since=since.isoformat())
        out, read, unreadable = {}, 0, 0
        for f in rows[:250]:
            try:
                parsed = _ptr_rows(f)
            except Exception:
                unreadable += 1
                continue
            read += 1
            if parsed.get("error"):
                unreadable += 1
            for r in parsed["rows"]:
                t, kind = r.get("ticker"), (r.get("type") or "").split(" ")[0]
                if not t or kind not in ("P", "S") or not r.get("date") or r["date"] < since.isoformat():
                    continue
                e = out.setdefault(t.upper(), {"buyers": [], "sellers": [], "trades": []})
                side = "buyers" if kind == "P" else "sellers"
                if f["name"] not in e[side]:
                    e[side].append(f["name"])
                e["trades"].append({"member": f["name"], "type": r["type"], "date": r["date"], "amount": r.get("amount"),
                                    "owner": r.get("owner"), "doc_id": f["doc_id"], "url": f["url"], "filed": f["filed"]})
        return {"by_ticker": out, "filings": len(rows), "read": read, "unreadable": unreadable, "since": since.isoformat()}

    return _safe(lambda: P.cached(f"quant:congress:{now.date()}", timedelta(hours=12), "house", build),
                 {"by_ticker": {}, "filings": 0, "read": 0, "unreadable": 0, "error": "House disclosures unavailable"})


# ------------------------------------------------------------------ 13F smart money (trader-copycat)

def _holdings(cik: str, filing: dict, index, overrides: dict) -> list[dict]:
    def fetch():
        base = edgar13f.archive_url(cik, filing["accession"])
        name = edgar13f.info_table_name(P.sec._get(base + "index.json").json())
        rows = edgar13f.parse_info_table(P.sec._get(base + name).content, edgar13f.value_multiplier(filing["filed"]))
        positions, _ = edgar13f.aggregate(rows)
        edgar13f.resolve_tickers(positions, index, overrides)
        return [{k: p.get(k) for k in ("cusip", "put_call", "share_type", "shares", "value", "ticker", "issuer", "title")} for p in positions]

    return P.cached(f"quant:13f:{filing['accession']}", timedelta(days=365), "sec", fetch)


def smart_money() -> dict:
    """{ticker: {"adding": [fund], "cutting": [fund]}} from each tracked fund's latest 13F-HR against the one before."""
    def build():
        table = P.cached("sec:tickers", timedelta(days=7), "sec", lambda: P.sec._get(edgar13f.TICKERS_URL).json())
        index = edgar13f.TickerIndex(edgar13f.load_company_tickers(table))
        overrides = edgar13f.load_overrides([edgar13f.CLASSES])
        out, funds, problems = {}, [], []
        for f in edgar13f.load_filers():
            if f.get("status"):
                continue  # stopped filing: its last 13F is too old to mean anything now
            cik = f["cik"]
            try:
                subs = P.cached(f"sec:subs13f:{cik}", timedelta(hours=12), "sec", lambda: P.sec._get(edgar13f.SUBMISSIONS % edgar13f.cik10(cik)).json())
                filings = edgar13f.list_filings(subs)
                cur, _ = edgar13f.pick_filing(filings)
                prior, _ = edgar13f.pick_filing(filings, before=cur["period"])
                changes = edgar13f.diff(_holdings(cik, cur, index, overrides), _holdings(cik, prior, index, overrides))
            except Exception as exc:
                problems.append(f"{f['name']}: {exc}")
                continue
            funds.append({"name": f["name"], "person": f.get("person"), "period": cur["period"], "filed": cur["filed"]})
            for ch in changes:
                t = ch.get("ticker")
                if not t or ch["put_call"]:
                    continue
                pct = ch.get("change_pct")
                side = ("adding" if ch["status"] == "NEW" or (ch["status"] == "ADDED" and pct is not None and pct >= 10) else
                        "cutting" if ch["status"] == "SOLD OUT" or (ch["status"] == "TRIMMED" and pct is not None and pct <= -10) else None)
                e = out.setdefault(t.upper(), {"adding": [], "cutting": []}) if side else None
                if side and f["name"] not in e[side]:  # two share classes of one company count once
                    e[side].append(f["name"])
        return {"by_ticker": out, "funds": funds, "problems": problems}

    return _safe(lambda: P.cached("quant:smartmoney:v2", timedelta(days=7), "sec", build), {"by_ticker": {}, "funds": [], "problems": ["13F data unavailable"]})


# ------------------------------------------------------------------ second source and calendar check (trader-alerts)

def second_source_price(ticker: str) -> dict | None:
    """Finnhub's last trade, a feed independent of the Yahoo quote the agent trades on. (trader-alerts' Stooq CSV
    endpoint now returns 404, so Finnhub stands in for it.)"""
    def fetch():
        q = P.market._finnhub("/quote", {"symbol": ticker})
        if not q or not q.get("c"):
            raise ValueError("no Finnhub quote")
        return {"price": float(q["c"]), "time": int(q.get("t") or 0)}
    return _safe(lambda: P.cached(f"quant:q2:{ticker}", timedelta(minutes=2), "finnhub", fetch), None)


def calendar_check(now: datetime, app_open: bool) -> dict:
    """trader-alerts' published NYSE calendar for 2026-2027 against the app's computed one. Disagreement means no entries."""
    st = alerts.market_status(now.replace(tzinfo=timezone.utc))
    if not st.get("calendar_known"):
        return {"agrees": True, "detail": f"trader-alerts has no calendar for {now.year}; app calendar used"}
    agrees = bool(st["open"]) == bool(app_open)
    return {"agrees": agrees, "detail": f"trader-alerts says {st['reason']}" + ("" if agrees else "; the app calendar disagrees")}
