from __future__ import annotations
import asyncio, json, logging, os, re, time
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse
import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Column, Date, DateTime, Integer, String, Text, UniqueConstraint, select
from sqlalchemy.orm import Session
from ..config import FINNHUB_API_KEY
from ..models import Company, EarningsCall, SentimentResult, Transcript
from ..db import Base, get_db

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/news", tags=["financial news"])
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
CAP_FLOOR = 200_000_000_000

# Candidate universe for the $200B+ screen. The live Finnhub profile check below
# remains authoritative, so companies that fall below the threshold are excluded.
# This avoids requesting a profile for every small-cap ticker in the earnings calendar.
MEGA_CAP_CANDIDATES = {
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "GOOG", "META", "BRK.B", "BRK-B",
    "AVGO", "TSM", "LLY", "JPM", "WMT", "XOM", "V", "MA", "ORCL", "COST",
    "NFLX", "JNJ", "ABBV", "HD", "PG", "BAC", "CVX", "KO", "TMUS", "SAP",
    "ASML", "NVO", "CRM", "MRK", "GE", "CSCO", "ACN", "IBM", "CAT", "MCD",
    "WFC", "PM", "LIN", "DHR", "NOW", "QCOM", "AMD", "TXN", "ABT", "PEP",
    "DIS", "INTU", "AMAT", "GS", "RTX", "SPGI", "BLK", "SCHW", "C", "ISRG",
    "ANET", "TMO", "UBER", "PGR", "LOW", "UNP", "NEE", "HON", "COP", "SYK",
    # Additional large-cap candidates; live market-cap verification remains mandatory.
    "TSLA", "ADBE", "PLTR", "PANW", "CRWD", "APP", "INTC", "AMGN", "NVS",
    "TM", "BABA", "TCEHY", "SHEL", "ARM", "PDD", "SNPS", "KLAC", "MS", "AXP",
    "BX", "KKR", "CME", "ICE", "MMC", "UPS", "NKE", "T", "MDLZ", "GILD",
    "BKNG", "ELV", "ADP", "VRTX", "TJX", "MU", "LRCX", "ADI", "DE", "BSX",
}
_gdelt_lock = asyncio.Lock()
_gdelt_last_call = 0.0

class EarningsNewsEvent(Base):
    __tablename__ = "earnings_news_events"
    __table_args__ = (UniqueConstraint("ticker", "earnings_date", name="uq_news_event_ticker_date"),)
    id = Column(Integer, primary_key=True)
    ticker = Column(String(16), nullable=False, index=True)
    company_name = Column(String(255), nullable=False)
    earnings_date = Column(Date, nullable=False, index=True)
    market_cap = Column(Integer, nullable=False, default=0)
    payload_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)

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

async def gemini(client, prompt):
    if not GEMINI_API_KEY: return None
    url=f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    response=await client.post(url,params={"key":GEMINI_API_KEY},json={
        "contents":[{"parts":[{"text":prompt}]}],
        "generationConfig":{"responseMimeType":"application/json","temperature":0.2}})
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
            try: article["analysis"]=await gemini(client,prompt)
            except Exception as exc: log.warning("Article AI failed: %s",exc); article["analysis_error"]="AI analysis unavailable"
        return article
    except Exception as exc:
        log.info("Article extraction failed: %s",exc); article["text_access"]="metadata_only"; return article

async def gdelt_articles(client,ticker,company,start,end):
    global _gdelt_last_call
    async with _gdelt_lock:
        wait = 5.0 - (time.monotonic() - _gdelt_last_call)
        if wait > 0: await asyncio.sleep(wait)
        _gdelt_last_call = time.monotonic()
    params={"query":f'"{company}" ({ticker}) earnings',"mode":"ArtList","format":"json","maxrecords":"8","sort":"DateDesc","startdatetime":start.strftime("%Y%m%d000000"),"enddatetime":end.strftime("%Y%m%d235959")}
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

