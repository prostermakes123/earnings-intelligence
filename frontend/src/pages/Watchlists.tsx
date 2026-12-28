import { useEffect, useState } from "react";
import { Plus, Sparkles, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Button, Input, PageHeader } from "../components/ui";
import { StockChart } from "../components/StockChart";
import type { LiveTick } from "../lib/live";
import { DigestBody, type Digest } from "../components/Digest";
import { confirmDialog } from "../components/Confirm";
import { Card, Change, DataTable, ErrorBox, LineChartSimple, Note, Unavailable, compact, num, pts, tone, useAction, type Column } from "../components/fi";

interface Row {
  ticker: string; name?: string; sector?: string; added_at: string;
  quote?: { name: string; price: number | null; change_pct: number | null; fifty_two_week_high: number | null; fifty_two_week_low: number | null };
  quote_error?: string; metrics?: Record<string, number | null>; metrics_as_of?: string;
  last_earnings?: { period: string; actual: number | null; estimate: number | null; surprise_pct: number | null };
}
interface List { id: number; name: string; tickers: string[] }

const m = (r: Row, k: string) => r.metrics?.[k] ?? null;
const COLUMNS = (remove: (t: string) => void): Column<Row>[] => [
  { key: "ticker", label: "Ticker", render: (r) => <b className="text-ink">{r.ticker}</b> },
  { key: "name", label: "Name", render: (r) => <span className="block max-w-[180px] truncate text-muted">{r.name ?? r.quote?.name ?? "—"}</span>, value: (r) => r.name ?? r.quote?.name },
  { key: "price", label: "Price", align: "right", render: (r) => num(r.quote?.price ?? null), value: (r) => r.quote?.price },
  { key: "change", label: "Day", align: "right", render: (r) => <Change value={r.quote?.change_pct ?? null} />, value: (r) => r.quote?.change_pct },
  { key: "market_cap", label: "Market cap", align: "right", render: (r) => compact(m(r, "market_cap"), "$"), value: (r) => m(r, "market_cap") },
  { key: "pe", label: "P/E", align: "right", render: (r) => num(m(r, "pe"), 1), value: (r) => m(r, "pe") },
  { key: "forward_pe", label: "Fwd P/E", align: "right", render: (r) => num(m(r, "forward_pe"), 1), value: (r) => m(r, "forward_pe"), hidden: true },
  { key: "ps", label: "P/S", align: "right", render: (r) => num(m(r, "ps"), 1), value: (r) => m(r, "ps"), hidden: true },
  { key: "revenue_growth", label: "Rev. growth", align: "right", render: (r) => pts(m(r, "revenue_growth")), value: (r) => m(r, "revenue_growth") },
  { key: "operating_margin", label: "Op. margin", align: "right", render: (r) => pts(m(r, "operating_margin")), value: (r) => m(r, "operating_margin"), hidden: true },
  { key: "perf_52w", label: "52-week", align: "right", render: (r) => <span className={tone(m(r, "perf_52w"))}>{pts(m(r, "perf_52w"), 1, true)}</span>, value: (r) => m(r, "perf_52w") },
  { key: "eps", label: "Last EPS vs est.", align: "right", render: (r) => r.last_earnings ? <span>{num(r.last_earnings.actual)} / {num(r.last_earnings.estimate)}</span> : "—" },
  { key: "surprise", label: "Surprise", align: "right", render: (r) => <span className={tone(r.last_earnings?.surprise_pct)}>{pts(r.last_earnings?.surprise_pct ?? null, 1, true)}</span>, value: (r) => r.last_earnings?.surprise_pct },
  { key: "remove", label: "", render: (r) => <button type="button" aria-label={`Remove ${r.ticker}`} onClick={(e) => { e.stopPropagation(); remove(r.ticker); }} className="text-faint hover:text-neg"><Trash2 size={13} /></button> },
];

export function Detail({ ticker, live }: { ticker: string; live?: LiveTick | null }) {
  const news = useApi<{ articles: { headline: string; source: string; url: string; published_at: string }[] }>(`/markets/news/${encodeURIComponent(ticker)}`);
  const [summary, setSummary] = useState<(Digest & { cached?: boolean; generated_at: string }) | null>(null);
  const sum = useAction();
  const summarize = (refresh = false) => void sum.run(async () => setSummary(await api.post(`/markets/news/${encodeURIComponent(ticker)}/summary${refresh ? "?refresh=true" : ""}`)));
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <StockChart ticker={ticker} live={live} />
      <Card title={`${ticker} news`} subtitle="Last 7 days · publication times"
        action={!summary && news.data?.articles.length ? <Button size="sm" loading={sum.busy} onClick={() => summarize()}><Sparkles size={13} /> Summarize</Button> : undefined}>
        <ErrorBox message={sum.error} />
        {summary && (
          <div className="mb-4 rounded-md bg-base/40 p-4">
            <DigestBody digest={summary} columns={1} />
            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft pt-2 text-[12px] text-faint">
              <span title={summary.model}>{summary.label}. Generated {new Date(summary.generated_at).toLocaleString()}.</span>
              <button type="button" disabled={sum.busy} onClick={() => summarize(true)} className="text-accent hover:underline disabled:opacity-50">{sum.busy ? "Refreshing…" : "Refresh"}</button>
              <button type="button" onClick={() => setSummary(null)} className="text-muted hover:text-ink">Hide</button>
            </div>
          </div>
        )}
        {news.error ? <ErrorBox message={news.error} /> : !news.data ? <div className="skeleton h-24 rounded" /> : news.data.articles.length === 0 ? <Unavailable>No articles returned by the news provider.</Unavailable> : (
          <div className="max-h-[460px] space-y-1.5 overflow-y-auto">{news.data.articles.map((a) => (
            <a key={a.url} href={a.url} target="_blank" rel="noreferrer" className="block text-[12px] text-ink hover:text-accent">{a.headline} <span className="text-faint">· {a.source} · {new Date(a.published_at).toLocaleString()}</span></a>
          ))}</div>
        )}
      </Card>
    </div>
  );
}

