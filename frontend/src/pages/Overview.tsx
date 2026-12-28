import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowDown, ArrowUp, Settings2 } from "lucide-react";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Button, PageHeader } from "../components/ui";
import { Card, Change, ErrorBox, LineChartSimple, Metric, Unavailable, frac, money, num, useStored } from "../components/fi";

interface Quote { symbol: string; label: string; name?: string; price: number | null; change: number | null; change_pct: number | null; as_of?: string | null; error?: string }
const WIDGETS = [
  { id: "market", label: "Market overview" }, { id: "earnings", label: "Earnings overview" },
  { id: "news", label: "News overview" }, { id: "macro", label: "Economy" },
];
const RANGES = [["1mo", "1M"], ["3mo", "3M"], ["6mo", "6M"], ["1y", "1Y"], ["5y", "5Y"]];

function Loading() {
  return <div className="space-y-2">{[0, 1, 2].map((i) => <div key={i} className="skeleton h-5 rounded" />)}</div>;
}

function QuoteRow({ q, yieldQuote }: { q: Quote; yieldQuote?: boolean }) {
  const missing = q.error || q.price == null;
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line-soft py-2 last:border-0">
      <span className="truncate text-[13px] text-muted" title={q.label}>{q.label.replace(" Industrial Average", "")}</span>
      {missing ? <span className="text-[12px] text-faint">Unavailable</span> : (
        <span className="flex items-baseline gap-3">
          <span className="num text-[14px] font-medium text-ink">{yieldQuote ? `${num(q.price, 2)}%` : num(q.price, 2)}</span>
          {/* Yields move in basis points and VIX up is not a "gain": neither gets gain/loss colour. */}
          <span className="w-16 text-right text-[13px]">{yieldQuote
            ? <span className="num text-neu">{q.change == null ? "—" : `${q.change >= 0 ? "+" : ""}${(q.change * 100).toFixed(0)} bp`}</span>
            : q.symbol === "^VIX" ? <span className="num text-neu">{frac(q.change_pct, 2, true)}</span> : <Change value={q.change_pct} />}</span>
        </span>
      )}
    </div>
  );
}

function MarketWidget({ range }: { range: string }) {
  const m = useApi<{ indices: Quote[]; yields: Quote[] }>("/markets/overview");
  const chart = useApi<{ prices: { date: string; close: number }[] }>(`/markets/chart/%5EGSPC?range=${range}`);
  const spx = m.data?.indices.find((q) => q.symbol === "^GSPC");
  const others = m.data?.indices.filter((q) => q !== spx) ?? [];
  const up = (spx?.change_pct ?? 0) >= 0;
  return (
    <section className="panel grid overflow-hidden lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="p-5">
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="text-[14px] font-semibold text-ink">S&amp;P 500</h2>
          <Link to="/markets" className="text-[13px] text-accent hover:underline">All markets</Link>
        </div>
        {m.error ? <div className="mt-3"><ErrorBox message={m.error} /></div> : !spx ? <div className="mt-3"><Loading /></div> : (
          <div className="animate-figure mt-1 flex flex-wrap items-baseline gap-x-4">
            <span className="figure text-[56px] leading-none text-ink md:text-[68px]">{num(spx.price, 2)}</span>
            <span className={cn("figure text-[28px] leading-none", up ? "text-pos" : "text-neg")}>{frac(spx.change_pct, 2, true)}</span>
          </div>
        )}
        <p className="mt-2 text-[12px] text-faint">Yahoo Finance, may be delayed{spx?.as_of ? `. Last price ${new Date(spx.as_of).toLocaleString()}` : ""}.</p>
        {chart.data && <div className="mt-3" role="img" aria-label={`S&P 500 closing prices over ${range}${chart.data.prices.length ? `, latest ${num(chart.data.prices.at(-1)!.close, 0)}` : ""}`}><LineChartSimple data={chart.data.prices} series={[{ key: "close", name: "S&P 500", color: up ? "#00C805" : "#FF5000" }]} height={190} yFormat={(v) => num(v, 0)} /></div>}
      </div>
      <div className="border-t border-line-soft bg-surface/60 px-5 py-4 lg:border-l lg:border-t-0">
        {m.data && <>
          <h3 className="text-[13px] font-semibold text-ink">Indices</h3>
          <div className="mt-1">{others.map((q) => <QuoteRow key={q.symbol} q={q} />)}</div>
          <h3 className="mt-4 text-[13px] font-semibold text-ink">Treasury yields</h3>
          <div className="mt-1">{m.data.yields.map((q) => <QuoteRow key={q.symbol} q={q} yieldQuote />)}</div>
        </>}
      </div>
    </section>
  );
}

interface EEvent { ticker: string; company: string; earnings_date: string; expectations?: { eps?: { status: string; actual?: number; estimate?: number } };
  synthesis?: { guidance_comparison?: { new_guidance?: string | null; assessment?: string | null } } | null; eps_estimate?: number | null; announcement_hour?: string }