async def build_event(client,item,today):
    ticker=str(item.get("symbol") or "").upper()
    try: earnings_day=date.fromisoformat(str(item.get("date"))[:10])
    except Exception: return None
    if not ticker or earnings_day>today or earnings_day<today-timedelta(days=6): return None
    headers={"X-Finnhub-Token":FINNHUB_API_KEY}
    try: profile=await get_json(client,"https://finnhub.io/api/v1/stock/profile2",{"symbol":ticker},headers)
    except Exception as exc: log.info("Profile failed for %s: %s",ticker,exc); return None
    cap=int(float(profile.get("marketCapitalization") or 0)*1_000_000)
    if cap<=CAP_FLOOR:
        log.info("Market-cap screen excluded %s: Finnhub reports USD %.2fB (minimum is strictly above USD 200B)", ticker, cap/1_000_000_000)
        return None
    log.info("Market-cap screen accepted %s: %s, USD %.2fB", ticker, profile.get("name") or ticker, cap/1_000_000_000)
    company=profile.get("name") or ticker
    start=earnings_day+timedelta(days=1); articles=[]
    if start<=today:
        try:
            rows=await get_json(client,"https://finnhub.io/api/v1/company-news",{"symbol":ticker,"from":start.isoformat(),"to":today.isoformat()},headers)
            for x in rows if isinstance(rows,list) else []:
                published=datetime.fromtimestamp(int(x.get("datetime",0)),timezone.utc) if x.get("datetime") else None
                if published and published.date()>earnings_day:
                    articles.append({"headline":x.get("headline",""),"source":x.get("source","Finnhub"),"url":x.get("url",""),"published_at":published.isoformat(),"summary":x.get("summary",""),"provider":"Finnhub","company":company,"ticker":ticker})
        except Exception as exc: log.warning("Finnhub news unavailable for %s: %s",ticker,exc)
        if len(articles)<3: articles += await gdelt_articles(client,ticker,company,start,today)
    unique={}
    for a in articles:
        key=(re.sub(r"\W+","",a.get("headline","").lower()) or a.get("url","").split("?")[0].rstrip("/"))
        if key: unique.setdefault(key,a)
    analyzed=[]
    for a in list(unique.values())[:8]: analyzed.append(await read_article(client,a))
    usable=[a for a in analyzed if a.get("analysis")]
    synthesis=None
    if usable and GEMINI_API_KEY:
        evidence=[{"publisher":a["source"],"headline":a["headline"],"analysis":a["analysis"]} for a in usable]
        try:
            synthesis=await gemini(client,f"""Synthesize post-earnings coverage for {company} ({ticker}). Treat distinct publishers as separate sources, do not overweight syndicated duplicates. Separate media sentiment from financial surprise. Use only evidence. JSON keys: executive_summary, media_consensus (bullish|bearish|mixed|neutral), sentiment_score (-1 to 1), confidence (0 to 1), bullish_findings[], bearish_findings[], key_risks[], disagreements[], guidance_comparison (object with new_guidance, prior_guidance, analyst_expectations, assessment, evidence; use null when sources do not explicitly provide them), coverage_notes. Evidence: {json.dumps(evidence)}""")
        except Exception as exc: log.warning("Synthesis failed for %s: %s",ticker,exc)
    return {"ticker":ticker,"company":company,"earnings_date":earnings_day.isoformat(),"market_cap":cap,
      "market_cap_display":("USD "+str(round(cap/1e12,2))+"T") if cap>=1e12 else ("USD "+str(round(cap/1e9))+"B"),
      "eps_actual":item.get("epsActual"),"eps_estimate":item.get("epsEstimate"),
      "revenue_actual":item.get("revenueActual"),"revenue_estimate":item.get("revenueEstimate"),
      "expectations":{"eps":compare(item.get("epsActual"),item.get("epsEstimate")),"revenue":compare(item.get("revenueActual"),item.get("revenueEstimate")),"guidance":{"status":"not_available_from_calendar","note":"Only guidance explicitly found in accessible post-earnings articles is summarized separately."}},
      "articles":analyzed,"article_count":len(analyzed),"analyzed_article_count":len(usable),"synthesis":synthesis,
      "analysis_status":"analyzed" if synthesis else ("articles_found" if analyzed else "awaiting_articles"),
      "ai_configured":bool(GEMINI_API_KEY),"last_refreshed":datetime.now(timezone.utc).isoformat()}

def unpack(row):
    try: return json.loads(row.payload_json)
    except Exception: return {}

@router.get("/status")
def status():
    return {"finnhub_configured":bool(FINNHUB_API_KEY),"gemini_configured":bool(GEMINI_API_KEY),"gemini_model":GEMINI_MODEL,"market_cap_floor":CAP_FLOOR,"window_days":7,"article_policy":"Only post-announcement articles are included."}

