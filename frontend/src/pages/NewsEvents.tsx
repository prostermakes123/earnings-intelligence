import { HowItWorks } from "../components/ui";
import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { searchSymbols } from "../lib/symbols";
import { Activity, Archive, CalendarDays, ExternalLink, Newspaper, RefreshCw, Search, Sparkles } from "lucide-react";
import { api } from "../lib/api";
import { useDebounced } from "../lib/hooks";
import { EarningsTabs, AIReportPanel, type AIReport } from "../components/EarningsExtras";

type Article = {
  headline: string; source: string; url: string; published_at?: string; text_access?: string;
  analysis?: { summary?: string; stance?: string; confidence?: number; bullish_points?: string[]; bearish_points?: string[]; key_claims?: string[]; reliability_notes?: string };
};
type PreEarnings = { last_refreshed?: string; analyzed_article_count: number; media_consensus?: string; sentiment_score?: number; executive_summary?: string; what_to_watch: string[] };
type ReactionWindow = { days: number; status: "complete" | "pending"; end_date?: string; return?: number; benchmark_return?: number | null; excess_return?: number | null };
type PriceReaction = { base_date: string; base_close: number; benchmark: string; windows: ReactionWindow[]; complete: boolean };
const pct=(v:number)=>`${v>0?"+":""}${(v*100).toFixed(2)}%`;
const signClass=(v?:number|null)=>v==null?"text-muted":v>0?"text-pos":v<0?"text-neg":"text-muted";
type AutoRefresh = { enabled: boolean; next_run?: string | null; last_run?: string | null; last_messages: string[] };
const toneClass=(t?:string)=>t==="bullish"?"text-pos":t==="bearish"?"text-neg":"text-neu";
const localTime=(iso:string)=>new Date(iso).toLocaleString(undefined,{weekday:"short",hour:"numeric",minute:"2-digit"});
export type NewsEvent = {
  ticker: string; company: string; earnings_date: string; market_cap_display: string; preview?: boolean; announcement_hour?: string; pre_earnings?: PreEarnings; price_reaction?: PriceReaction | null; legacy?: boolean; legacy_transcript_id?: number | null; legacy_is_demo?: boolean; legacy_sentiment?: {label:string;score:number;confidence:number} | null;
  expectations?: { eps?: {status:string;actual?:number;estimate?:number}; revenue?: {status:string;actual?:number;estimate?:number}; guidance?: {status:string;actual?:number;estimate?:number;note?:string} };
  article_count: number; analyzed_article_count: number; analysis_status: string; synthesis_stale?: boolean; synthesis_model?: string | null; synthesis_fallback?: boolean; articles: Article[]; ai_report?: AIReport;
  synthesis?: { executive_summary?: string; media_consensus?: string; sentiment_score?: number; confidence?: number; bullish_findings?: string[]; bearish_findings?: string[]; key_risks?: string[]; disagreements?: string[]; coverage_notes?: string; what_to_watch?: string[]; guidance_comparison?: { new_guidance?: string; prior_guidance?: string; analyst_expectations?: string; assessment?: string; evidence?: string } | null };
};
const HOUR_LABEL:Record<string,string>={bmo:" · before market open",amc:" · after market close",dmh:" · during market hours"};
export function money(value: number | undefined) { return value == null ? "Unavailable" : value.toLocaleString(undefined,{maximumFractionDigits:2}); }
// Revenue arrives in raw dollars; 63,613,000,000 reads better as 63.61B.
const big=(v?:number|null)=>v==null?"Unavailable":Math.abs(v)>=1e9?`${(v/1e9).toFixed(2)}B`:Math.abs(v)>=1e6?`${(v/1e6).toFixed(1)}M`:money(v);
const surprise=(a?:number|null,e?:number|null)=>a!=null&&e?(Number(a)-Number(e))/Math.abs(Number(e)):null;
const sentences=(xs:string[])=>xs.map(x=>{const t=x.trim();return /[.!?]$/.test(t)?t:`${t}.`;}).join(" ");
const SectionTitle=({children}:{children:React.ReactNode})=><h3 className="text-[14px] font-semibold text-ink">{children}</h3>;
function PriceReactionPanel({r,tone}:{r:PriceReaction;tone?:string}) {
  const day1=r.windows.find(w=>w.days===1)?.return;
  // A >2% move against the coverage's tone is worth calling out: media and market read the report differently.
  const disagree=day1!=null&&((tone==="bullish"&&day1<=-0.02)||(tone==="bearish"&&day1>=0.02));
  return <div className="space-y-2 border-b border-line-soft px-5 py-4">
    <div className="flex flex-wrap items-baseline justify-between gap-2"><SectionTitle>Share price after the report</SectionTitle><div className="text-[12px] text-faint">Measured from the {r.base_date} close of {money(r.base_close)}, the last close before the announcement</div></div>
    <div className="grid gap-y-3 sm:grid-cols-3 sm:divide-x sm:divide-line-soft">{r.windows.map(w=><div key={w.days} className="sm:px-4 sm:first:pl-0">
      <div className="text-[12px] text-muted">{w.days} trading day{w.days>1?"s":""} later</div>
      {w.status==="pending"||w.return==null?<><div className="figure mt-0.5 text-[22px] text-faint">Pending</div><div className="mt-0.5 text-[12px] text-faint">Not enough trading days yet</div></>:<>
        <div className={`figure mt-0.5 text-[22px] ${signClass(w.return)}`}>{pct(w.return)}</div>
        <div className="mt-1 text-[12px] text-faint">{w.excess_return==null?`${r.benchmark} unavailable`:<>vs {r.benchmark} <span className={signClass(w.excess_return)}>{pct(w.excess_return)}</span> ({r.benchmark} {pct(w.benchmark_return!)})</>} · to {w.end_date}</div></>}
    </div>)}</div>
    {disagree&&<p className="text-[12px] text-neu">Coverage reads {tone}, but the stock moved {pct(day1!)} the next day: the market and the media are reading this report differently.</p>}
  </div>;
}
function BeforeAfter({pre,post}:{pre:PreEarnings;post?:NewsEvent["synthesis"]}) {
  const shift=pre.sentiment_score!=null&&post?.sentiment_score!=null?post.sentiment_score-pre.sentiment_score:null;
  const box=(label:string,body:React.ReactNode,note?:string,cls="")=><div className="sm:px-4 sm:first:pl-0"><div className="text-[12px] text-muted">{label}</div><div className={`mt-0.5 text-[15px] font-semibold capitalize ${cls}`}>{body}</div>{note&&<div className="mt-0.5 text-[12px] text-faint">{note}</div>}</div>;
  const tone=(t?:string,v?:number)=>t?`${t}${v==null?"":` · ${v>0?"+":""}${v.toFixed(2)} (−1 to +1)`}`:"Not analyzed";
  return <div className="space-y-2 border-b border-line-soft px-5 py-4">
    <SectionTitle>Media tone before and after</SectionTitle>
    <div className="grid gap-y-3 sm:grid-cols-3 sm:divide-x sm:divide-line-soft">
      {box("Pre-earnings coverage",tone(pre.media_consensus,pre.sentiment_score),pre.last_refreshed?`As of ${pre.last_refreshed.slice(0,10)} · ${pre.analyzed_article_count} articles analyzed`:undefined,toneClass(pre.media_consensus))}
      {box("Post-earnings coverage",tone(post?.media_consensus,post?.sentiment_score),undefined,toneClass(post?.media_consensus))}
      {box("Sentiment shift",shift==null?"Not available":`${shift>0?"+":""}${shift.toFixed(2)}`,shift==null?"Needs an AI synthesis before and after.":Math.abs(shift)<0.1?"Tone held roughly steady":shift>0?"Coverage turned more positive":"Coverage turned more negative",shift==null||Math.abs(shift)<0.1?"text-muted":shift>0?"text-pos":"text-neg")}
    </div>
    {pre.what_to_watch.length>0&&<p className="max-w-[90ch] pt-1 text-[13px] leading-relaxed text-muted"><b className="font-medium text-ink">What coverage said to watch beforehand:</b> {sentences(pre.what_to_watch)}</p>}
  </div>;
}
export function EventCard({event}:{event:NewsEvent}) {
  const s=event.synthesis;
  const tone=s?.media_consensus==="bullish"?"text-pos":s?.media_consensus==="bearish"?"text-neg":"text-neu";
  // Long findings lists and article summaries start collapsed; the verdict strip above carries the read.
  const [more,setMore]=useState(false);
  const bulls=s?.bullish_findings??[], bears=[...(s?.bearish_findings??[]),...(s?.key_risks??[])], arts=event.articles??[];
  const cut=(xs:string[])=>more?xs:xs.slice(0,3);
  const hidden=(more?0:Math.max(0,bulls.length-3)+Math.max(0,bears.length-3)+Math.max(0,arts.length-3));
  return <article className="panel overflow-hidden">
    <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line-soft px-5 py-4">
      <div className="min-w-0">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1"><span className="figure text-[22px] text-accent">{event.ticker}</span><h2 className="text-[17px] font-semibold text-ink">{event.company}</h2><span className="text-[13px] text-faint">{event.market_cap_display}</span></div>
        <div className="mt-1.5 flex items-center gap-2 text-[13px] text-muted"><CalendarDays size={13}/> {event.preview?(event.earnings_date?`Reports ${event.earnings_date}${HOUR_LABEL[event.announcement_hour??""]??""}`:"No report date announced"):`Earnings ${event.earnings_date}`}</div>
      </div>
      <div className="text-right"><div className="text-[12px] text-faint">News analysis</div><div className="mt-1 text-[12px] font-semibold text-ink">{event.analysis_status==="legacy_transcript_archived"?"Legacy transcript archived":event.analysis_status==="analyzed"?"AI analyzed":event.analysis_status==="articles_found"?"Articles found · AI pending":"Awaiting articles"}</div><div className="mt-1 text-[12px] text-faint">{event.article_count} articles · {event.analyzed_article_count} analyzed</div></div>
    </div>
    <div className="grid gap-y-4 border-b border-line-soft px-5 py-4 sm:grid-cols-3 sm:divide-x sm:divide-line-soft">
      {(["eps","revenue","guidance"] as const).map(key=>{
        const v=event.expectations?.[key];
        const label=key==="eps"?(event.preview?"EPS consensus":"EPS vs consensus"):key==="revenue"?(event.preview?"Revenue consensus":"Revenue vs consensus"):(event.preview?"Guidance expectations":"Forward guidance");
        const fmt=key==="revenue"?big:money;
        const sp=surprise(v?.actual,v?.estimate);
        const cls=v?.status==="beat"?"text-pos":v?.status==="miss"?"text-neg":"text-muted";
        let body:React.ReactNode;
        if(key==="guidance"){
          const text=v?.status==="not_available_from_calendar"?(s?.guidance_comparison?.assessment??"Not found in sources"):v?.status==="upcoming"?"Not reported yet":(v?.status??"Unavailable");
          body=<><div className="mt-0.5 text-[14px] font-medium leading-snug text-ink">{text}</div>{s?.guidance_comparison&&<div className="mt-1 text-[12.5px] leading-relaxed text-muted">{[s.guidance_comparison.new_guidance,s.guidance_comparison.prior_guidance,s.guidance_comparison.analyst_expectations].filter(Boolean).join(" ")}</div>}</>;
        }else if(v?.status==="upcoming"){
          body=<><div className="figure mt-0.5 text-[30px] leading-tight text-ink">{v.estimate==null?"None":fmt(v.estimate)}</div><div className="text-[12px] text-faint">{v.estimate==null?"No consensus available":"Not reported yet"}</div></>;
        }else if(!v||v.status==="unavailable"){
          body=<div className="figure mt-0.5 text-[30px] leading-tight text-faint">Unavailable</div>;
        }else{
          body=<><div className={`figure mt-0.5 text-[30px] leading-tight ${cls}`}>{sp==null?v.status:`${sp>0?"+":""}${(sp*100).toFixed(1)}%`}</div><div className="text-[12.5px] text-muted"><span className={`font-medium capitalize ${cls}`}>{v.status}</span>: {fmt(v.actual)} reported, {fmt(v.estimate)} expected</div></>;
        }
        return <div key={key} className="min-w-0 sm:px-4 sm:first:pl-0"><div className="text-[12px] text-muted">{label}</div>{body}</div>;
      })}
    </div>
    {event.price_reaction&&!event.preview&&<PriceReactionPanel r={event.price_reaction} tone={s?.media_consensus}/>}
    {event.pre_earnings&&!event.preview&&<BeforeAfter pre={event.pre_earnings} post={s}/>}
    {event.legacy?<div className="space-y-2 px-4 py-4"><div className="text-[12px] font-semibold text-accent">Preserved legacy transcript analysis</div><p className="text-[12px] leading-relaxed text-muted">This record was carried over from the previous transcript-based system. It has not been converted into article sentiment.</p>{event.legacy_sentiment&&<p className="text-[12px] text-ink">Previous transcript sentiment: <b>{event.legacy_sentiment.label}</b> · score {event.legacy_sentiment.score.toFixed(2)} · confidence {Math.round(event.legacy_sentiment.confidence*100)}% {event.legacy_is_demo?"· DEMO fixture":""}</p>}{event.legacy_transcript_id&&<a href={`/results/${event.legacy_transcript_id}`} className="inline-flex text-[12px] font-medium text-accent hover:underline">Open archived transcript analysis ↗</a>}</div>:s?<div className="space-y-3 px-5 py-4">
      <div className="flex flex-wrap items-baseline gap-2"><Sparkles size={14} className="self-center text-accent"/><SectionTitle>{event.preview?"What coverage expects":"What coverage says"}</SectionTitle><span className={`ml-auto text-[13px] font-medium capitalize ${tone}`}>{s.media_consensus??"Unrated"} tone{s.sentiment_score==null?"":` · score ${s.sentiment_score>0?"+":""}${s.sentiment_score.toFixed(2)} on a −1 to +1 scale`}</span></div>
      <p className="max-w-[70ch] text-[14px] leading-relaxed text-ink">{s.executive_summary}</p>
      <div className="grid gap-3 md:grid-cols-2">
        <div><div className="mb-1 text-[13px] font-semibold text-pos">{event.preview?"Bull case":"Bullish findings"}</div><ul className="list-disc space-y-1 pl-4 text-[13px] leading-relaxed text-muted">{cut(bulls).map((x,i)=><li key={i}>{x}</li>)}</ul></div>
        <div><div className="mb-1 text-[13px] font-semibold text-neg">{event.preview?"Bear case and risks":"Bearish findings and risks"}</div><ul className="list-disc space-y-1 pl-4 text-[13px] leading-relaxed text-muted">{cut(bears).map((x,i)=><li key={i}>{x}</li>)}</ul></div>
      </div>
      {s.what_to_watch?.length ? <p className="max-w-[75ch] text-[13px] leading-relaxed text-muted"><b className="font-medium text-ink">What to watch:</b> {sentences(s.what_to_watch)}</p>:null}
      {s.disagreements?.length ? <p className="max-w-[75ch] text-[13px] leading-relaxed text-muted"><b className="font-medium text-ink">Where publishers disagree:</b> {sentences(s.disagreements)}</p>:null}
      {event.synthesis_fallback&&<p className="text-[12px] text-faint" title={event.synthesis_model??undefined}>Synthesis written by the backup model because the main model's quota was used up. It is redone with the main model on a later refresh.</p>}
      {event.synthesis_stale&&<p className="text-[12px] text-neu">This synthesis predates the newest analyzed articles. It will update on the next refresh once Gemini is available.</p>}
      <p className="text-[12px] text-faint">Confidence {s.confidence==null?"not reported":`${Math.round(s.confidence*100)}%`} · {event.preview?"Tone of coverage ahead of the report. No results have been reported yet.":"Media sentiment is separate from the EPS/revenue surprise."}</p>
    </div>:<div className="px-4 py-3 text-[12px] text-muted">{event.article_count?"Articles were found, but AI synthesis is not available yet. Configure Gemini and refresh.":event.preview?"No pre-earnings articles from the last seven days were found in the connected feeds.":"No qualifying post-announcement articles were found in the connected feeds."}</div>}
    {!event.preview&&!event.legacy&&<AIReportPanel ticker={event.ticker} earningsDate={event.earnings_date} initial={event.ai_report}/>}
    <div className="border-t border-line-soft px-5 py-4">
      <div className="mb-2 flex items-center gap-2"><Newspaper size={14} className="text-faint"/><SectionTitle>Articles read</SectionTitle></div>
      {event.legacy?<p className="text-[12px] text-faint">Legacy transcript record. No article collection was performed for this historical item.</p>:arts.length?<div className="space-y-2">{(more?arts:arts.slice(0,3)).map((a,i)=><div key={a.url||i} className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><div className="text-[13.5px] font-medium text-ink">{a.url?<a href={a.url} target="_blank" rel="noreferrer" className="hover:text-accent hover:underline">{a.headline||"Untitled article"}<ExternalLink size={12} className="ml-1 inline align-[-1px] text-faint" aria-hidden/><span className="sr-only"> (opens in a new tab)</span></a>:(a.headline||"Untitled article")}</div><div className="mt-0.5 text-[12px] text-faint">{a.source}{a.text_access==="full_text_extracted"?"":a.text_access==="limited_or_paywalled"?" · Limited / possibly paywalled":" · Metadata only"}</div>{more&&a.analysis?.summary&&<p className="mt-1 text-[12px] leading-relaxed text-muted">{a.analysis.summary}</p>}</div></div>)}</div>:<p className="text-[12px] text-faint">No article links are stored for this event yet.</p>}
      {(hidden>0||more||arts.some(a=>a.analysis?.summary))&&<button type="button" aria-expanded={more} onClick={()=>setMore(m=>!m)} className="mt-3 text-[13px] font-medium text-accent hover:underline">{more?"Show less":hidden>0?`Show all findings and article summaries (${hidden} more items)`:"Show article summaries"}</button>}
    </div>
  </article>;
}
type Screen = { ticker: string; company: string; market_cap: number; currency: string; reason?: string };
type RefreshResult = {
  message: string; market_cap_floor: number; calendar_rows: number; tickers_screened: number; profile_requests: number;
  accepted_count: number; rejected_count: number; unverified_count: number; events_refreshed: number;
  accepted: Screen[]; unverified: Screen[]; rejected: Screen[]; failed: {ticker:string;error:string}[];
};
const capText=(s:Screen)=>s.market_cap?`${s.currency} ${(s.market_cap/1e9).toFixed(1)}B`:"no cap";
function RefreshSummary({r}:{r:RefreshResult}) {
  const stats:[string,number][]=[["Calendar rows",r.calendar_rows],["Companies screened",r.tickers_screened],[`$${r.market_cap_floor/1e9}B+ market cap`,r.accepted_count],["At or below",r.rejected_count],["Unverified",r.unverified_count]];
  return <div className="panel space-y-2 p-3">
    <div className="text-[12px] font-semibold text-accent">Last refresh</div>
    <p className="text-[12px] leading-relaxed text-ink">{r.message}</p>
    <div className="flex flex-wrap gap-x-5 gap-y-1 text-[12px] text-muted">{stats.map(([k,v])=><span key={k}>{k} <b className="num text-ink">{v}</b></span>)}<span>Live profile lookups <b className="num text-ink">{r.profile_requests}</b> (rest cached)</span></div>
    {r.accepted.length>0&&<p className="text-[12px] text-muted"><b className="text-pos">Qualified:</b> {r.accepted.map(s=>`${s.ticker} (${capText(s)})`).join(" · ")}</p>}
    {r.rejected.length>0&&<p className="text-[12px] text-muted"><b className="text-ink">Largest excluded:</b> {r.rejected.slice(0,5).map(s=>`${s.ticker} (${capText(s)})`).join(" · ")}</p>}
    {r.unverified.length>0&&<p className="text-[12px] text-neu"><b>Could not verify:</b> {r.unverified.map(s=>`${s.ticker} — ${s.reason}`).join(" · ")}</p>}
    {r.failed.length>0&&<p className="text-[12px] text-neg"><b>News collection failed:</b> {r.failed.map(f=>`${f.ticker} — ${f.error}`).join(" · ")}</p>}
  </div>;
}
type SymbolHit = { symbol: string; name: string; type: string };
type SearchedEvent = NewsEvent & { next_report_found?: boolean; lookahead_days?: number; cached?: boolean; last_refreshed?: string };

/** Pre-earnings analysis for any US stock, outside the mega-cap screen. */
function StockSearch() {
  const [q, setQ] = useState("");
  const dq = useDebounced(q.trim(), 300);
  const [hits, setHits] = useState<SymbolHit[]>([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState("");
  const [result, setResult] = useState<SearchedEvent | null>(null);
  useEffect(() => {
    if (!dq) { setHits([]); return; }
    let alive = true;
    searchSymbols(dq)
      .then((r) => { if (alive) setHits(r); })
      .catch(() => { if (alive) setHits([]); });
    return () => { alive = false; };
  }, [dq]);
  async function analyze(raw: string, refresh = false) {
    const ticker = raw.trim().toUpperCase();
    if (!ticker) return;
    setOpen(false); setQ(ticker); setBusy(ticker); setErr("");
    try { setResult(await api.post<SearchedEvent>(`/news/analyze/${encodeURIComponent(ticker)}${refresh ? "?refresh=true" : ""}`)); }
    catch (e) { setErr(e instanceof Error ? e.message : "Analysis failed."); }
    finally { setBusy(null); }
  }
  const initial = useSearchParams()[0].get("ticker")?.toUpperCase() ?? ""; // deep link from a company tab
  useEffect(() => { if (initial) void analyze(initial); }, [initial]); // eslint-disable-line react-hooks/exhaustive-deps
  function submit(e: FormEvent) {
    e.preventDefault();
    const typed = q.trim().toUpperCase();
    // A company name ("nike") resolves to the top match; an exact ticker is used as typed.
    void analyze(hits.length && !hits.some((h) => h.symbol === typed) ? hits[0].symbol : typed);
  }
  return <section className="panel px-5 py-5">
    <h2 className="text-[17px] font-semibold text-ink">Look up any US stock</h2>
    <p className="mt-1 max-w-[75ch] text-[13.5px] leading-relaxed text-muted">Any market cap. You get the next scheduled report within six months, the consensus estimates, and an AI read of the past week of news. Nothing here is a reported result.</p>
    <form onSubmit={submit} className="mt-4 flex max-w-2xl gap-2">
      <div className="relative flex-1">
        <Search size={16} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-faint" />
        <input value={q} onChange={(e) => { setQ(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)}
          placeholder="Ticker or company, e.g. NKE or Palantir" aria-label="Search US stocks" autoComplete="off"
          className="h-12 w-full rounded-md border border-line bg-base pl-10 pr-3 text-[16px] text-ink placeholder:text-faint focus-ring" />
        {open && hits.length > 0 && <ul role="listbox" className="absolute z-20 mt-1 w-full overflow-hidden rounded-lg border border-line bg-surface shadow-xl">
          {hits.map((h) => <li key={h.symbol} role="option" aria-selected={false}>
            <button type="button" onMouseDown={(e) => { e.preventDefault(); void analyze(h.symbol); }}
              className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-[13.5px] hover:bg-white/[0.05]">
              <span className="num w-16 font-semibold text-accent">{h.symbol}</span><span className="min-w-0 flex-1 truncate text-muted">{h.name}</span><span className="text-[12px] text-faint">{h.type}</span>
            </button></li>)}
        </ul>}
      </div>
      <button type="submit" disabled={!!busy || !q.trim()} className="inline-flex h-12 items-center gap-2 rounded-full border border-accent bg-accent px-5 text-[14px] font-semibold text-[#000000] hover:bg-accent-light disabled:opacity-60">
        <Sparkles size={13} className={busy ? "animate-pulse" : ""} />{busy ? "Analyzing…" : "Analyze"}</button>
    </form>
    {busy && <p className="mt-3 text-[12px] text-muted">Analyzing {busy}: reading up to 8 recent articles with Gemini. Usually under a minute; longer when Gemini is busy.</p>}
    {err && <div className="mt-3 rounded-lg border border-neg/30 bg-neg/5 px-3 py-2 text-[12px] text-neg">{err}</div>}
    {result && !busy && <div className="mt-3 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-faint">
        <span>{result.next_report_found ? "" : `No earnings report scheduled in the next ${result.lookahead_days ?? 180} days. `}
          {result.last_refreshed ? `Analyzed ${localTime(result.last_refreshed)}${result.cached ? " (cached for an hour)" : ""}.` : ""}</span>
        <button type="button" onClick={() => void analyze(result.ticker, true)} className="inline-flex items-center gap-1 text-muted hover:text-ink"><RefreshCw size={11} /> Re-run analysis</button>
      </div>
      <EventCard event={result} />
    </div>}
  </section>;
}

export function NewsEventsPage({historical=false,upcoming=false}:{historical?:boolean;upcoming?:boolean}) {
  const [lastRefresh,setLastRefresh]=useState<RefreshResult|null>(null);
  const [events,setEvents]=useState<NewsEvent[]>([]);
  const [loading,setLoading]=useState(true);
  const [refreshing,setRefreshing]=useState(false);
  const [error,setError]=useState("");
  const [query,setQuery]=useState("");
  const [status,setStatus]=useState<{finnhub_configured:boolean;gemini_configured:boolean;gemini_model?:string;gemini_article_model?:string;auto_refresh?:AutoRefresh}|null>(null);
  async function load(){setLoading(true);setError("");try{const [data,st]=await Promise.all([api.get<{events:NewsEvent[]}>(historical?"/news/historical":upcoming?"/news/upcoming":"/news/dashboard"),api.get<typeof status>("/news/status")]);setEvents(data.events??[]);setStatus(st);}catch(e){setError(e instanceof Error?e.message:"Could not load earnings news.");}finally{setLoading(false);}}
  async function refresh(){setRefreshing(true);setError("");try{setLastRefresh(await api.post<RefreshResult>(upcoming?"/news/upcoming/refresh":"/news/refresh"));await load();}catch(e){setError(e instanceof Error?e.message:"Refresh failed.");}finally{setRefreshing(false);}}
  useEffect(()=>{setLastRefresh(null);void load();},[historical,upcoming]);
  const shown=query?events.filter(e=>`${e.ticker} ${e.company}`.toLowerCase().includes(query.toLowerCase())):events;
  return <div className="space-y-5 animate-fade-up">
    <div className="flex flex-wrap items-end justify-between gap-3"><div><h1 className="font-display text-[28px] font-semibold leading-tight tracking-tight text-ink">{historical?"Earnings archive":upcoming?"Upcoming earnings":"Recent earnings"}</h1><p className="mt-1.5 max-w-[60ch] text-[14px] leading-relaxed text-muted">{historical?"Past earnings events and their saved article coverage and AI reports.":upcoming?"Companies worth $300B+ scheduled to report in the next seven days, with AI sentiment on coverage from the past week. Nothing here is a reported result. (Recent results use a $200B+ cut-off; upcoming uses $300B+ to keep the preview list to the largest names.)":"Companies worth $200B+ that reported in the last seven days. Coverage is limited to articles published after the announcement."}</p></div>{!historical&&<button onClick={()=>void refresh()} disabled={refreshing} className="inline-flex h-9 items-center gap-2 rounded-full border border-line px-4 text-[13px] font-semibold text-ink hover:bg-white/[0.06] disabled:opacity-60"><RefreshCw size={13} className={refreshing?"animate-spin":""}/>{refreshing?"Refreshing…":upcoming?"Refresh upcoming earnings":"Refresh earnings & news"}</button>}</div>
    <EarningsTabs/>
    {!historical&&<HowItWorks steps={upcoming?[
      "The calendar lists companies above the upcoming market-cap floor that report in the next seven days.",
      "Coverage from the past week is collected; articles are read in full where the publisher allows it, otherwise they are labelled limited or metadata-only.",
      "Gemini summarizes what coverage expects. Nothing here is a reported result.",
    ]:[
      "Companies above the market-cap floor that reported in the last seven days are picked up from the earnings calendar.",
      "EPS and revenue are compared with consensus to call a beat or miss. That call never depends on media tone.",
      "Only articles published after the announcement are collected. Each is read in full where the publisher allows it, and limited or metadata-only articles are labelled as such.",
      "Gemini rates each article and writes the overall read. Media sentiment is reported separately from the results.",
      "The price reaction is measured from the last close before the announcement and compared with SPY.",
    ]}/>}
    {!historical&&status&&(status.finnhub_configured&&status.gemini_configured
      ?<p className="text-[12px] text-faint" title={`Finnhub: calendar, market caps, results and news. Gemini: article analysis${status.gemini_article_model?` (${status.gemini_article_model})`:""} and the overall read${status.gemini_model?` (${status.gemini_model})`:""}.`}><span className="text-pos">●</span> Sources connected. Everything shown comes from real coverage; nothing is synthetic.</p>
      :<p className="text-[13px] text-warn">{!status.finnhub_configured&&"Add a Finnhub API key for the earnings calendar, results and news. "}{!status.gemini_configured&&"Add a Gemini API key for article analysis."}</p>)}
    {!historical&&status?.auto_refresh&&<p className="text-[12px] text-faint" title={status.auto_refresh.last_messages.join(" | ")}>{status.auto_refresh.enabled?<>Updates automatically twice a day while the backend runs{status.auto_refresh.last_run?`; last ran ${localTime(status.auto_refresh.last_run)}`:""}{status.auto_refresh.next_run?`, next ${localTime(status.auto_refresh.next_run)}`:""}.</>:"Auto-refresh is off (it needs FINNHUB_API_KEY, and ECI_AUTO_REFRESH must not be 0)."}</p>}
    {upcoming&&<StockSearch/>}
    {error&&<div className="rounded-lg border border-neg/30 bg-neg/5 px-3 py-3 text-[12px] text-neg">{error}</div>}
    {refreshing&&<div className="panel p-3 text-[12px] text-muted">Screening every company in the earnings calendar against live Finnhub market caps. The first refresh can take a few minutes (Finnhub allows 60 requests per minute); later refreshes use cached market caps.</div>}
    {!historical&&!refreshing&&lastRefresh&&<RefreshSummary r={lastRefresh}/>}
    {loading?<div className="panel p-8 text-center text-[12px] text-muted">Loading earnings events…</div>:events.length?<div className="space-y-3">{historical&&<input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search ticker or company" aria-label="Search historical earnings" className="w-64 rounded-md border border-line bg-base/60 px-3 py-1.5 text-[12px] text-ink placeholder:text-faint focus-ring"/>}{shown.map((event)=><EventCard key={event.ticker+event.earnings_date} event={event}/>)}</div>:<div className="panel p-8 text-center"><div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border border-line bg-white/[0.03] text-faint">{historical?<Archive size={18}/>:<Activity size={18}/>}</div><h2 className="mt-3 text-[14px] font-semibold text-ink">{historical?"No historical events yet":lastRefresh?(upcoming?"No qualifying companies report this week":"No qualifying companies this week"):"No earnings events loaded"}</h2><p className="mx-auto mt-1 max-w-lg text-[12px] leading-relaxed text-muted">{historical?"Once events age out of the seven-day dashboard window, they will appear here automatically.":lastRefresh&&upcoming?"The refresh completed, but no company scheduled to report in the next seven days has a verified market cap of $300B+. See the screening summary above.":lastRefresh?"The refresh completed, but no company that reported in the last seven days has a verified market cap of $200B+. See the screening summary above.":(upcoming?"Select Refresh upcoming earnings to screen next week's calendar.":"Configure your Finnhub key, then select Refresh earnings & news. Only real earnings events and verified article sources will be stored.")}</p></div>}
    <p className="text-[12px] leading-relaxed text-faint">Paywalled or inaccessible articles are labelled metadata-only or limited and are never treated as full-text analysis.</p>
  </div>;
}