function EarningsWidget() {
  const recent = useApi<{ events: EEvent[]; market_cap_floor?: number }>("/news/dashboard");
  const upcoming = useApi<{ events: EEvent[]; market_cap_floor?: number }>("/news/upcoming");
  const surprise = (e: EEvent) => {
    const x = e.expectations?.eps;
    return x?.actual != null && x?.estimate ? (x.actual - x.estimate) / Math.abs(x.estimate) : null;
  };
  const big = (recent.data?.events ?? []).filter((e) => Math.abs(surprise(e) ?? 0) >= 0.05);
  const guidance = (recent.data?.events ?? []).filter((e) => e.synthesis?.guidance_comparison?.new_guidance);
  return (
    <Card title="Earnings overview" subtitle={`Last 7 days: $${((recent.data?.market_cap_floor ?? 2e11) / 1e9).toFixed(0)}B+ companies. Next 7 days: $${((upcoming.data?.market_cap_floor ?? 3e11) / 1e9).toFixed(0)}B+`}
      action={<Link to="/earnings" className="text-[12px] text-accent hover:underline">All earnings</Link>}>
      {recent.error ? <ErrorBox message={recent.error} /> : !recent.data ? <Loading /> : (
        <div className="space-y-3 text-[12px]">
          <div><div className="label mb-1">Recent announcements</div>
            {recent.data.events.length ? recent.data.events.map((e) => (
              <div key={e.ticker + e.earnings_date} className="flex items-center justify-between gap-2 py-0.5">
                <span><b className="text-ink">{e.ticker}</b> <span className="text-faint">{e.earnings_date}</span></span>
                <span className={cn("num", e.expectations?.eps?.status === "beat" ? "text-pos" : e.expectations?.eps?.status === "miss" ? "text-neg" : "text-muted")}>
                  EPS {e.expectations?.eps?.status ?? "n/a"}{surprise(e) != null ? ` (${frac(surprise(e), 1, true)})` : ""}
                </span>
              </div>
            )) : <span className="text-faint">No mega-cap reports in the last 7 days.</span>}
          </div>
          <div><div className="label mb-1">Upcoming</div>
            {upcoming.data?.events.length ? upcoming.data.events.map((e) => (
              <div key={e.ticker + e.earnings_date} className="flex justify-between py-0.5"><span><b className="text-ink">{e.ticker}</b> {e.company}</span>
                <span className="num text-muted">{e.earnings_date} · est. EPS {num(e.eps_estimate ?? null)}</span></div>
            )) : <span className="text-faint">None scheduled above the floor in the next 7 days (or not refreshed yet).</span>}
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div><div className="label mb-1">Major EPS surprises (≥5%)</div>{big.length ? big.map((e) => <div key={e.ticker}>{e.ticker} <Change value={surprise(e)} digits={1} /></div>) : <span className="text-faint">None</span>}</div>
            <div><div className="label mb-1">Guidance changes found in coverage</div>{guidance.length ? guidance.map((e) => <div key={e.ticker} className="truncate" title={e.synthesis?.guidance_comparison?.new_guidance ?? ""}>{e.ticker}: {e.synthesis?.guidance_comparison?.assessment ?? "see report"}</div>) : <span className="text-faint">None reported</span>}</div>
          </div>
        </div>
      )}
    </Card>
  );
}

interface Article { id: number; headline: string; source: string; url: string; published_at: string; tickers: string[] }

