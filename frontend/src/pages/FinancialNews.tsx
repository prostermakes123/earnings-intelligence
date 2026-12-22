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
interface Digest { summary: string; themes: { theme: string; detail: string; tone?: string; items: number[] }[]; watch_next: string[]; model: string; label: string;
  articles: { n: number; headline: string; url: string; source: string }[] }

const LABELS: Record<string, string> = { all: "All", general: "General market", company: "Company", technology: "Technology", financials: "Financial services",
  consumer: "Consumer & retail", energy: "Energy", healthcare: "Healthcare", fed: "Federal Reserve", macro: "Macroeconomics", earnings: "Earnings" };

// Same pattern as the earnings bull/bear blocks: heading on its own line, then prose or a bullet list.
// Heading colour = the AI's sentiment: green positive, red negative, white neutral/mixed (same colours as bull/bear).
const toneClass = (tone?: string) => tone === "positive" ? "text-pos" : tone === "negative" ? "text-neg" : "text-ink";
function Section({ title, tone, children, className }: { title: string; tone?: string; children: React.ReactNode; className?: string }) {
  return <div className={className}><div className={cn("mb-1 text-[13px] font-semibold", toneClass(tone))}>{title}</div>{children}</div>;
}
const Bullets = ({ items }: { items: string[] }) => items.length
  ? <ul className="list-disc space-y-1 pl-4 text-[13px] leading-relaxed text-muted">{items.map((x, i) => <li key={i}>{x}</li>)}</ul>
  : <p className="text-[13px] text-faint">Not stated</p>;

function ArticleCard({ a, onAnalyzed }: { a: Article; onAnalyzed: (a: Article) => void }) {
  const { busy, error, run } = useAction();
  const s = a.analysis;
  return (
    <article className="border-b border-line-soft px-4 py-3 last:border-0">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-faint">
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
        <div className="mt-3 grid gap-x-6 gap-y-3 rounded-md bg-base/40 p-4 md:grid-cols-2">
          <Section title="What happened" tone={s.sentiment}><p className="text-[13px] leading-relaxed text-muted">{s.what_happened}</p></Section>
          <Section title="Why it matters" tone={s.sentiment}><p className="text-[13px] leading-relaxed text-muted">{s.why_it_matters}</p></Section>
          <Section title="Affected" tone={s.sentiment}><Bullets items={[...(s.affected?.companies ?? []), ...(s.affected?.sectors ?? [])]} /></Section>
          <Section title="Metrics affected" tone={s.sentiment}><Bullets items={s.metrics_affected ?? []} /></Section>
          <Section title="Monitor next" tone={s.sentiment} className="md:col-span-2"><Bullets items={s.what_to_monitor ?? []} /></Section>
          <p className="border-t border-line-soft pt-2 text-[12px] text-faint md:col-span-2">AI analysis ({a.analysis_model}) of the headline and provider summary only · AI sentiment {s.sentiment} · confidence {s.confidence}
            {s.event_timing ? ` · event timing stated: ${s.event_timing}` : " · event time not stated"}</p>
        </div>
      ) : (
        <button type="button" disabled={busy} onClick={() => void run(async () => onAnalyzed(await api.post<Article>(`/feed/${a.id}/analyze`)))}
          className="mt-1.5 flex items-center gap-1 text-[12px] text-accent hover:underline disabled:opacity-50"><Sparkles size={11} /> {busy ? "Analyzing…" : "Explain with AI"}</button>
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
      <PageHeader eyebrow="Markets" title="News" description="Market and company news from Finnhub, deduplicated and tagged by sector and topic. AI explanations are generated on request."
        actions={<Button size="sm" loading={d.busy} onClick={() => void d.run(async () => setDigest(await api.post<Digest>(`/feed/digest${category !== "all" ? `?category=${category}` : ""}`)))}><Sparkles size={13} /> Summarize last 2 days</Button>} />
      <div className="flex flex-wrap items-center gap-2">
        {["all", ...(feed.data?.categories ?? Object.keys(LABELS).slice(1))].map((c) => (
          <button key={c} type="button" onClick={() => setCategory(c)} className={cn("rounded-full border px-2.5 py-1 text-[12px]", c === category ? "border-accent bg-accent/10 text-ink" : "border-line text-muted hover:text-ink")}>{LABELS[c] ?? c}</button>
        ))}
        <Input value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} placeholder="Ticker" aria-label="Filter by ticker" className="ml-auto w-24 py-1" />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search headlines" aria-label="Search news" className="w-52 py-1" />
      </div>
      <ErrorBox message={d.error ?? feed.error} />
      {feed.data?.warnings.map((w) => <ErrorBox key={w} message={w} />)}
      {digest && (
        <Card title="AI digest" subtitle={`${digest.label} · ${digest.model}`} action={<button type="button" onClick={() => setDigest(null)} className="text-[12px] text-muted">Close</button>}>
          <p className="max-w-[75ch] text-[14px] leading-relaxed text-ink">{digest.summary}</p>
          <div className="mt-4 grid gap-x-6 gap-y-4 md:grid-cols-2">{(digest.themes ?? []).map((t) => (
            <Section key={t.theme} title={t.theme} tone={t.tone}>
              <p className="text-[13px] leading-relaxed text-muted">{t.detail}{" "}
                {(t.items ?? []).map((n) => { const a = digest.articles.find((x) => x.n === n); return a ? <a key={n} href={a.url} target="_blank" rel="noreferrer" title={a.headline} className="num text-[12px] text-accent hover:underline">[{n}]</a> : null; })}</p>
            </Section>
          ))}</div>
          {(digest.watch_next?.length ?? 0) > 0 && <Section title="Watch next" className="mt-4 border-t border-line-soft pt-3"><Bullets items={digest.watch_next!} /></Section>}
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