export default function Watchlists() {
  const lists = useApi<{ watchlists: List[] }>("/watchlists");
  const [active, setActive] = useState<number | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [ticker, setTicker] = useState("");
  const [newName, setNewName] = useState("");
  const { busy, error, run } = useAction();
  useEffect(() => {
    if (lists.data && (active === null || !lists.data.watchlists.some((w) => w.id === active))) setActive(lists.data.watchlists[0]?.id ?? null);
  }, [lists.data, active]);
  const detail = useApi<{ id: number; name: string; rows: Row[] }>(active ? `/watchlists/${active}` : null);
  const refresh = () => { lists.refetch(); detail.refetch(); };
  const current = lists.data?.watchlists.find((w) => w.id === active);

  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Markets" title="Watchlists" description="Track prices, valuation, recent earnings and news for the companies you follow. Click a row for its chart and news." />
      <ErrorBox message={error ?? lists.error ?? detail.error} />
      <div className="flex flex-wrap items-center gap-2">
        {lists.data?.watchlists.map((w) => (
          <button key={w.id} type="button" onClick={() => { setActive(w.id); setSelected(null); }}
            className={cn("rounded-md border px-3 py-1.5 text-[12px]", w.id === active ? "border-accent bg-accent/10 text-ink" : "border-line text-muted hover:text-ink")}>
            {w.name} <span className="text-faint">{w.tickers.length}</span></button>
        ))}
        <form className="flex items-center gap-1" onSubmit={(e) => { e.preventDefault(); void run(async () => { const w = await api.post<List>("/watchlists", { name: newName }); setNewName(""); setActive(w.id); lists.refetch(); }); }}>
          <Input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="New watchlist" aria-label="New watchlist name" className="w-40 py-1.5" />
          <Button size="sm" type="submit" disabled={!newName.trim()}><Plus size={12} /> Create</Button>
        </form>
      </div>
      {current && (
        <Card title={current.name} subtitle="Prices: Yahoo Finance (may be delayed). Valuation: screener snapshot (Finnhub, daily). Earnings: Finnhub."
          action={<>
            <form className="flex items-center gap-1" onSubmit={(e) => { e.preventDefault(); void run(async () => { await api.post(`/watchlists/${current.id}/items`, { ticker }); setTicker(""); refresh(); }); }}>
              <Input value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} placeholder="Add ticker" aria-label="Ticker to add" className="w-28 py-1" />
              <Button size="sm" type="submit" loading={busy} disabled={!ticker}>Add</Button>
            </form>
            <Button size="sm" variant="ghost" onClick={() => { const name = prompt("Rename watchlist", current.name); if (name) void run(async () => { await api.patch(`/watchlists/${current.id}`, { name }); lists.refetch(); }); }}>Rename</Button>
            <Button size="sm" variant="danger" onClick={() => void confirmDialog({ title: `Delete "${current.name}"?`, message: `The list and its ${current.tickers.length} tickers are removed. This can't be undone.`, confirmLabel: "Delete watchlist", danger: true })
            .then((ok) => { if (ok) void run(async () => { await api.del(`/watchlists/${current.id}`); setActive(null); lists.refetch(); }); })}>Delete</Button>
          </>} bodyClass="p-0">
          {detail.loading && !detail.data ? <div className="skeleton m-4 h-40 rounded" /> : (
            <DataTable rows={detail.data?.rows ?? []} columns={COLUMNS((t) => void run(async () => { await api.del(`/watchlists/${current.id}/items/${t}`); refresh(); }))}
              rowKey={(r) => r.ticker} storageKey="watchlist" searchText={(r) => `${r.ticker} ${r.name ?? ""}`}
              onRowClick={(r) => setSelected(r.ticker)} empty="This watchlist is empty. Add a ticker above." />
          )}
        </Card>
      )}
      {selected && <Detail ticker={selected} />}
      <Note>Valuation columns appear once the ticker has been loaded into the screener (added automatically on the next background refresh).</Note>
    </div>
  );
}