function NewsWidget({ watchlistId }: { watchlistId: number | null }) {
  const market = useApi<{ articles: Article[] }>("/feed?limit=8");
  const watch = useApi<{ tickers: string[]; articles: Article[] }>(`/feed/watchlist${watchlistId ? `?watchlist_id=${watchlistId}` : ""}`);
  const brief = useApi<{ ai_summary?: { summary: string; model: string }; created_at: string } | null>("/briefings/latest");
  const list = (rows: Article[]) => rows.slice(0, 6).map((a) => (
    <a key={a.id} href={a.url} target="_blank" rel="noreferrer" className="block truncate py-0.5 text-[12px] text-ink hover:text-accent" title={a.headline}>
      <span className="num mr-1.5 text-faint">{new Date(a.published_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>{a.headline} <span className="text-faint">· {a.source}</span>
    </a>
  ));
  return (
    <Card title="News overview" action={<Link to="/news" className="text-[12px] text-accent hover:underline">All news</Link>}>
      <div className="space-y-3">
        <div><div className="label mb-1">AI market summary</div>
          {brief.data?.ai_summary ? <p className="max-w-[72ch] text-[12px] leading-relaxed text-muted"><span className="font-medium text-ink">As of {new Date(brief.data.created_at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}.</span> {brief.data.ai_summary.summary} <span className="text-faint" title={brief.data.ai_summary.model}>AI-generated.</span></p>
            : <span className="text-[12px] text-faint">No AI summary yet. <Link to="/briefings" className="text-accent hover:underline">Generate a daily briefing</Link>.</span>}
        </div>
        <div><div className="label mb-1">Market headlines</div>{market.error ? <ErrorBox message={market.error} /> : market.data ? list(market.data.articles) : <Loading />}</div>
        <div><div className="label mb-1">Watchlist news {watch.data?.tickers.length ? `(${watch.data.tickers.join(", ")})` : ""}</div>
          {watch.data ? (watch.data.articles.length ? list(watch.data.articles) : <span className="text-[12px] text-faint">No recent watchlist news.</span>) : <Loading />}</div>
      </div>
    </Card>
  );
}

interface Indicator { series_id: string; label: string; unit: string; value: number; date: string; previous_value: number | null }

function MacroWidget() {
  const m = useApi<{ indicators: Indicator[] }>("/macro/snapshot?compact=true");
  const pick = ["CPIAUCSL", "PCEPI", "FEDFUNDS", "A191RL1Q225SBEA", "UNRATE", "DGS10", "DGS2", "T10Y2Y"];
  return (
    <Card title="Economy" subtitle="FRED · observation dates shown" action={<Link to="/macro" className="text-[12px] text-accent hover:underline">Full economy data</Link>}>
      {m.error ? <ErrorBox message={m.error} /> : !m.data ? <Loading /> : (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {pick.map((id) => {
            const i = m.data!.indicators.find((x) => x.series_id === id);
            return i ? <Metric key={id} label={i.label} value={`${num(i.value, 2)}${i.unit.startsWith("%") ? "%" : i.unit === "pp" ? " pp" : ""}`}
              sub={<>prev {num(i.previous_value, 2)} · {i.date}</>} /> : <Metric key={id} label={id} value="—" sub="Unavailable" />;
          })}
        </div>
      )}
    </Card>
  );
}

export default function Overview() {
  const [order, setOrder] = useStored<string[]>("fi.overview.order", WIDGETS.map((w) => w.id));
  const [hidden, setHidden] = useStored<string[]>("fi.overview.hidden", []);
  const [range, setRange] = useStored<string>("fi.overview.range", "3mo");
  const [watchlistId, setWatchlistId] = useStored<number | null>("fi.overview.watchlist", null);
  const [editing, setEditing] = useState(false);
  const lists = useApi<{ watchlists: { id: number; name: string }[] }>("/watchlists");
  const ids = [...order.filter((id) => WIDGETS.some((w) => w.id === id)), ...WIDGETS.map((w) => w.id).filter((id) => !order.includes(id))];
  const move = (id: string, by: number) => {
    const next = [...ids];
    const i = next.indexOf(id), j = i + by;
    if (j < 0 || j >= next.length) return;
    [next[i], next[j]] = [next[j], next[i]];
    setOrder(next);
  };
  const render: Record<string, ReactNode> = {
    market: <MarketWidget range={range} />, earnings: <EarningsWidget />,
    news: <NewsWidget watchlistId={watchlistId} />, macro: <MacroWidget />,
  };
  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader title={new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })} description="Markets, earnings, news and the economy."
        actions={<Button size="sm" onClick={() => setEditing((v) => !v)}><Settings2 size={13} /> {editing ? "Done" : "Customize"}</Button>} />
      {editing && (
        <div className="panel grid gap-4 p-4 md:grid-cols-3">
          <div className="md:col-span-1">
            <div className="label mb-2">Widgets (order and visibility)</div>
            {ids.map((id, i) => (
              <div key={id} className="flex items-center gap-2 py-0.5 text-[12px]">
                <input type="checkbox" checked={!hidden.includes(id)} aria-label={`Show ${id}`}
                  onChange={() => setHidden(hidden.includes(id) ? hidden.filter((x) => x !== id) : [...hidden, id])} />
                <span className="flex-1 text-ink">{WIDGETS.find((w) => w.id === id)?.label}</span>
                <button type="button" aria-label="Move up" disabled={i === 0} onClick={() => move(id, -1)} className="text-muted hover:text-ink disabled:opacity-30"><ArrowUp size={13} /></button>
                <button type="button" aria-label="Move down" disabled={i === ids.length - 1} onClick={() => move(id, 1)} className="text-muted hover:text-ink disabled:opacity-30"><ArrowDown size={13} /></button>
              </div>
            ))}
          </div>
          <label className="block"><span className="label mb-2 block">Preferred watchlist (news)</span>
            <select value={watchlistId ?? ""} onChange={(e) => setWatchlistId(e.target.value ? Number(e.target.value) : null)}
              className="w-full rounded-md border border-line bg-base/60 px-2 py-1.5 text-[12px] text-ink">
              <option value="">All watchlists</option>
              {lists.data?.watchlists.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select></label>
          <div><span className="label mb-2 block">Chart time range</span>
            <div className="flex gap-1">{RANGES.map(([v, l]) => (
              <button key={v} type="button" onClick={() => setRange(v)} className={cn("rounded border px-2 py-1 text-[12px]", range === v ? "border-accent text-ink" : "border-line text-muted")}>{l}</button>
            ))}</div></div>
        </div>
      )}
      <div className="grid gap-4 xl:grid-cols-2">
        {ids.filter((id) => !hidden.includes(id)).map((id) => <div key={id} className={cn("min-w-0 [&>*]:h-full", (id === "market" || id === "macro") && "xl:col-span-2")}>{render[id]}</div>)}
      </div>
    </div>
  );
}
