import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowDown, ArrowUp, Settings2 } from "lucide-react";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Button, PageHeader } from "../components/ui";
import { Card, Change, ErrorBox, LineChartSimple, Metric, Note, Unavailable, frac, money, num, useStored } from "../components/fi";

interface Quote { symbol: string; label: string; name?: string; price: number | null; change_pct: number | null; as_of?: string | null; error?: string }
const WIDGETS = [
  { id: "market", label: "Market overview" }, { id: "portfolio", label: "Portfolio snapshot" }, { id: "earnings", label: "Earnings overview" },
  { id: "news", label: "News overview" }, { id: "macro", label: "Macroeconomic overview" }, { id: "personal", label: "Personal finance" },
];
const RANGES = [["1mo", "1M"], ["3mo", "3M"], ["6mo", "6M"], ["1y", "1Y"], ["5y", "5Y"]];

function Loading() {
  return <div className="space-y-2">{[0, 1, 2].map((i) => <div key={i} className="skeleton h-5 rounded" />)}</div>;
}

function QuoteTile({ q, yieldQuote }: { q: Quote; yieldQuote?: boolean }) {
  return (
    <div className="rounded-md border border-line-soft bg-base/40 px-3 py-2">
      <div className="truncate text-[11px] text-muted">{q.label}</div>
      {q.error || q.price == null ? <div className="mt-1 text-[12px] text-faint">Unavailable</div> : (
        <div className="mt-0.5 flex items-baseline justify-between gap-2">
          <span className="num text-[15px] font-semibold text-ink">{yieldQuote ? `${num(q.price, 2)}%` : num(q.price, 2)}</span>
          <Change value={q.change_pct} />
        </div>
      )}
    </div>
  );
}

function MarketWidget({ range }: { range: string }) {
  const m = useApi<{ indices: Quote[]; yields: Quote[] }>("/markets/overview");
  const chart = useApi<{ prices: { date: string; close: number }[] }>(`/markets/chart/%5EGSPC?range=${range}`);
  return (
    <Card title="Market overview" subtitle="Indices, volatility and Treasury yields · Yahoo Finance, may be delayed" action={<Link to="/markets" className="text-[11px] text-accent hover:underline">Open</Link>}>
      {m.error ? <ErrorBox message={m.error} /> : !m.data ? <Loading /> : (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-5">{m.data.indices.map((q) => <QuoteTile key={q.symbol} q={q} />)}</div>
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">{m.data.yields.map((q) => <QuoteTile key={q.symbol} q={q} yieldQuote />)}</div>
          {chart.data && <LineChartSimple data={chart.data.prices} series={[{ key: "close", name: "S&P 500" }]} height={160} yFormat={(v) => num(v, 0)} />}
        </div>
      )}
    </Card>
  );
}

interface Holding { ticker: string; name?: string; unrealized_pct: number | null; market_value: number | null; portfolio: string }
interface PSummary { portfolios: number; total_value: number; day_change: number | null; total_gain: number; total_return_pct: number | null; priced: boolean;
  best: Holding[]; worst: Holding[]; sector_allocation: { sector: string; weight: number | null }[] }

function PortfolioWidget() {
  const p = useApi<PSummary>("/portfolios/summary");
  return (
    <Card title="Portfolio snapshot" subtitle="All portfolios combined" action={<Link to="/portfolio" className="text-[11px] text-accent hover:underline">Open</Link>}>
      {p.error ? <ErrorBox message={p.error} /> : !p.data ? <Loading /> : p.data.portfolios === 0 ? (
        <Unavailable>No portfolios yet. <Link to="/portfolio" className="text-accent hover:underline">Create one</Link> and record transactions.</Unavailable>
      ) : (
        <div className="space-y-3">
          <div className="grid grid-cols-3 gap-3">
            <Metric label="Total value" value={money(p.data.total_value, 0)} />
            <Metric label="Day change" value={money(p.data.day_change, 0)} valueClass={(p.data.day_change ?? 0) >= 0 ? "text-pos" : "text-neg"} />
            <Metric label="Overall return" value={frac(p.data.total_return_pct, 2, true)} sub={money(p.data.total_gain, 0)} />
          </div>
          {!p.data.priced && <Note>Some holdings have no current price, so totals are incomplete.</Note>}
          <div className="grid grid-cols-2 gap-3 text-[12px]">
            {[["Best", p.data.best], ["Worst", p.data.worst]].map(([label, rows]) => (
              <div key={label as string}><div className="label mb-1">{label as string} performers</div>
                {(rows as Holding[]).length ? (rows as Holding[]).map((h) => (
                  <div key={h.ticker + h.portfolio} className="flex justify-between"><span className="text-ink">{h.ticker}</span><Change value={h.unrealized_pct} /></div>
                )) : <span className="text-faint">—</span>}
              </div>
            ))}
          </div>
          <div><div className="label mb-1">Sector allocation</div>
            <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-[11.5px]">{p.data.sector_allocation.map((s) => <span key={s.sector} className="text-muted">{s.sector} <b className="num text-ink">{frac(s.weight, 1)}</b></span>)}</div>
          </div>
        </div>
      )}
    </Card>
  );
}

