import { useEffect, useMemo, useState } from "react";
import { Plus, RefreshCw, X } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { Button, Input, PageHeader } from "../components/ui";
import { Card, Change, DataTable, ErrorBox, Note, compact, num, pts, useAction, useStored, type Column } from "../components/fi";

interface Row { ticker: string; name: string; sector: string; fetched_at: string; [k: string]: number | string | null }
interface ScreenerData { rows: Row[]; state: { running: boolean; done: number; total: number; errors: string[]; finished_at: string | null }; universe_size: number; units: string; sources: string }

// Fields that can be filtered. scale converts the input unit to the stored unit.
const FIELDS: { key: string; label: string; unit: string; scale?: number }[] = [
  { key: "market_cap", label: "Market cap", unit: "USD B", scale: 1e9 }, { key: "price", label: "Price", unit: "USD" },
  { key: "pe", label: "P/E (TTM)", unit: "x" }, { key: "forward_pe", label: "Forward P/E", unit: "x" }, { key: "ps", label: "Price / sales", unit: "x" },
  { key: "pb", label: "Price / book", unit: "x" }, { key: "revenue_growth", label: "Revenue growth (TTM y/y)", unit: "%" },
  { key: "eps_growth", label: "EPS growth (TTM y/y)", unit: "%" }, { key: "gross_margin", label: "Gross margin", unit: "%" },
  { key: "operating_margin", label: "Operating margin", unit: "%" }, { key: "net_margin", label: "Net margin", unit: "%" },
  { key: "roe", label: "ROE", unit: "%" }, { key: "roa", label: "ROA", unit: "%" }, { key: "debt_to_equity", label: "Debt / equity", unit: "x" },
  { key: "dividend_yield", label: "Dividend yield", unit: "%" }, { key: "perf_52w", label: "52-week performance", unit: "%" },
  { key: "avg_volume", label: "Avg. volume (3M)", unit: "M shares", scale: 1e6 },
];
type Filter = { key: string; min: string; max: string };

const pct = (k: string): Column<Row> => ({ key: k, label: FIELDS.find((f) => f.key === k)?.label ?? k, align: "right", render: (r) => pts(r[k] as number | null), value: (r) => r[k] as number | null });
const ratio = (k: string, label?: string): Column<Row> => ({ key: k, label: label ?? FIELDS.find((f) => f.key === k)?.label ?? k, align: "right", render: (r) => num(r[k] as number | null, 1), value: (r) => r[k] as number | null });

const COLUMNS: Column<Row>[] = [
  { key: "ticker", label: "Ticker", render: (r) => <b className="text-ink">{r.ticker}</b> },
  { key: "name", label: "Company", render: (r) => <span className="block max-w-[200px] truncate text-muted" title={r.name}>{r.name}</span> },
  { key: "sector", label: "Sector", render: (r) => <span className="text-muted">{r.sector || "—"}</span> },
  { key: "market_cap", label: "Market cap", align: "right", render: (r) => compact(r.market_cap as number | null, "$"), value: (r) => r.market_cap as number | null },
  { key: "price", label: "Price", align: "right", render: (r) => num(r.price as number | null) , value: (r) => r.price as number | null },
  { key: "change_pct", label: "Day", align: "right", render: (r) => <Change value={r.change_pct as number | null} />, value: (r) => r.change_pct as number | null },
  ratio("pe"), ratio("forward_pe"), ratio("ps", "P/S"), ratio("pb", "P/B"), pct("revenue_growth"), pct("eps_growth"),
  pct("gross_margin"), pct("operating_margin"), pct("net_margin"), pct("roe"), { ...pct("roa"), hidden: true }, ratio("debt_to_equity", "D/E"),
  pct("dividend_yield"), pct("perf_52w"),
  { key: "avg_volume", label: "Avg. volume", align: "right", render: (r) => compact(r.avg_volume as number | null), value: (r) => r.avg_volume as number | null, hidden: true },
  { key: "beta", label: "Beta", align: "right", render: (r) => num(r.beta as number | null), value: (r) => r.beta as number | null, hidden: true },
];

const PRESETS: { name: string; filters: Filter[] }[] = [
  { name: "Mega caps over $300B", filters: [{ key: "market_cap", min: "300", max: "" }] },
  { name: "Value: P/E under 15", filters: [{ key: "pe", min: "0", max: "15" }] },
  { name: "Growth: revenue growth over 20%", filters: [{ key: "revenue_growth", min: "20", max: "" }] },
  { name: "Quality: ROE over 20%, D/E under 1", filters: [{ key: "roe", min: "20", max: "" }, { key: "debt_to_equity", min: "", max: "1" }] },
  { name: "Income: yield over 3%", filters: [{ key: "dividend_yield", min: "3", max: "" }] },
];

