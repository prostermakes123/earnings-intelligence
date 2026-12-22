from __future__ import annotations
import asyncio, json, logging, os, re, time
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse
import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Column, Date, DateTime, Integer, String, Text, UniqueConstraint, func, select
from sqlalchemy.orm import Session
from ..config import BENCHMARK_SYMBOL, FINNHUB_API_KEY
from ..market.provider import fetch_daily
from ..models import Company, EarningsCall, SentimentResult, Transcript
from ..db import Base, SessionLocal, get_db

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/news", tags=["financial news"])
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")  # cross-article synthesis: one call per company
# Per-article analysis is up to 8 calls per company, so it uses the lighter model, which has its own quota.
GEMINI_ARTICLE_MODEL = os.getenv("GEMINI_ARTICLE_MODEL", "gemini-3.5-flash-lite")
CAP_FLOOR = 200_000_000_000
UPCOMING_CAP_FLOOR = 300_000_000_000  # Future Earnings section
UPCOMING_WINDOW_DAYS = 7

FINNHUB_MIN_INTERVAL = 1.05  # free plan allows 60 calls/minute
_finnhub_lock = asyncio.Lock()
_finnhub_last_call = 0.0
_gdelt_lock = asyncio.Lock()
_gdelt_last_call = 0.0
_gemini_paused_until = {}  # model -> monotonic time its quota pause ends
_refresh_lock = asyncio.Lock()

AUTO_REFRESH_ENABLED = os.getenv("ECI_AUTO_REFRESH", "1") != "0"
# Fixed UTC hours because Windows Python ships no time-zone database: 12:00 UTC is 7-8am ET (after pre-market
# reports) and 23:00 UTC is 6-7pm ET (after after-close reports), in both standard and daylight time.
AUTO_REFRESH_HOURS_UTC = sorted({int(h) for h in os.getenv("ECI_AUTO_REFRESH_HOURS_UTC", "12,23").split(",")})
AUTO_REFRESH_STALE_AFTER = timedelta(hours=6)
auto_refresh_state = {"enabled": AUTO_REFRESH_ENABLED, "hours_utc": AUTO_REFRESH_HOURS_UTC, "next_run": None, "last_run": None, "last_messages": []}

class MarketCapCache(Base):
    """Every calendar ticker's market cap from Finnhub's profile endpoint, so each one costs one profile request per cache period instead of one per refresh."""
    __tablename__ = "market_cap_cache"
    ticker = Column(String(16), primary_key=True)
    company_name = Column(String(255), nullable=False, default="")
    market_cap = Column(Integer, nullable=False, default=0)  # in `currency` units, 0 = profile had none
    currency = Column(String(8), nullable=False, default="")
    checked_at = Column(DateTime, nullable=False)  # naive UTC

def utc_now_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)

def cache_is_fresh(market_cap, checked_at, now):
    # Caps near the floor (or unknown) can change status within days; a sub-$100B company cannot plausibly double in a week.
    ttl = timedelta(days=7) if 0 < market_cap < CAP_FLOOR // 2 else timedelta(days=1)
    return now - checked_at < ttl

def classify_market_cap(market_cap, currency, floor=CAP_FLOOR):
    """Return (status, reason). Only a USD market cap strictly above the floor is accepted."""
    label=f"USD {floor // 1_000_000_000}B"
    if not market_cap: return "unverified", "Finnhub profile has no market capitalization"
    # shortcut: non-USD caps are not converted (unit semantics unverified); surfaced as unverified instead of silently dropped. Add FX conversion if any show up.
    if currency != "USD":
        # No listing currency is worth 2+ USD except a few Gulf dinars, so half the floor or less is safely below it.
        if market_cap * 2 <= floor: return "rejected", f"far below {label} even allowing for {currency} conversion"
        return "unverified", f"market cap reported in {currency or 'unknown currency'}, not USD"
    if market_cap > floor: return "accepted", ""
    return "rejected", f"at or below {label}"

def announcement_cutoff(day, hour):
    """Earliest UTC time an article counts as post-announcement. Finnhub `hour` is bmo, amc, dmh or empty."""
    # Offsets assume US Eastern standard time; in daylight time they start an hour late, which can only drop articles, never admit pre-release ones.
    base = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    if hour == "bmo": return base + timedelta(hours=12)       # 07:00 ET
    if hour in ("amc", "dmh"): return base + timedelta(hours=21)  # 16:00 ET
    return base + timedelta(days=1)  # unknown release time: start next day so pre-release previews cannot slip in

async def finnhub(client, path, params):
    global _finnhub_last_call
    async with _finnhub_lock:
        wait = FINNHUB_MIN_INTERVAL - (time.monotonic() - _finnhub_last_call)
        if wait > 0: await asyncio.sleep(wait)
        _finnhub_last_call = time.monotonic()
    return await get_json(client, f"https://finnhub.io/api/v1{path}", params, {"X-Finnhub-Token": FINNHUB_API_KEY})

class EventColumns:
    id = Column(Integer, primary_key=True)
    ticker = Column(String(16), nullable=False, index=True)
    company_name = Column(String(255), nullable=False)
    earnings_date = Column(Date, nullable=False, index=True)
    market_cap = Column(Integer, nullable=False, default=0)
    payload_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)

