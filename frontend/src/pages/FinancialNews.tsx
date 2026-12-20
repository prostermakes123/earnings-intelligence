import { useState } from "react";
import { Sparkles } from "lucide-react";
import { api } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { cn } from "../lib/format";
import { Button, Input, PageHeader } from "../components/ui";
import { Card, ErrorBox, Note, Unavailable, useAction } from "../components/fi";

interface Analysis { what_happened: string; why_it_matters: string; affected: { companies: string[]; sectors: string[] }; metrics_affected: string[];
  what_to_monitor: string[]; sentiment: string; event_timing: string | null; confidence: string }
interface Article { id: number; headline: string; summary: string; source: string; url: string; categories: string[]; tickers: string[];
  published_at: string; sentiment: { label: string; score: number; method: string }; analysis: Analysis | null; analysis_model: string | null }
interface Feed { articles: Article[]; categories: string[]; warnings: string[]; notes: string }
interface Digest { summary: string; themes: { theme: string; detail: string; items: number[] }[]; watch_next: string[]; model: string; label: string;
  articles: { n: number; headline: string; url: string; source: string }[] }

const LABELS: Record<string, string> = { all: "All", general: "General market", company: "Company", technology: "Technology", financials: "Financial services",
  consumer: "Consumer & retail", energy: "Energy", healthcare: "Healthcare", fed: "Federal Reserve", macro: "Macroeconomics", earnings: "Earnings" };

function ArticleCard({ a, onAnalyzed }: { a: Article; onAnalyzed: (a: Article) => void }) {
  const { busy, error, run } = useAction();
  const s = a.analysis;
  return (
    <article className="border-b border-line-soft px-4 py-3 last:border-0">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[10.5px] text-faint">
        <span className="font-medium text-muted">{a.source}</span>
        <span title="Publication time">Published {new Date(a.published_at).toLocaleString()}</span>
        <span className={cn(a.sentiment.label === "positive" ? "text-pos" : a.sentiment.label === "negative" ? "text-neg" : "text-muted")} title={a.sentiment.method}>
          {a.sentiment.label} ({a.sentiment.score.toFixed(2)})</span>
        {a.categories.map((c) => <span key={c} className="rounded border border-line px-1">{LABELS[c] ?? c}</span>)}
        {a.tickers.map((t) => <span key={t} className="num rounded bg-white/[0.05] px-1 text-ink">{t}</span>)}
      </div>
      <a href={a.url} target="_blank" rel="noreferrer" className="mt-1 block text-[13px] font-medium text-ink hover:text-accent">{a.headline}</a>
      {a.summary && <p className="mt-1 line-clamp-2 text-[12px] text-muted">{a.summary}</p>}
      {s ? (
        <div className="mt-2 grid gap-1.5 rounded-md border border-line-soft bg-base/40 p-2.5 text-[11.5px] md:grid-cols-2">
          <p><b className="text-ink">What happened: </b><span className="text-muted">{s.what_happened}</span></p>
          <p><b className="text-ink">Why it matters: </b><span className="text-muted">{s.why_it_matters}</span></p>
          <p><b className="text-ink">Affected: </b><span className="text-muted">{[...(s.affected?.companies ?? []), ...(s.affected?.sectors ?? [])].join(", ") || "—"}</span></p>
          <p><b className="text-ink">Metrics affected: </b><span className="text-muted">{s.metrics_affected?.join(", ") || "—"}</span></p>
          <p className="md:col-span-2"><b className="text-ink">Monitor next: </b><span className="text-muted">{s.what_to_monitor?.join(" · ") || "—"}</span></p>
          <p className="text-[10.5px] text-faint md:col-span-2">AI analysis ({a.analysis_model}) of the headline and provider summary only · AI sentiment {s.sentiment} · confidence {s.confidence}
            {s.event_timing ? ` · event timing stated: ${s.event_timing}` : " · event time not stated"}</p>
        </div>
      ) : (
        <button type="button" disabled={busy} onClick={() => void run(async () => onAnalyzed(await api.post<Article>(`/feed/${a.id}/analyze`)))}
          className="mt-1.5 flex items-center gap-1 text-[11px] text-accent hover:underline disabled:opacity-50"><Sparkles size={11} /> {busy ? "Analyzing…" : "Explain with AI"}</button>
      )}
      <ErrorBox message={error} />
    </article>
  );
}