@router.get("/dashboard")
def dashboard(session:Session=Depends(get_db)):
    cutoff=date.today()-timedelta(days=6)
    rows=session.scalars(select(EarningsNewsEvent).where(EarningsNewsEvent.earnings_date>=cutoff).order_by(EarningsNewsEvent.earnings_date.desc())).all()
    return {"events":[unpack(x) for x in rows],"count":len(rows),"window_start":cutoff.isoformat(),"window_end":date.today().isoformat(),"finnhub_configured":bool(FINNHUB_API_KEY),"gemini_configured":bool(GEMINI_API_KEY)}

@router.get("/historical")
def historical(session:Session=Depends(get_db)):
    cutoff=date.today()-timedelta(days=6)
    rows=session.scalars(select(EarningsNewsEvent).where(EarningsNewsEvent.earnings_date<cutoff).order_by(EarningsNewsEvent.earnings_date.desc()).limit(250)).all()
    events=[unpack(x) for x in rows]
    known={(x.get("ticker"),x.get("earnings_date")) for x in events}
    legacy_rows=session.execute(
        select(EarningsCall,Company,Transcript,SentimentResult)
        .join(Company,Company.id==EarningsCall.company_id)
        .outerjoin(Transcript,Transcript.earnings_call_id==EarningsCall.id)
        .outerjoin(SentimentResult,SentimentResult.transcript_id==Transcript.id)
        .where(EarningsCall.earnings_date<cutoff)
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
    if not FINNHUB_API_KEY: raise HTTPException(503,"Add FINNHUB_API_KEY to backend/.env, then restart the backend.")
    today=date.today(); start=today-timedelta(days=6)
    async with httpx.AsyncClient(timeout=20) as client:
        try:
            calendar=await get_json(client,"https://finnhub.io/api/v1/calendar/earnings",{"from":start.isoformat(),"to":today.isoformat()},{"X-Finnhub-Token":FINNHUB_API_KEY})
        except httpx.HTTPStatusError as exc: raise HTTPException(502,f"Finnhub returned HTTP {exc.response.status_code}; check plan access or rate limits.") from exc
        except Exception as exc: raise HTTPException(502,f"Finnhub earnings calendar failed: {exc}") from exc
        events=[]
        # Screen the calendar locally before making any per-company profile,
        # news, article-extraction, or Gemini requests.
        calendar_rows = calendar.get("earningsCalendar", []) if isinstance(calendar, dict) else []
        candidates = [
            item for item in calendar_rows
            if str(item.get("symbol") or "").upper() in MEGA_CAP_CANDIDATES
            and start.isoformat() <= str(item.get("date") or "")[:10] <= today.isoformat()
        ]
        log.info(
            "Earnings calendar screen: %d total rows, %d $200B+ candidates in the 7-day window",
            len(calendar_rows), len(candidates)
        )
        for item in candidates:
            try:
                event=await build_event(client,item,today)
                if not event: continue
                event_day=date.fromisoformat(event["earnings_date"])
                old=session.scalar(select(EarningsNewsEvent).where(EarningsNewsEvent.ticker==event["ticker"],EarningsNewsEvent.earnings_date==event_day))
                if old:
                    old.company_name=event["company"]; old.market_cap=event["market_cap"]; old.payload_json=json.dumps(event,ensure_ascii=False); old.updated_at=datetime.now(timezone.utc)
                else: session.add(EarningsNewsEvent(ticker=event["ticker"],company_name=event["company"],earnings_date=event_day,market_cap=event["market_cap"],payload_json=json.dumps(event,ensure_ascii=False)))
                events.append(event)
            except Exception: log.exception("Could not process calendar item %s",item.get("symbol"))
        session.commit()
    return {
        "events_refreshed":len(events),
        "calendar_rows":len(calendar_rows),
        "candidate_rows":len(candidates),
        "events":events,
        "ai_configured":bool(GEMINI_API_KEY),
        "message":(
            f"Refresh complete: {len(events)} qualifying event(s) from {len(calendar_rows)} calendar rows; "
            f"{len(candidates)} ticker(s) passed the candidate-universe screen. "
            "Market cap must be strictly above USD 200B. Events automatically move to Historical after seven days."
        )
    }
