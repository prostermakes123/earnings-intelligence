import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Save, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Button, Input, PageHeader, TabPanel, Tabs } from "../components/ui";
import { Card, ErrorBox, Metric, Note, Unavailable, compact, frac, money, num, pts, useAction } from "../components/fi";

interface Assumptions { revenue: number; growth: number[]; operating_margin: number[]; tax_rate: number; da_pct: number; capex_pct: number; nwc_pct: number;
  wacc: number; terminal_growth: number; net_debt: number; shares: number | null }
interface Defaults { ticker: string; company: string; units: string; assumptions: Assumptions; provenance: Record<string, string>; price: number | null; source: string;
  historical: Record<string, number | string>[] }
interface Row { year: number; revenue: number; growth: number; ebit: number; nopat: number; da: number; capex: number; change_nwc: number; fcf: number; discount_factor: number; pv_fcf: number }
interface DCF { projection: Row[]; pv_fcf_sum: number; terminal_value: number; pv_terminal_value: number; enterprise_value: number; equity_value: number; value_per_share: number;
  warnings: string[]; upside_vs_price: number | null; disclaimer: string; sensitivity: { wacc: number[]; terminal_growth: number[]; value_per_share: (number | null)[][] };
  scenarios: Record<string, { value_per_share?: number; growth_shift?: number; margin_shift?: number; error?: string }> }

const SCALARS: [keyof Assumptions, string, boolean][] = [["revenue", "Base revenue (USD M)", false], ["tax_rate", "Tax rate", true], ["da_pct", "D&A % of revenue", true],
  ["capex_pct", "CapEx % of revenue", true], ["nwc_pct", "Working capital % of revenue change", true], ["wacc", "WACC", true], ["terminal_growth", "Terminal growth", true],
  ["net_debt", "Net debt (USD M)", false], ["shares", "Diluted shares (M)", false]];