interface EEvent { ticker: string; company: string; earnings_date: string; expectations?: { eps?: { status: string; actual?: number; estimate?: number } };
  synthesis?: { guidance_comparison?: { new_guidance?: string | null; assessment?: string | null } } | null; eps_estimate?: number | null; announcement_hour?: string }

function EarningsWidget() {
  const recent = useApi<{ events: EEvent[]; market_cap_floor?: number }>("/news/dashboard");
  const upcoming = useApi<{ events: EEvent[] }>("/news/upcoming");
  const surprise = (e: EEvent) => {
    const x = e.expectations?.eps;
    return x?.actual != null && x?.estimate ? (x.actual - x.estimate) / Math.abs(x.estimate) : null;
  };
  const big = (recent.data?.events ?? []).filter((e) => Math.abs(surprise(e) ?? 0) >= 0.05);
  const guidance = (recent.data?.events ?? []).filter((e) => e.synthesis?.guidance_comparison?.new_guidance);
  return (
    <Card title="Earnings overview" subtitle={`Mega-cap reports (over USD ${((recent.data?.market_cap_floor ?? 2e11) / 1e9).toFixed(0)}B), last 7 days and next 7 days`}
      action={<Link to="/earnings" className="text-[11px] text-accent hover:underline">Open</Link>}>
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
    <Card title="News overview" action={<Link to="/news" className="text-[11px] text-accent hover:underline">Open</Link>}>
      <div className="space-y-3">
        <div><div className="label mb-1">AI market summary</div>
          {brief.data?.ai_summary ? <p className="text-[12px] leading-relaxed text-muted">{brief.data.ai_summary.summary} <span className="text-faint">(AI-generated, {brief.data.ai_summary.model}, {new Date(brief.data.created_at).toLocaleString()})</span></p>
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
    <Card title="Macroeconomic overview" subtitle="FRED · observation dates shown" action={<Link to="/macro" className="text-[11px] text-accent hover:underline">Open</Link>}>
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

interface Personal { has_data: boolean; net_worth: number; income: number; spending: number; savings_rate: number | null; budget_available: number | null;
  goals: { id: number; name: string; progress: number }[] }

function PersonalWidget() {
  const p = useApi<Personal>("/personal/summary");
  return (
    <Card title="Personal finance" subtitle="This month · private, stored locally" action={<Link to="/budget" className="text-[11px] text-accent hover:underline">Open</Link>}>
      {p.error ? <ErrorBox message={p.error} /> : !p.data ? <Loading /> : !p.data.has_data ? (
        <Unavailable>No personal finance data yet. Add <Link to="/networth" className="text-accent hover:underline">balances</Link> or <Link to="/budget" className="text-accent hover:underline">a budget</Link>.</Unavailable>
      ) : (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Metric label="Net worth" value={money(p.data.net_worth, 0)} />
            <Metric label="Monthly spending" value={money(p.data.spending, 0)} sub={`income ${money(p.data.income, 0)}`} />
            <Metric label="Savings rate" value={frac(p.data.savings_rate, 1)} />
            <Metric label="Budget available" value={money(p.data.budget_available, 0)} />
          </div>
          {p.data.goals.length > 0 && <div className="space-y-1">{p.data.goals.map((g) => (
            <div key={g.id} className="text-[12px]"><div className="flex justify-between"><span className="text-muted">{g.name}</span><span className="num text-ink">{frac(g.progress, 0)}</span></div>
              <div className="h-1.5 rounded-full bg-white/[0.05]"><div className="h-full rounded-full bg-accent" style={{ width: `${g.progress * 100}%` }} /></div></div>
          ))}</div>}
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
    market: <MarketWidget range={range} />, portfolio: <PortfolioWidget />, earnings: <EarningsWidget />,
    news: <NewsWidget watchlistId={watchlistId} />, macro: <MacroWidget />, personal: <PersonalWidget />,
  };
  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Workspace" title="Overview" description="Markets, earnings, your portfolio, news, the economy and your personal finances in one place."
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
              <button key={v} type="button" onClick={() => setRange(v)} className={cn("rounded border px-2 py-1 text-[11px]", range === v ? "border-accent text-ink" : "border-line text-muted")}>{l}</button>
            ))}</div></div>
        </div>
      )}
      <div className="grid gap-4 xl:grid-cols-2">
        {ids.filter((id) => !hidden.includes(id)).map((id) => <div key={id} className={id === "market" ? "xl:col-span-2" : undefined}>{render[id]}</div>)}
      </div>
      <Note>Figures come from the linked providers and your own records; anything that could not be retrieved is shown as unavailable. Research tooling, not investment advice.</Note>
    </div>
  );
}