class EarningsNewsEvent(EventColumns, Base):
    __tablename__ = "earnings_news_events"
    __table_args__ = (UniqueConstraint("ticker", "earnings_date", name="uq_news_event_ticker_date"),)

class UpcomingEarningsEvent(EventColumns, Base):
    """Pre-earnings coverage for a scheduled report. Kept separate so it never collides with the post-earnings record for the same date."""
    __tablename__ = "upcoming_earnings_events"
    __table_args__ = (UniqueConstraint("ticker", "earnings_date", name="uq_upcoming_event_ticker_date"),)

class Extractor(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.skip=0
    def handle_starttag(self, tag, attrs):
        if tag in {"script","style","nav","footer","header","aside","noscript"}: self.skip += 1
        if tag in {"p","br","h1","h2","h3"} and not self.skip: self.parts.append("\n")
    def handle_endtag(self, tag):
        if tag in {"script","style","nav","footer","header","aside","noscript"} and self.skip: self.skip -= 1
        if tag in {"p","h1","h2","h3"} and not self.skip: self.parts.append("\n")
    def handle_data(self, data):
        if not self.skip and data.strip(): self.parts.append(" ".join(data.split()))

def clean_html(raw):
    parser=Extractor()
    try: parser.feed(raw)
    except Exception: return ""
    return re.sub(r"\n{3,}","\n\n","\n".join(parser.parts)).strip()

async def get_json(client, url, params=None, headers=None):
    response=await client.get(url,params=params,headers=headers); response.raise_for_status(); return response.json()

def gemini_paused(model):
    return time.monotonic() < _gemini_paused_until.get(model, 0)

async def gemini(client, prompt, model=GEMINI_MODEL):
    if not GEMINI_API_KEY: return None
    url=f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    if gemini_paused(model): raise RuntimeError(f"{model} rate limit reached; skipped until the quota recovers")
    for attempt in range(3):
        response=await client.post(url,headers={"x-goog-api-key":GEMINI_API_KEY},json={  # header, not ?key=, so the key never appears in logged error URLs
            "contents":[{"parts":[{"text":prompt}]}],
            "generationConfig":{"responseMimeType":"application/json","temperature":0.2}},
            timeout=120)  # multi-article synthesis routinely exceeds the client's 20s default
        # 429 = per-minute quota, 503 = model overloaded: both clear within a minute, so back off and retry.
        if response.status_code not in (429,503) or attempt==2: break
        wait=min(float(response.headers.get("retry-after") or 15*2**attempt),60)
        log.info("Gemini HTTP %d, retrying in %.0fs",response.status_code,wait); await asyncio.sleep(wait)
    if response.status_code==429:
        # Quota still exhausted after retries: stop hammering it, so a refresh finishes quickly. Completed analyses are kept and the rest run next refresh.
        _gemini_paused_until[model]=time.monotonic()+300
        log.warning("%s quota exhausted; pausing it for 5 minutes",model)
    response.raise_for_status()
    return json.loads(response.json()["candidates"][0]["content"]["parts"][0]["text"])

async def read_article(client, article):
    url=article.get("url","")
    if urlparse(url).scheme not in {"http","https"}: article["text_access"]="metadata_only"; return article
    try:
        r=await client.get(url,follow_redirects=True,timeout=12,headers={"User-Agent":"EarningsIntelligence/1.0"})
        r.raise_for_status()
        if "text/html" not in r.headers.get("content-type",""): article["text_access"]="metadata_only"; return article
        body=clean_html(r.text)[:14000]
        article["text_access"]="full_text_extracted" if len(body)>=500 else "limited_or_paywalled"
        if len(body)>=500 and GEMINI_API_KEY:
            prompt=f"""Analyze ONLY this article about {article['company']} ({article['ticker']}). Return JSON keys summary, stance (bullish|bearish|mixed|neutral), confidence (0-1), bullish_points[], bearish_points[], key_claims[], management_quotes[] (direct quotes only), journalist_interpretation[], guidance_evidence (object with new_guidance, prior_guidance, analyst_expectations, assessment, direct_evidence; use null unless explicitly stated), reliability_notes. Do not invent facts. Headline: {article['headline']} Publisher: {article['source']} Text: {body}"""
            try: article["analysis"]=await gemini(client,prompt,GEMINI_ARTICLE_MODEL); article["analysis_model"]=GEMINI_ARTICLE_MODEL
            except Exception as exc: log.warning("Article AI failed: %r",exc); article["analysis_error"]="AI analysis unavailable"
        return article
    except Exception as exc:
        log.info("Article extraction failed: %s",exc); article["text_access"]="metadata_only"; return article

async def gdelt_articles(client,ticker,company,start,end):
    global _gdelt_last_call
    async with _gdelt_lock:
        wait = 5.0 - (time.monotonic() - _gdelt_last_call)
        if wait > 0: await asyncio.sleep(wait)
        _gdelt_last_call = time.monotonic()
    params={"query":f'"{company}" ({ticker}) earnings',"mode":"ArtList","format":"json","maxrecords":"8","sort":"DateDesc","startdatetime":start.strftime("%Y%m%d%H%M%S"),"enddatetime":end.strftime("%Y%m%d235959")}
    try:
        data=await get_json(client,"https://api.gdeltproject.org/api/v2/doc/doc",params)
        return [{"headline":x.get("title",""),"source":x.get("domain","GDELT publisher"),"url":x.get("url",""),"published_at":x.get("seendate",""),"provider":"GDELT","company":company,"ticker":ticker} for x in data.get("articles",[]) if x.get("url")]
    except Exception as exc: log.info("GDELT unavailable: %s",exc); return []

def compare(actual,estimate):
    if actual is None or estimate is None: return {"status":"unavailable","actual":actual,"estimate":estimate}
    try:
        a,e=float(actual),float(estimate)
        return {"status":"beat" if a>e else "miss" if a<e else "inline","actual":a,"estimate":e}
    except (ValueError,TypeError): return {"status":"unavailable","actual":actual,"estimate":estimate}

async def collect_articles(client,ticker,company,start,end):
    """Deduplicated articles published in [start, end), Finnhub first, GDELT when Finnhub is thin."""
    articles=[]
    try:
        rows=await finnhub(client,"/company-news",{"symbol":ticker,"from":start.date().isoformat(),"to":end.date().isoformat()})
        for x in rows if isinstance(rows,list) else []:
            published=datetime.fromtimestamp(int(x.get("datetime",0)),timezone.utc) if x.get("datetime") else None
            if published and start<=published<end:
                articles.append({"headline":x.get("headline",""),"source":x.get("source","Finnhub"),"url":x.get("url",""),"published_at":published.isoformat(),"summary":x.get("summary",""),"provider":"Finnhub","company":company,"ticker":ticker})
    except Exception as exc: log.warning("Finnhub news unavailable for %s: %s",ticker,exc)
    if len(articles)<3: articles += await gdelt_articles(client,ticker,company,start,end)
    unique={}
    for a in articles:
        key=(re.sub(r"\W+","",a.get("headline","").lower()) or a.get("url","").split("?")[0].rstrip("/"))
        if key: unique.setdefault(key,a)
    return list(unique.values())

async def analyze_and_synthesize(client,ticker,articles,old,synthesis_prompt):
    """Gemini per-article analysis plus one synthesis, reusing `old` payload results whenever the inputs are unchanged."""
    previous={a["url"]:a for a in (old or {}).get("articles",[]) if a.get("url") and a.get("analysis")}
    analyzed=[]; reused=0; stale=False
    # Already-analyzed articles keep their slots, so a newer article cannot push them out and force fresh Gemini calls.
    for a in sorted(articles,key=lambda a:a.get("url") not in previous)[:8]:
        if a.get("url") in previous: analyzed.append(previous[a["url"]]); reused+=1
        else: analyzed.append(await read_article(client,a))
    usable=[a for a in analyzed if a.get("analysis")]
    synthesized_urls=sorted(a["url"] for a in usable)
    synthesis=None; synthesis_model=(old or {}).get("synthesis_model",GEMINI_MODEL)  # payloads from before the split used GEMINI_MODEL
    # Reuse when nothing changed, unless it was a fallback synthesis that the main model can now redo.
    if old and old.get("synthesis") and old.get("synthesized_urls")==synthesized_urls and (synthesis_model==GEMINI_MODEL or gemini_paused(GEMINI_MODEL)):
        synthesis=old["synthesis"]
        log.info("%s: reused %d article analyses and the existing synthesis (no new Gemini calls needed)",ticker,reused)
    elif usable and GEMINI_API_KEY:
        evidence=[{"publisher":a["source"],"headline":a["headline"],"analysis":a["analysis"]} for a in usable]
        for model in dict.fromkeys((GEMINI_MODEL,GEMINI_ARTICLE_MODEL)):  # fall back to the lighter model's separate quota
            try: synthesis=await gemini(client,f"{synthesis_prompt} Evidence: {json.dumps(evidence)}",model); synthesis_model=model; break
            except Exception as exc: log.warning("Synthesis with %s failed for %s: %r",model,ticker,exc)
        if synthesis is None and old and old.get("synthesis"):
            # Keep the last good synthesis instead of erasing it; its old URL list makes the next refresh retry.
            synthesis=old["synthesis"]; synthesized_urls=old.get("synthesized_urls",[]); stale=True
    return {"articles":analyzed,"article_count":len(analyzed),"analyzed_article_count":len(usable),"synthesis":synthesis,"synthesis_stale":stale,"synthesis_model":synthesis_model if synthesis else None,"synthesis_fallback":bool(synthesis) and synthesis_model!=GEMINI_MODEL,
      "synthesized_urls":synthesized_urls if synthesis else [],
      "analysis_status":"analyzed" if synthesis else ("articles_found" if analyzed else "awaiting_articles"),
      "ai_configured":bool(GEMINI_API_KEY),"last_refreshed":datetime.now(timezone.utc).isoformat()}

def event_header(item,screen):
    cap=screen["market_cap"]; hour=str(item.get("hour") or "").lower()
    return {"ticker":screen["ticker"],"company":screen["company"],"earnings_date":str(item["date"])[:10],"market_cap":cap,
      "market_cap_display":("USD "+str(round(cap/1e12,2))+"T") if cap>=1e12 else ("USD "+str(round(cap/1e9))+"B"),
      "announcement_hour":hour or "unknown"}

async def build_event(client,item,screen,old):
    """`screen` is the verified market-cap result for this ticker; `old` is the previously stored payload (or None), whose Gemini results are reused."""
    ticker=screen["ticker"]; company=screen["company"]
    cutoff=announcement_cutoff(date.fromisoformat(str(item["date"])[:10]),str(item.get("hour") or "").lower())
    now=datetime.now(timezone.utc)
    articles=await collect_articles(client,ticker,company,cutoff,now) if cutoff<=now else []
    prompt=f"""Synthesize post-earnings coverage for {company} ({ticker}). Treat distinct publishers as separate sources, do not overweight syndicated duplicates. Separate media sentiment from financial surprise. Use only evidence. JSON keys: executive_summary, media_consensus (bullish|bearish|mixed|neutral), sentiment_score (-1 to 1), confidence (0 to 1), bullish_findings[], bearish_findings[], key_risks[], disagreements[], guidance_comparison (object with new_guidance, prior_guidance, analyst_expectations, assessment, evidence; use null when sources do not explicitly provide them), coverage_notes."""
    return {**event_header(item,screen),
      "eps_actual":item.get("epsActual"),"eps_estimate":item.get("epsEstimate"),
      "revenue_actual":item.get("revenueActual"),"revenue_estimate":item.get("revenueEstimate"),
      "expectations":{"eps":compare(item.get("epsActual"),item.get("epsEstimate")),"revenue":compare(item.get("revenueActual"),item.get("revenueEstimate")),"guidance":{"status":"not_available_from_calendar","note":"Only guidance explicitly found in accessible post-earnings articles is summarized separately."}},
      "news_cutoff_utc":cutoff.isoformat(),"price_reaction":(old or {}).get("price_reaction"),
      **await analyze_and_synthesize(client,ticker,articles,old,prompt)}

async def build_preview(client,item,screen,old):
    """Pre-earnings coverage from the last 7 days for a scheduled report. Nothing here is a result: the company has not reported."""
    ticker=screen["ticker"]; company=screen["company"]; report_day=str(item["date"])[:10]
    now=datetime.now(timezone.utc); start=now-timedelta(days=7)
    articles=await collect_articles(client,ticker,company,start,now)
    when=f"is scheduled to report on {report_day}" if report_day else "has no announced next report date"
    prompt=f"""Synthesize PRE-earnings coverage for {company} ({ticker}), which {when} and has NOT reported yet. Never state or imply actual results. Treat distinct publishers as separate sources, do not overweight syndicated duplicates. Use only evidence. JSON keys: executive_summary (the setup going into the report), media_consensus (bullish|bearish|mixed|neutral: tone of coverage ahead of the report), sentiment_score (-1 to 1), confidence (0 to 1), bullish_findings[] (bull case), bearish_findings[] (bear case), key_risks[], disagreements[], what_to_watch[] (metrics and topics coverage says will matter), guidance_comparison (object with prior_guidance, analyst_expectations, assessment, evidence: what coverage expects for guidance; null when sources do not explicitly provide them), coverage_notes."""
    return {**event_header(item,screen),"preview":True,
      "eps_estimate":item.get("epsEstimate"),"revenue_estimate":item.get("revenueEstimate"),
      "expectations":{"eps":{"status":"upcoming","estimate":item.get("epsEstimate")},"revenue":{"status":"upcoming","estimate":item.get("revenueEstimate")},"guidance":{"status":"not_available_from_calendar"}},
      "news_window_utc":[start.isoformat(),now.isoformat()],
      **await analyze_and_synthesize(client,ticker,articles,old,prompt)}

def unpack(row):
    try: return json.loads(row.payload_json)
    except Exception: return {}

def attach_previews(session,events):
    """Add `pre_earnings` to each post-earnings event: the Future Earnings preview of the same report
    (same ticker, nearest date within 3 days, because calendars sometimes move a report date)."""
    tickers={e["ticker"] for e in events if not e.get("legacy")}
    if not tickers: return events
    previews={}
    for row in session.scalars(select(UpcomingEarningsEvent).where(UpcomingEarningsEvent.ticker.in_(tickers))):
        previews.setdefault(row.ticker,[]).append(row)
    for e in events:
        day=date.fromisoformat(e["earnings_date"])
        near=[r for r in previews.get(e.get("ticker"),[]) if abs((r.earnings_date-day).days)<=3]
        if not near: continue
        p=unpack(min(near,key=lambda r:abs((r.earnings_date-day).days)))
        s=p.get("synthesis") or {}
        e["pre_earnings"]={"last_refreshed":p.get("last_refreshed"),"analyzed_article_count":p.get("analyzed_article_count",0),
            "media_consensus":s.get("media_consensus"),"sentiment_score":s.get("sentiment_score"),
            "executive_summary":s.get("executive_summary"),"what_to_watch":s.get("what_to_watch") or []}
    return events

def cap_floors(session):
    """(dashboard floor, Future Earnings floor) in USD, from Settings (defaults: 200B and 300B)."""
    from ..analytics import get_settings
    s=get_settings(session)
    return int(float(s.get("earnings_cap_floor_billion",CAP_FLOOR/1e9))*1e9),int(float(s.get("upcoming_cap_floor_billion",UPCOMING_CAP_FLOOR/1e9))*1e9)

@router.get("/status")
def status(session:Session=Depends(get_db)):
    floor,upcoming_floor=cap_floors(session)
    return {"finnhub_configured":bool(FINNHUB_API_KEY),"gemini_configured":bool(GEMINI_API_KEY),"gemini_model":GEMINI_MODEL,"gemini_article_model":GEMINI_ARTICLE_MODEL,"market_cap_floor":floor,"upcoming_market_cap_floor":upcoming_floor,"window_days":7,"upcoming_window_days":UPCOMING_WINDOW_DAYS,"article_policy":"Only post-announcement articles are included.","auto_refresh":auto_refresh_state}

@router.get("/dashboard")
def dashboard(session:Session=Depends(get_db)):
    cutoff=date.today()-timedelta(days=6)
    floor=cap_floors(session)[0]
    rows=session.scalars(select(EarningsNewsEvent).where(EarningsNewsEvent.earnings_date>=cutoff,EarningsNewsEvent.market_cap>floor).order_by(EarningsNewsEvent.earnings_date.desc())).all()
    return {"market_cap_floor":floor,"events":attach_previews(session,[unpack(x) for x in rows]),"count":len(rows),"window_start":cutoff.isoformat(),"window_end":date.today().isoformat(),"finnhub_configured":bool(FINNHUB_API_KEY),"gemini_configured":bool(GEMINI_API_KEY)}

@router.get("/historical")
def historical(session:Session=Depends(get_db)):
    cutoff=date.today()-timedelta(days=6)
    rows=session.scalars(select(EarningsNewsEvent).where(EarningsNewsEvent.earnings_date<cutoff).order_by(EarningsNewsEvent.earnings_date.desc()).limit(250)).all()
    events=attach_previews(session,[unpack(x) for x in rows])
    known={(x.get("ticker"),x.get("earnings_date")) for x in events}
    legacy_rows=session.execute(
        select(EarningsCall,Company,Transcript,SentimentResult)
        .join(Company,Company.id==EarningsCall.company_id)
        .outerjoin(Transcript,Transcript.earnings_call_id==EarningsCall.id)
        .outerjoin(SentimentResult,SentimentResult.transcript_id==Transcript.id)
        .where(EarningsCall.earnings_date<cutoff)
        # Only real analyzed transcripts: seeded demo fixtures and calls with no transcript are hidden.
        .where(Transcript.source_type!="demo_fixture")
        .order_by(EarningsCall.earnings_date.desc()).limit(250)
    ).all()
    for call,company,transcript,result in legacy_rows:
        key=(company.ticker,call.earnings_date.isoformat())
        if key in known: continue
        events.append({
            "ticker":company.ticker,"company":company.company_name,
            "earnings_date":call.earnings_date.isoformat(),"market_cap_display":"Legacy record",
            "article_count":0,"analyzed_article_count":0,"articles":[],
            "analysis_status":"legacy_transcript_archived","legacy":True,
            "legacy_transcript_id":transcript.id if transcript else None,
            "legacy_is_demo":bool(transcript and transcript.source_type=="demo_fixture"),
            "legacy_sentiment":{"label":result.sentiment_label,"score":result.overall_score,"confidence":result.confidence} if result else None,
            "synthesis":None
        })
    events.sort(key=lambda x:x.get("earnings_date",""),reverse=True)
    return {"events":events,"count":len(events)}

@router.post("/refresh")
async def refresh(session:Session=Depends(get_db)):
    today=date.today()
    result=await run_refresh(session,today-timedelta(days=6),today,cap_floors(session)[0],EarningsNewsEvent,build_event,"reported")
    result["price_reactions_updated"]=await update_price_reactions(session)
    return result

@router.get("/upcoming")
def upcoming(session:Session=Depends(get_db)):
    start=date.today()+timedelta(days=1); end=date.today()+timedelta(days=UPCOMING_WINDOW_DAYS)
    floor=cap_floors(session)[1]
    rows=session.scalars(select(UpcomingEarningsEvent).where(UpcomingEarningsEvent.earnings_date>=start,UpcomingEarningsEvent.earnings_date<=end,UpcomingEarningsEvent.market_cap>floor).order_by(UpcomingEarningsEvent.earnings_date)).all()
    return {"events":[unpack(x) for x in rows],"count":len(rows),"market_cap_floor":floor,"window_start":start.isoformat(),"window_end":end.isoformat()}

@router.post("/upcoming/refresh")
async def refresh_upcoming(session:Session=Depends(get_db)):
    today=date.today()
    return await run_refresh(session,today+timedelta(days=1),today+timedelta(days=UPCOMING_WINDOW_DAYS),cap_floors(session)[1],UpcomingEarningsEvent,build_preview,"report")

SEARCH_TYPES = {"Common Stock", "ADR", "ETP", "REIT"}
SEARCH_CACHE_TTL = timedelta(hours=1)
SEARCH_LOOKAHEAD_DAYS = 180
# shortcut: in-memory, so searched analyses are lost on restart; deliberately not stored in upcoming_earnings_events,
# whose rows the Future Earnings list and the daily briefing treat as screened mega-caps. Persist in its own table if needed.
_search_cache: dict[str, dict] = {}

@router.get("/symbols")
async def search_symbols(q: str):
    """US-listed securities matching a ticker or company name (Finnhub symbol search)."""
    q = q.strip()
    if not q: return {"results": []}
    if not FINNHUB_API_KEY: raise HTTPException(503, "Add FINNHUB_API_KEY to backend/.env, then restart the backend.")
    async with httpx.AsyncClient(timeout=20) as client:
        try: data = await finnhub(client, "/search", {"q": q[:40], "exchange": "US"})
        except Exception as exc: raise HTTPException(502, f"Finnhub symbol search failed: {exc}") from exc
    rows = [r for r in data.get("result", []) if r.get("type") in SEARCH_TYPES and "." not in str(r.get("symbol", ""))]
    return {"results": [{"symbol": r["symbol"], "name": r.get("description") or r["symbol"], "type": r.get("type")} for r in rows[:8]]}

@router.post("/analyze/{ticker}")
async def analyze_ticker(ticker: str, refresh: bool = False, session: Session = Depends(get_db)):
    """Pre-earnings news analysis for any US stock, whatever its market cap: next scheduled report (if any) plus AI on the last 7 days of coverage."""
    from ..providers import clean_ticker
    try: ticker = clean_ticker(ticker)
    except ValueError as exc: raise HTTPException(422, str(exc)) from exc
    if not FINNHUB_API_KEY: raise HTTPException(503, "Add FINNHUB_API_KEY to backend/.env, then restart the backend.")
    hit = _search_cache.get(ticker)
    if hit and not refresh and datetime.now(timezone.utc) - datetime.fromisoformat(hit["last_refreshed"]) < SEARCH_CACHE_TTL:
        return {**hit, "cached": True}
    today = date.today()
    async with httpx.AsyncClient(timeout=20) as client:
        screens, _ = await screen_market_caps(client, session, [ticker], floor=0)
        session.commit()
        screen = screens[ticker]
        if screen["reason"].startswith("profile request failed"):
            raise HTTPException(502, f"Finnhub company profile for {ticker} failed: {screen['reason']}")
        if screen["status"] != "accepted" and screen["company"] == ticker:
            raise HTTPException(404, f"{ticker} was not found on Finnhub (no company profile). Check the ticker.")
        try:
            cal = await finnhub(client, "/calendar/earnings", {"symbol": ticker, "from": today.isoformat(), "to": (today + timedelta(days=SEARCH_LOOKAHEAD_DAYS)).isoformat()})
            rows = [r for r in (cal.get("earningsCalendar") or []) if r.get("date")]
        except Exception as exc:
            log.warning("Earnings calendar unavailable for %s: %s", ticker, exc); rows = []
        item = min(rows, key=lambda r: r["date"]) if rows else {"date": ""}  # Finnhub returns these unsorted
        event = await build_preview(client, item, screen, hit)
    cap = screen["market_cap"]
    if 0 < cap < 1e9: event["market_cap_display"] = f"USD {cap / 1e6:,.0f}M"
    elif not cap: event["market_cap_display"] = "Market cap unavailable"
    event.update(searched=True, next_report_found=bool(rows), lookahead_days=SEARCH_LOOKAHEAD_DAYS)
    _search_cache[ticker] = event
    return {**event, "cached": False}

async def run_refresh(*args):
    async with _refresh_lock:  # manual and scheduled refreshes must never upsert the same rows at the same time
        return await _run_refresh(*args)

async def _run_refresh(session,start,today,floor,table,builder,verb):
    """Screen the calendar window [start, today] by market cap, then build and upsert one `table` row per qualifying report."""
    if not FINNHUB_API_KEY: raise HTTPException(503,"Add FINNHUB_API_KEY to backend/.env, then restart the backend.")
    floor_label=f"USD {floor // 1_000_000_000}B"
    async with httpx.AsyncClient(timeout=20) as client:
        try:
            calendar=await finnhub(client,"/calendar/earnings",{"from":start.isoformat(),"to":today.isoformat()})
        except httpx.HTTPStatusError as exc: raise HTTPException(502,f"Finnhub returned HTTP {exc.response.status_code}; check plan access or rate limits.") from exc
        except Exception as exc: raise HTTPException(502,f"Finnhub earnings calendar failed: {exc}") from exc
        calendar_rows = calendar.get("earningsCalendar", []) if isinstance(calendar, dict) else []
        window_rows = [
            item for item in calendar_rows
            if item.get("symbol") and start.isoformat() <= str(item.get("date") or "")[:10] <= today.isoformat()
        ]
        screens, profile_requests = await screen_market_caps(client, session, sorted({str(x["symbol"]).upper() for x in window_rows}), floor)
        session.commit()  # keep the market-cap cache even if news collection fails below
        counts = {s: sum(1 for x in screens.values() if x["status"] == s) for s in ("accepted", "rejected", "unverified")}
        log.info(
            "Earnings calendar screen: %d total rows, %d rows in window, %d unique tickers screened (%d live profile requests, %d from cache): %d accepted, %d rejected, %d unverified",
            len(calendar_rows), len(window_rows), len(screens), profile_requests, len(screens) - profile_requests,
            counts["accepted"], counts["rejected"], counts["unverified"],
        )
        events=[]; failed=[]
        for item in window_rows:
            screen=screens[str(item["symbol"]).upper()]
            if screen["status"]!="accepted": continue
            try:
                event_day=date.fromisoformat(str(item["date"])[:10])
                row=session.scalar(select(table).where(table.ticker==screen["ticker"],table.earnings_date==event_day))
                event=await builder(client,item,screen,unpack(row) if row else None)
                payload=json.dumps(event,ensure_ascii=False)
                if row:
                    row.company_name=event["company"]; row.market_cap=event["market_cap"]; row.payload_json=payload; row.updated_at=datetime.now(timezone.utc)
                else: session.add(table(ticker=event["ticker"],company_name=event["company"],earnings_date=event_day,market_cap=event["market_cap"],payload_json=payload))
                session.commit()
                events.append(event)
            except Exception as exc:
                session.rollback(); failed.append({"ticker":screen["ticker"],"error":str(exc)})
                log.exception("Could not process calendar item %s",screen["ticker"])
    accepted=[x for x in screens.values() if x["status"]=="accepted"]
    unverified=[x for x in screens.values() if x["status"]=="unverified"]
    message=(f"Screened {len(screens)} companies that {verb} between {start.isoformat()} and {today.isoformat()} "
             f"({len(calendar_rows)} calendar rows): {counts['accepted']} above {floor_label}, {counts['rejected']} at or below, "
             f"{counts['unverified']} could not be verified. {len(events)} event(s) refreshed.")
    if gemini_paused(GEMINI_ARTICLE_MODEL): message+=f" Gemini rate limit reached ({GEMINI_ARTICLE_MODEL}), so some articles were not analyzed; they complete on a later refresh (finished work is kept)."
    elif gemini_paused(GEMINI_MODEL): message+=f" {GEMINI_MODEL} quota is used up, so new syntheses were written by {GEMINI_ARTICLE_MODEL} and will be redone with {GEMINI_MODEL} on a later refresh."
    if failed: message+=f" {len(failed)} qualifying event(s) failed during news collection: "+", ".join(x["ticker"] for x in failed)+"."
    return {
        "message":message,
        "window_start":start.isoformat(),"window_end":today.isoformat(),
        "calendar_rows":len(calendar_rows),"window_rows":len(window_rows),"tickers_screened":len(screens),
        "profile_requests":profile_requests,"accepted_count":counts["accepted"],"rejected_count":counts["rejected"],"unverified_count":counts["unverified"],
        "accepted":accepted,"unverified":unverified,
        "rejected":sorted((x for x in screens.values() if x["status"]=="rejected"),key=lambda x:-x["market_cap"]),
        "events_refreshed":len(events),"failed":failed,"ai_configured":bool(GEMINI_API_KEY),"market_cap_floor":floor,
    }

async def screen_market_caps(client, session, tickers, floor=CAP_FLOOR):
    """Check every ticker's market cap, from the cache when fresh, otherwise from Finnhub's profile. Returns ({ticker: result}, live request count)."""
    now=utc_now_naive()
    cached={c.ticker:c for c in session.scalars(select(MarketCapCache).where(MarketCapCache.ticker.in_(tickers)))} if tickers else {}
    results={}; requests=0
    for ticker in tickers:
        row=cached.get(ticker); source="cache"
        if not row or not cache_is_fresh(row.market_cap,row.checked_at,now):
            source="finnhub"; requests+=1
            try: profile=await finnhub(client,"/stock/profile2",{"symbol":ticker})
            except Exception as exc:
                log.warning("Market-cap screen UNVERIFIED %s: profile request failed: %s",ticker,exc)
                results[ticker]={"ticker":ticker,"company":row.company_name if row else ticker,"market_cap":0,"currency":"","status":"unverified","reason":f"profile request failed: {exc}","source":source}
                continue
            if not row: row=MarketCapCache(ticker=ticker); session.add(row)
            row.company_name=profile.get("name") or ticker
            row.market_cap=int(float(profile.get("marketCapitalization") or 0)*1_000_000)  # Finnhub reports millions
            row.currency=str(profile.get("currency") or "").upper()
            row.checked_at=now
        status,reason=classify_market_cap(row.market_cap,row.currency,floor)
        log.info("Market-cap screen %s %s (%s): %s %.2fB via %s%s",status.upper(),ticker,row.company_name,row.currency or "?",row.market_cap/1e9,source,f" — {reason}" if reason else "")
        results[ticker]={"ticker":ticker,"company":row.company_name,"market_cap":row.market_cap,"currency":row.currency,"status":status,"reason":reason,"source":source}
    return results,requests

def next_run_after(now, hours_utc):
    """Next scheduled refresh strictly after `now` (aware UTC)."""
    for days in (0, 1):
        for hour in hours_utc:
            run = (now + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
            if run > now: return run

def last_refresh_time(session):
    """Newest stored refresh of either section (naive UTC), or None if nothing is stored yet."""
    times = [session.scalar(select(func.max(t.updated_at))) for t in (EarningsNewsEvent, UpcomingEarningsEvent)]
    return max((t for t in times if t), default=None)

async def run_scheduled_refresh():
    messages = []
    for name, endpoint in (("Dashboard", refresh), ("Future earnings", refresh_upcoming)):
        try:
            with SessionLocal() as session: result = await endpoint(session)
            messages.append(f"{name}: {result['message']}")
        except Exception as exc:
            log.exception("Scheduled %s refresh failed", name)
            messages.append(f"{name}: failed: {getattr(exc, 'detail', exc)}")
    auto_refresh_state.update(last_run=datetime.now(timezone.utc).isoformat(), last_messages=messages)
    log.info("Scheduled refresh finished: %s", " | ".join(messages))

async def auto_refresh_loop():
    """Refresh both sections at AUTO_REFRESH_HOURS_UTC while the backend runs. Started from app startup."""
    if not AUTO_REFRESH_ENABLED or not FINNHUB_API_KEY:
        auto_refresh_state["enabled"] = False; return
    await asyncio.sleep(30)  # let startup finish first
    with SessionLocal() as session: last = last_refresh_time(session)
    # Catch up a run missed while the machine was off, but not on every restart (that would spend Gemini quota).
    if last is None or utc_now_naive() - last > AUTO_REFRESH_STALE_AFTER:
        log.info("Auto-refresh: stored data is stale (last refresh %s); running catch-up refresh", last)
        await run_scheduled_refresh()
    while True:
        run = next_run_after(datetime.now(timezone.utc), AUTO_REFRESH_HOURS_UTC)
        auto_refresh_state["next_run"] = run.isoformat()
        await asyncio.sleep((run - datetime.now(timezone.utc)).total_seconds())
        await run_scheduled_refresh()

REACTION_DAYS = (1, 3, 5)

def price_reaction(closes, earnings_day, hour, benchmark):
    """Stock move after the announcement, from sorted [(date, close)] lists.
    Baseline is the last close before the news: the earnings day itself for after-close reports, otherwise the prior
    trading day (pre-market, intraday and unknown timing all move the stock during the earnings day)."""
    base_i = sum(1 for d, _ in closes if (d <= earnings_day if hour == "amc" else d < earnings_day)) - 1
    if base_i < 0: return None
    base_date, base_close = closes[base_i]
    bench = dict(benchmark)
    windows = []
    for n in REACTION_DAYS:
        if base_i + n >= len(closes):
            windows.append({"days": n, "status": "pending"}); continue
        end_date, close = closes[base_i + n]
        ret = close / base_close - 1
        b0, b1 = bench.get(base_date), bench.get(end_date)
        bret = b1 / b0 - 1 if b0 and b1 else None
        windows.append({"days": n, "status": "complete", "end_date": end_date.isoformat(), "return": ret,
                        "benchmark_return": bret, "excess_return": None if bret is None else ret - bret})
    return {"base_date": base_date.isoformat(), "base_close": base_close, "benchmark": BENCHMARK_SYMBOL, "windows": windows,
            "complete": all(w["status"] == "complete" for w in windows)}

def final_closes(symbol):
    """Daily adjusted closes (Yahoo, no key), dropping today's bar until the close because it is still moving."""
    now = datetime.now(timezone.utc)
    rows = fetch_daily(symbol, "3mo")
    # 21:00 UTC is after the 4pm ET close in both standard and daylight time.
    return [(r["trading_date"], r["close"]) for r in rows if r["trading_date"] < now.date() or now.hour >= 21]

async def update_price_reactions(session):
    """Fill in price reactions for recent events until all windows are complete, including ones already in Historical."""
    rows = session.scalars(select(EarningsNewsEvent).where(EarningsNewsEvent.earnings_date >= date.today() - timedelta(days=21))).all()
    pending = [(row, unpack(row)) for row in rows]
    pending = [(row, p) for row, p in pending if not (p.get("price_reaction") or {}).get("complete")]
    if not pending: return 0
    try: benchmark = await asyncio.to_thread(final_closes, BENCHMARK_SYMBOL)
    except Exception as exc: log.warning("Benchmark prices unavailable: %s", exc); benchmark = []
    updated = 0
    for row, payload in pending:
        try: closes = await asyncio.to_thread(final_closes, row.ticker)
        except Exception as exc: log.warning("Prices unavailable for %s: %s", row.ticker, exc); continue
        payload["price_reaction"] = price_reaction(closes, row.earnings_date, payload.get("announcement_hour"), benchmark)
        row.payload_json = json.dumps(payload, ensure_ascii=False); updated += 1
    session.commit()
    return updated