function DCFTab() {
  const initial = useSearchParams()[0].get("ticker")?.toUpperCase() ?? ""; // deep link from a company tab
  const [ticker, setTicker] = useState(initial);
  const [d, setD] = useState<Defaults | null>(null);
  const [a, setA] = useState<Assumptions | null>(null);
  const [result, setResult] = useState<DCF | null>(null);
  const { busy, error, run } = useAction();
  const saved = useApi<{ models: { id: number; ticker: string; name: string; created_at: string; value_per_share: number; assumptions: Assumptions }[] }>("/valuation/models");
  const load = () => void run(async () => { const x = await api.get<Defaults>(`/valuation/defaults/${encodeURIComponent(ticker)}`); setD(x); setA(x.assumptions); setResult(null); });
  useEffect(() => { if (initial) load(); }, [initial]); // eslint-disable-line react-hooks/exhaustive-deps
  const calc = (next = a) => void run(async () => { if (next) setResult(await api.post<DCF>("/valuation/dcf", { ...next, price: d?.price ?? null })); });
  const pctInput = (value: number, onChange: (v: number) => void, label: string) => (
    <Input inputMode="decimal" aria-label={label} defaultValue={(value * 100).toFixed(2)} key={`${label}-${value}`} className="py-1 text-right"
      onBlur={(e) => { const v = Number(e.target.value); if (Number.isFinite(v)) onChange(v / 100); }} />
  );
  return (
    <div className="space-y-4">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); load(); }}>
        <label><span className="label mb-1 block">Ticker</span><Input value={ticker} required placeholder="e.g. MSFT" onChange={(e) => setTicker(e.target.value.toUpperCase())} className="w-32" /></label>
        <Button type="submit" variant={a ? "secondary" : "primary"} loading={busy}>Load SEC financials & defaults</Button>
        {a && <Button variant="primary" type="button" onClick={() => calc()} loading={busy}>Calculate</Button>}
      </form>
      <ErrorBox message={error} />
      {!a || !d ? <Unavailable>Load a company to pre-fill assumptions from its 10-K filings. Every input is editable.</Unavailable> : (
        <>
          <Card title={`${d.company} — assumptions`} subtitle={`${d.units}. ${d.source}. Edit a value, then click outside it.`}>
            <div className="grid gap-4 xl:grid-cols-2">
              <div>
                <table className="w-full text-[12px]"><thead><tr className="text-[12px] text-muted"><th className="text-left">Year</th>{[1, 2, 3, 4, 5].map((y) => <th key={y} className="px-1">{y}</th>)}</tr></thead>
                  <tbody>
                    {(["growth", "operating_margin"] as const).map((k) => (
                      <tr key={k}><td className="pr-2 text-muted">{k === "growth" ? "Revenue growth %" : "Operating margin %"}</td>
                        {a[k].map((v, i) => <td key={i} className="px-1 py-0.5">{pctInput(v, (nv) => setA({ ...a, [k]: a[k].map((x, j) => (j === i ? nv : x)) }), `${k} year ${i + 1}`)}</td>)}</tr>
                    ))}
                  </tbody></table>
                <Note>{d.provenance.growth}. {d.provenance.operating_margin}.</Note>
              </div>
              <div className="grid grid-cols-2 gap-2">
                {SCALARS.map(([k, label, isPct]) => (
                  <label key={k} className="text-[12px]"><span className="text-muted">{label}{isPct ? " %" : ""}</span>
                    {isPct ? pctInput(a[k] as number, (v) => setA({ ...a, [k]: v }), label) : (
                      <Input inputMode="decimal" aria-label={label} defaultValue={String(a[k] ?? "")} key={`${k}-${a[k]}`} className="py-1 text-right"
                        onBlur={(e) => { const v = Number(e.target.value); if (e.target.value !== "" && Number.isFinite(v)) setA({ ...a, [k]: v }); }} />)}
                    <span className="block text-[12px] text-faint">{d.provenance[k]}</span></label>
                ))}
              </div>
            </div>
          </Card>
          {result && (
            <>
              <div className="panel grid grid-cols-2 gap-4 p-4 md:grid-cols-5">
                <Metric label="Implied value / share" value={money(result.value_per_share)} valueClass="text-accent" />
                <Metric label="Current price" value={money(d.price)} sub={result.upside_vs_price == null ? undefined : `${frac(result.upside_vs_price, 1, true)} vs implied`} />
                <Metric label="Enterprise value" value={compact(result.enterprise_value * 1e6, "$")} />
                <Metric label="Equity value" value={compact(result.equity_value * 1e6, "$")} />
                <Metric label="Terminal value share of EV" value={frac(result.pv_terminal_value / result.enterprise_value, 0)} />
              </div>
              {result.warnings.map((w) => <ErrorBox key={w} message={w} />)}
              <Card title="Five-year projection" subtitle="USD millions; FCF = EBIT × (1 − tax) + D&A − CapEx − ΔNWC" bodyClass="p-0" footer={result.disclaimer}>
                <div className="overflow-x-auto"><table className="w-full text-[12px]"><thead className="text-[12px] text-muted"><tr>
                  {["Year", "Revenue", "Growth", "EBIT", "NOPAT", "D&A", "CapEx", "ΔNWC", "FCF", "Discount", "PV of FCF"].map((h) => <th key={h} className="px-3 py-2 text-right first:text-left">{h}</th>)}</tr></thead>
                  <tbody>{result.projection.map((r) => <tr key={r.year} className="border-t border-line-soft">
                    <td className="px-3 py-1.5">{r.year}</td>{[r.revenue].map((v, i) => <td key={i} className="num px-3 text-right">{num(v, 0)}</td>)}
                    <td className="num px-3 text-right">{frac(r.growth, 1)}</td>{[r.ebit, r.nopat, r.da, r.capex, r.change_nwc, r.fcf].map((v, i) => <td key={i} className="num px-3 text-right">{num(v, 0)}</td>)}
                    <td className="num px-3 text-right">{num(r.discount_factor, 3)}</td><td className="num px-3 text-right">{num(r.pv_fcf, 0)}</td></tr>)}
                    <tr className="border-t border-line"><td className="px-3 py-1.5 text-muted" colSpan={9}>Terminal value {num(result.terminal_value, 0)} (Gordon growth), present value</td><td /><td className="num px-3 text-right">{num(result.pv_terminal_value, 0)}</td></tr>
                  </tbody></table></div>
              </Card>
              <div className="grid gap-4 xl:grid-cols-2">
                <Card title="Sensitivity: value per share" subtitle="Rows WACC, columns terminal growth">
                  <table className="w-full text-[12px]"><thead><tr><th className="text-left text-[12px] text-muted">WACC \ g</th>{result.sensitivity.terminal_growth.map((g) => <th key={g} className="num text-muted">{pts(g * 100, 1)}</th>)}</tr></thead>
                    <tbody>{result.sensitivity.wacc.map((w, i) => <tr key={w}><td className="num text-muted">{pts(w * 100, 1)}</td>{result.sensitivity.value_per_share[i].map((v, j) => (
                      <td key={j} className={cn("num px-1 py-0.5 text-center", i === 2 && j === 2 && "bg-accent/15 text-ink")}>{v == null ? "n/a" : num(v, 0)}</td>))}</tr>)}</tbody></table>
                </Card>
                <Card title="Scenarios" subtitle="Bear/bull shift growth and margin by 3 percentage points each year">
                  <div className="grid grid-cols-3 gap-3">{(["bear", "base", "bull"] as const).map((k) => (
                    <Metric key={k} label={k} value={result.scenarios[k]?.error ? "n/a" : money(result.scenarios[k]?.value_per_share ?? null)} sub={result.scenarios[k]?.error} />))}</div>
                  <form className="mt-4 flex gap-1" onSubmit={(e) => { e.preventDefault(); const name = (new FormData(e.currentTarget).get("name") as string) || `${d.ticker} DCF`;
                    void run(async () => { await api.post("/valuation/models", { ticker: d.ticker, name, assumptions: a }); saved.refetch(); }); }}>
                    <Input name="name" placeholder="Model name" aria-label="Model name" className="py-1" /><Button size="sm" type="submit"><Save size={12} /> Save model</Button>
                  </form>
                </Card>
              </div>
            </>
          )}
          <Card title="Historical financials (10-K)" subtitle="USD; as originally reported" bodyClass="p-0">
            <div className="overflow-x-auto"><table className="w-full text-[12px]"><thead className="text-[12px] text-muted"><tr>
              {["FY", "Revenue", "Operating income", "Net income", "D&A", "CapEx", "Op. cash flow", "Cash", "LT debt", "Diluted EPS"].map((h) => <th key={h} className="px-3 py-2 text-right first:text-left">{h}</th>)}</tr></thead>
              <tbody>{d.historical.map((y) => <tr key={String(y.year)} className="border-t border-line-soft"><td className="px-3 py-1.5">{String(y.year)}</td>
                {["revenue", "operating_income", "net_income", "depreciation_amortization", "capital_expenditures", "operating_cash_flow", "cash", "long_term_debt"].map((k) => <td key={k} className="num px-3 text-right">{compact(y[k] as number | undefined)}</td>)}
                <td className="num px-3 text-right">{num(y.eps_diluted as number | undefined)}</td></tr>)}</tbody></table></div>
          </Card>
        </>
      )}
      <Card title="Saved models" bodyClass="p-0">
        {saved.data?.models.length ? saved.data.models.map((m) => (
          <div key={m.id} className="flex items-center gap-3 border-b border-line-soft px-4 py-2 text-[12px] last:border-0">
            <b className="text-ink">{m.ticker}</b><span className="text-muted">{m.name}</span><span className="num ml-auto">{money(m.value_per_share)}</span>
            <span className="text-faint">{new Date(m.created_at).toLocaleDateString()}</span>
            <button type="button" className="text-accent hover:underline" onClick={() => void run(async () => { setTicker(m.ticker); const x = await api.get<Defaults>(`/valuation/defaults/${m.ticker}`); setD(x); setA(m.assumptions);
              setResult(await api.post<DCF>("/valuation/dcf", { ...m.assumptions, price: x.price })); })}>Open</button>
            <button type="button" aria-label="Delete model" className="text-faint hover:text-neg" onClick={() => void run(async () => { await api.del(`/valuation/models/${m.id}`); saved.refetch(); })}><Trash2 size={13} /></button>
          </div>
        )) : <div className="p-4 text-[12px] text-faint">No saved models.</div>}
      </Card>
    </div>
  );
}