export default function Screener() {
  const data = useApi<ScreenerData>("/screener");
  const [filters, setFilters] = useStored<Filter[]>("fi.screener.filters", []);
  const [sector, setSector] = useState("");
  const [addTicker, setAddTicker] = useState("");
  const { busy, error, run } = useAction();

  useEffect(() => {
    if (!data.data?.state.running) return;
    const timer = setTimeout(data.refetch, 5000);
    return () => clearTimeout(timer);
  }, [data.data, data.refetch]);

  const rows = useMemo(() => (data.data?.rows ?? []).filter((r) => {
    if (sector && r.sector !== sector) return false;
    return filters.every((f) => {
      const field = FIELDS.find((x) => x.key === f.key);
      const v = r[f.key] as number | null;
      const scale = field?.scale ?? 1;
      if ((f.min !== "" || f.max !== "") && (v === null || v === undefined)) return false;
      if (f.min !== "" && v! < Number(f.min) * scale) return false;
      if (f.max !== "" && v! > Number(f.max) * scale) return false;
      return true;
    });
  }), [data.data, filters, sector]);
  const sectors = [...new Set((data.data?.rows ?? []).map((r) => r.sector).filter(Boolean))].sort();
  const state = data.data?.state;

  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Markets" title="Stock Screener" description="Filter large US companies on valuation, growth, profitability, balance sheet, income and momentum."
        actions={<Button size="sm" loading={busy || state?.running} onClick={() => run(async () => { await api.post("/screener/refresh"); data.refetch(); })}>
          <RefreshCw size={13} /> Refresh stale data</Button>} />
      <ErrorBox message={error ?? data.error} />
      {state?.running && <div className="panel px-4 py-2 text-[12px] text-muted">Updating fundamentals: {state.done} of {state.total} (Finnhub allows 60 requests a minute, so a full refresh takes a few minutes).</div>}
      <div className="grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
        <Card title="Filters" subtitle="Combine any number; empty bounds are ignored">
          <div className="space-y-2">
            <label className="block"><span className="label mb-1 block">Sector</span>
              <select value={sector} onChange={(e) => setSector(e.target.value)} className="w-full rounded-md border border-line bg-base/60 px-2 py-1.5 text-[12px] text-ink">
                <option value="">All sectors</option>{sectors.map((s) => <option key={s}>{s}</option>)}</select></label>
            {filters.map((f, i) => {
              const field = FIELDS.find((x) => x.key === f.key)!;
              const set = (patch: Partial<Filter>) => setFilters(filters.map((x, j) => (j === i ? { ...x, ...patch } : x)));
              return (
                <div key={i} className="rounded-md border border-line-soft p-2">
                  <div className="flex items-center gap-1">
                    <select value={f.key} onChange={(e) => set({ key: e.target.value })} aria-label="Metric" className="flex-1 rounded border border-line bg-base/60 px-1.5 py-1 text-[11.5px] text-ink">
                      {FIELDS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}</select>
                    <button type="button" aria-label="Remove filter" onClick={() => setFilters(filters.filter((_, j) => j !== i))} className="text-muted hover:text-neg"><X size={14} /></button>
                  </div>
                  <div className="mt-1.5 flex items-center gap-1 text-[11px] text-faint">
                    <Input value={f.min} onChange={(e) => set({ min: e.target.value })} placeholder="min" inputMode="decimal" aria-label="Minimum" className="py-1" />
                    <Input value={f.max} onChange={(e) => set({ max: e.target.value })} placeholder="max" inputMode="decimal" aria-label="Maximum" className="py-1" />
                    <span className="w-14 shrink-0">{field.unit}</span>
                  </div>
                </div>
              );
            })}
            <Button size="sm" onClick={() => setFilters([...filters, { key: "pe", min: "", max: "" }])}><Plus size={12} /> Add filter</Button>
            <div className="pt-2"><div className="label mb-1">Presets</div>
              {PRESETS.map((p) => <button key={p.name} type="button" onClick={() => setFilters(p.filters)} className="block py-0.5 text-left text-[11.5px] text-accent hover:underline">{p.name}</button>)}
              {filters.length > 0 && <button type="button" onClick={() => setFilters([])} className="mt-1 text-[11px] text-muted hover:text-ink">Clear all</button>}
            </div>
            <form className="pt-3" onSubmit={(e) => { e.preventDefault(); void run(async () => { await api.post("/screener/universe", { ticker: addTicker }); setAddTicker(""); data.refetch(); }); }}>
              <div className="label mb-1">Add a ticker to the universe</div>
              <div className="flex gap-1"><Input value={addTicker} onChange={(e) => setAddTicker(e.target.value.toUpperCase())} placeholder="e.g. SHOP" aria-label="Ticker to add" />
                <Button size="sm" type="submit" disabled={!addTicker}>Add</Button></div>
            </form>
          </div>
        </Card>
        <Card title={`Results (${rows.length} of ${data.data?.rows.length ?? 0})`} subtitle={data.data ? `${data.data.units} ${data.data.sources}` : undefined} bodyClass="p-0">
          {data.data && data.data.rows.length === 0 && !state?.running ? (
            <div className="p-4 text-[12px] text-muted">No fundamentals stored yet. Press "Refresh stale data" to load the universe ({data.data.universe_size} tickers); it fills in over a few minutes.</div>
          ) : (
            <DataTable rows={rows} columns={COLUMNS} rowKey={(r) => r.ticker} storageKey="screener" searchText={(r) => `${r.ticker} ${r.name} ${r.sector}`}
              initialSort={{ key: "market_cap", dir: "desc" }} maxHeight={640} />
          )}
        </Card>
      </div>
      {state && state.errors.length > 0 && <Note>Last refresh skipped {state.errors.length} ticker(s): {state.errors.slice(0, 5).join("; ")}</Note>}
      <Note>Universe: about 110 large US companies plus any ticker on your watchlists or in your portfolios. Fundamentals refresh daily in the background. A full-market screen would need a paid data feed.</Note>
    </div>
  );
}