export default function FinancialNews() {
  const [category, setCategory] = useState("all");
  const [ticker, setTicker] = useState("");
  const [q, setQ] = useState("");
  const dq = useDebounced(q, 400), dt = useDebounced(ticker, 600);
  const params = new URLSearchParams({ limit: "80", ...(category !== "all" ? { category } : {}), ...(dt ? { ticker: dt } : {}), ...(dq ? { q: dq } : {}) });
  const feed = useApi<Feed>(`/feed?${params}`);
  const [overrides, setOverrides] = useState<Record<number, Article>>({});
  const [digest, setDigest] = useState<Digest | null>(null);
  const d = useAction();
  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Markets" title="Financial News" description="Market and company news from Finnhub, deduplicated and tagged by sector and topic. AI explanations are generated on request."
        actions={<Button size="sm" loading={d.busy} onClick={() => void d.run(async () => setDigest(await api.post<Digest>(`/feed/digest${category !== "all" ? `?category=${category}` : ""}`)))}><Sparkles size={13} /> Summarize last 2 days</Button>} />
      <div className="flex flex-wrap items-center gap-2">
        {["all", ...(feed.data?.categories ?? Object.keys(LABELS).slice(1))].map((c) => (
          <button key={c} type="button" onClick={() => setCategory(c)} className={cn("rounded-full border px-2.5 py-1 text-[11.5px]", c === category ? "border-accent bg-accent/10 text-ink" : "border-line text-muted hover:text-ink")}>{LABELS[c] ?? c}</button>
        ))}
        <Input value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} placeholder="Ticker" aria-label="Filter by ticker" className="ml-auto w-24 py-1" />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search headlines" aria-label="Search news" className="w-52 py-1" />
      </div>
      <ErrorBox message={d.error ?? feed.error} />
      {feed.data?.warnings.map((w) => <ErrorBox key={w} message={w} />)}
      {digest && (
        <Card title="AI digest" subtitle={`${digest.label} · ${digest.model}`} action={<button type="button" onClick={() => setDigest(null)} className="text-[11px] text-muted">Close</button>}>
          <p className="text-[12.5px] text-ink">{digest.summary}</p>
          <div className="mt-2 space-y-1.5">{(digest.themes ?? []).map((t) => (
            <p key={t.theme} className="text-[12px]"><b className="text-ink">{t.theme}: </b><span className="text-muted">{t.detail}</span>{" "}
              {(t.items ?? []).map((n) => { const a = digest.articles.find((x) => x.n === n); return a ? <a key={n} href={a.url} target="_blank" rel="noreferrer" className="num text-[10.5px] text-accent">[{n}]</a> : null; })}</p>
          ))}</div>
          {(digest.watch_next?.length ?? 0) > 0 && <p className="mt-2 text-[12px] text-muted"><b className="text-ink">Watch next: </b>{digest.watch_next!.join(" · ")}</p>}
        </Card>
      )}
      <Card bodyClass="p-0">
        {feed.loading && !feed.data ? <div className="skeleton m-4 h-60 rounded" /> : feed.data?.articles.length ? (
          feed.data.articles.map((a) => <ArticleCard key={a.id} a={overrides[a.id] ?? a} onAnalyzed={(x) => setOverrides((o) => ({ ...o, [x.id]: x }))} />)
        ) : <div className="p-4"><Unavailable>No articles match these filters.</Unavailable></div>}
      </Card>
      <Note>{feed.data?.notes} Sentiment labels are a fast lexicon score of the headline and provider summary, separate from the AI explanation.</Note>
    </div>
  );
}