interface Comp { ticker: string; name: string; market_cap: number | null; enterprise_value: number | null; revenue: number | null; ebitda: number | null; ebit: number | null;
  net_income: number | null; pe: number | null; ev_ebitda: number | null; ev_revenue: number | null; revenue_growth: number | null; operating_margin: number | null; price: number | null }
interface Comps { target: Comp; peers: Comp[]; errors: string[]; implied: Record<string, { median: number | null; implied_price: number | null; peers_used: number; note?: string }>;
  medians: Record<string, number | null>; units: string; peer_source: string }

function CompsTab() {
  const [ticker, setTicker] = useState("");
  const [peers, setPeers] = useState("");
  const [data, setData] = useState<Comps | null>(null);
  const { busy, error, run } = useAction();
  const row = (c: Comp, cls = "") => (
    <tr key={c.ticker} className={cn("border-t border-line-soft", cls)}>
      <td className="px-3 py-1.5"><b className="text-ink">{c.ticker}</b> <span className="text-muted">{c.name}</span></td>
      {[c.market_cap, c.enterprise_value, c.revenue, c.ebitda, c.ebit, c.net_income].map((v, i) => <td key={i} className="num px-3 text-right">{compact(v == null ? null : v * 1e6, "$")}</td>)}
      {[c.pe, c.ev_ebitda, c.ev_revenue].map((v, i) => <td key={i} className="num px-3 text-right">{num(v, 1)}</td>)}
      <td className="num px-3 text-right">{pts(c.revenue_growth)}</td><td className="num px-3 text-right">{pts(c.operating_margin)}</td>
    </tr>
  );
  return (
    <div className="space-y-4">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => setData(await api.get<Comps>(`/valuation/comps/${encodeURIComponent(ticker)}${peers ? `?peers=${encodeURIComponent(peers)}` : ""}`))); }}>
        <label><span className="label mb-1 block">Target</span><Input value={ticker} required placeholder="e.g. MSFT" onChange={(e) => setTicker(e.target.value.toUpperCase())} className="w-28" /></label>
        <label><span className="label mb-1 block">Peers (optional, comma-separated)</span><Input value={peers} onChange={(e) => setPeers(e.target.value.toUpperCase())} placeholder="blank = industry peers" className="w-72" /></label>
        <Button variant="primary" type="submit" loading={busy}>Build comparison</Button>
      </form>
      <ErrorBox message={error} />
      {busy && <Note>Fetching fundamentals for each peer (Finnhub allows 60 requests a minute, so this can take 15–30 seconds).</Note>}
      {data && (
        <>
          <Card title="Comparable companies" subtitle={`${data.units} Peers: ${data.peer_source}.`} bodyClass="p-0">
            <div className="overflow-x-auto"><table className="w-full text-[12px]"><thead className="text-[12px] text-muted"><tr>
              {["Company", "Market cap", "EV", "Revenue", "EBITDA", "EBIT", "Net income", "P/E", "EV/EBITDA", "EV/Rev.", "Rev. growth", "Op. margin"].map((h) => <th key={h} className="px-3 py-2 text-right first:text-left">{h}</th>)}</tr></thead>
              <tbody>{row(data.target, "bg-accent/[0.06]")}{data.peers.map((p) => row(p))}
                <tr className="border-t border-line text-muted"><td className="px-3 py-1.5">Peer median</td><td colSpan={6} />
                  {["pe", "ev_ebitda", "ev_revenue"].map((k) => <td key={k} className="num px-3 text-right">{num(data.medians[k], 1)}</td>)}
                  <td className="num px-3 text-right">{pts(data.medians.revenue_growth)}</td><td className="num px-3 text-right">{pts(data.medians.operating_margin)}</td></tr>
              </tbody></table></div>
          </Card>
          <Card title="Implied value per share (median peer multiple × target metric)" footer="Estimates under the assumption that the target deserves the peer median multiple; not a price target.">
            <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
              <Metric label="Current price" value={money(data.target.price)} />
              {([["pe", "P/E"], ["ev_ebitda", "EV/EBITDA"], ["ev_revenue", "EV/Revenue"]] as const).map(([k, l]) => (
                <Metric key={k} label={`${l} (median ${num(data.implied[k]?.median, 1)})`} value={money(data.implied[k]?.implied_price ?? null)}
                  sub={data.implied[k]?.note ?? `${data.implied[k]?.peers_used} peers`} />))}
            </div>
          </Card>
          {data.errors.length > 0 && <Note>Skipped: {data.errors.join("; ")}</Note>}
        </>
      )}
    </div>
  );
}

export default function Valuation() {
  const [tab, setTab] = useState<"dcf" | "comps">("dcf");
  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Investments" title="Valuation" description="Discounted cash flow with editable assumptions, sensitivity and scenarios, and comparable-company multiples. Estimates, not price targets." />
      <Tabs panelId="val-panel" tabs={[{ value: "dcf", label: "DCF" }, { value: "comps", label: "Comparable companies" }]} value={tab} onChange={setTab} />
      <TabPanel id="val-panel" value={tab}>{tab === "dcf" ? <DCFTab /> : <CompsTab />}</TabPanel>
    </div>
  );
}
