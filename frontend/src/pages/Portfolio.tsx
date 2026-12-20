import { useEffect, useMemo, useState } from "react";
import { Plus, Trash2, Upload } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Button, Input, PageHeader, Select } from "../components/ui";
import { Bar, Card, Change, DataTable, ErrorBox, LineChartSimple, Metric, Note, Unavailable, frac, money, num, useAction, type Column } from "../components/fi";

interface Holding { ticker: string; name?: string; sector?: string; quantity: number; avg_cost: number | null; cost_basis: number; price: number | null;
  market_value: number | null; unrealized: number | null; unrealized_pct: number | null; realized: number; dividends: number; day_change: number | null; weight: number | null; open: boolean }
interface Snapshot { id: number; name: string; holdings: Holding[]; transactions: number; methodology: string;
  summary: { holdings_value: number; cash: number | null; total_value: number; unrealized: number; realized: number; dividends: number; fees: number; total_gain: number;
    invested: number; return_basis: string; total_return_pct: number | null; day_change: number | null; day_change_pct: number | null; priced: boolean; tracks_cash: boolean };
  sector_allocation: { sector: string; value: number; weight: number | null }[]; asset_allocation: { asset: string; value: number }[];
  concentration: { top_holding_weight: number | null; top5_weight: number | null; hhi: number | null; effective_positions: number | null } }
interface Tx { id: number; trade_date: string; kind: string; ticker: string | null; quantity: number | null; price: number | null; amount: number | null; fees: number; note: string }
interface Perf { available: boolean; reason?: string; start: string; time_weighted_return: number | null; time_weighted_annualized: number | null;
  money_weighted_return_annualized: number | null; curve: { date: string; cumulative: number }[];
  benchmarks: { symbol: string; total_return?: number | null; curve: { date: string; cumulative: number }[]; error?: string }[];
  correlation: { tickers: string[]; matrix: number[][]; days: number } | null; warnings: string[]; methodology: string }

const HOLDING_COLS: Column<Holding>[] = [
  { key: "ticker", label: "Ticker", render: (h) => <b className="text-ink">{h.ticker}</b> },
  { key: "name", label: "Company", render: (h) => <span className="block max-w-[160px] truncate text-muted">{h.name ?? "—"}</span> },
  { key: "sector", label: "Sector", render: (h) => <span className="text-muted">{h.sector ?? "—"}</span>, hidden: true },
  { key: "quantity", label: "Quantity", align: "right", render: (h) => num(h.quantity, 4), value: (h) => h.quantity },
  { key: "avg_cost", label: "Avg. cost", align: "right", render: (h) => money(h.avg_cost), value: (h) => h.avg_cost },
  { key: "price", label: "Price", align: "right", render: (h) => money(h.price), value: (h) => h.price },
  { key: "market_value", label: "Market value", align: "right", render: (h) => money(h.market_value), value: (h) => h.market_value },
  { key: "day_change", label: "Day", align: "right", render: (h) => <span className={h.day_change == null ? "" : h.day_change >= 0 ? "text-pos" : "text-neg"}>{money(h.day_change)}</span>, value: (h) => h.day_change },
  { key: "unrealized", label: "Unrealized", align: "right", render: (h) => <span className={(h.unrealized ?? 0) >= 0 ? "text-pos" : "text-neg"}>{money(h.unrealized)}</span>, value: (h) => h.unrealized },
  { key: "unrealized_pct", label: "Unrealized %", align: "right", render: (h) => <Change value={h.unrealized_pct} />, value: (h) => h.unrealized_pct },
  { key: "realized", label: "Realized", align: "right", render: (h) => money(h.realized), value: (h) => h.realized },
  { key: "dividends", label: "Dividends", align: "right", render: (h) => money(h.dividends), value: (h) => h.dividends },
  { key: "weight", label: "Weight", align: "right", render: (h) => frac(h.weight, 1), value: (h) => h.weight },
];

const EMPTY_TX = { trade_date: new Date().toISOString().slice(0, 10), kind: "buy", ticker: "", quantity: "", price: "", amount: "", fees: "0", note: "" };

function TxForm({ pid, onDone }: { pid: number; onDone: () => void }) {
  const [f, setF] = useState(EMPTY_TX);
  const { busy, error, run } = useAction();
  const trade = f.kind === "buy" || f.kind === "sell";
  const cash = ["dividend", "deposit", "withdrawal"].includes(f.kind);
  const set = (k: keyof typeof EMPTY_TX) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <form className="grid gap-2 md:grid-cols-4 xl:grid-cols-8" onSubmit={(e) => { e.preventDefault(); void run(async () => {
      await api.post(`/portfolios/${pid}/transactions`, { trade_date: f.trade_date, kind: f.kind, ticker: f.ticker || null, fees: f.fees || "0", note: f.note,
        quantity: trade || f.kind === "split" ? f.quantity : null, price: trade ? f.price : null, amount: cash ? f.amount : null });
      setF({ ...EMPTY_TX, kind: f.kind }); onDone(); }); }}>
      <label><span className="label mb-1 block">Date</span><Input type="date" value={f.trade_date} onChange={set("trade_date")} required /></label>
      <label><span className="label mb-1 block">Type</span><Select value={f.kind} onChange={set("kind")}>
        {["buy", "sell", "dividend", "split", "deposit", "withdrawal"].map((k) => <option key={k}>{k}</option>)}</Select></label>
      {f.kind !== "deposit" && f.kind !== "withdrawal" && <label><span className="label mb-1 block">Ticker</span><Input value={f.ticker} onChange={(e) => setF({ ...f, ticker: e.target.value.toUpperCase() })} required={f.kind !== "dividend"} /></label>}
      {(trade || f.kind === "split") && <label><span className="label mb-1 block">{f.kind === "split" ? "Ratio (new per old)" : "Quantity"}</span><Input inputMode="decimal" value={f.quantity} onChange={set("quantity")} required /></label>}
      {trade && <label><span className="label mb-1 block">Price per share</span><Input inputMode="decimal" value={f.price} onChange={set("price")} required /></label>}
      {cash && <label><span className="label mb-1 block">Amount</span><Input inputMode="decimal" value={f.amount} onChange={set("amount")} required /></label>}
      {f.kind !== "split" && <label><span className="label mb-1 block">Fees</span><Input inputMode="decimal" value={f.fees} onChange={set("fees")} /></label>}
      <label className="md:col-span-2"><span className="label mb-1 block">Note</span><Input value={f.note} onChange={set("note")} maxLength={300} /></label>
      <div className="flex items-end"><Button variant="primary" type="submit" loading={busy} className="w-full"><Plus size={12} /> Add</Button></div>
      <div className="md:col-span-4 xl:col-span-8"><ErrorBox message={error} /></div>
    </form>
  );
}

function Performance({ pid, version }: { pid: number; version: number }) {
  const [bench, setBench] = useState("^GSPC,^IXIC");
  const [applied, setApplied] = useState("^GSPC,^IXIC");
  const perf = useApi<Perf>(`/portfolios/${pid}/performance?benchmarks=${encodeURIComponent(applied)}&v=${version}`);
  const chart = useMemo(() => {
    if (!perf.data?.available) return [];
    const rows: Record<string, Record<string, number | string>> = {};
    perf.data.curve.forEach((p) => { rows[p.date] = { date: p.date, Portfolio: p.cumulative * 100 }; });
    perf.data.benchmarks.forEach((b) => b.curve.forEach((p) => { if (rows[p.date]) rows[p.date][b.symbol] = p.cumulative * 100; }));
    return Object.values(rows);
  }, [perf.data]);
  const d = perf.data;
  return (
    <Card title="Performance vs benchmarks" subtitle="Time-weighted cumulative return, %"
      action={<form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); setApplied(bench); }}>
        <Input value={bench} onChange={(e) => setBench(e.target.value.toUpperCase())} aria-label="Benchmarks" className="w-48 py-1" title="Comma-separated symbols, e.g. ^GSPC,^IXIC,VTI" />
        <Button size="sm" type="submit">Compare</Button></form>}
      footer={d?.methodology}>
      {perf.error ? <ErrorBox message={perf.error} /> : !d ? <div className="skeleton h-60 rounded" /> : !d.available ? <Unavailable>{d.reason}</Unavailable> : (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Metric label="Time-weighted return" value={frac(d.time_weighted_return, 2, true)} sub={`since ${d.start}`} />
            <Metric label="TWR annualized" value={frac(d.time_weighted_annualized, 2, true)} sub={d.time_weighted_annualized == null ? "needs 1+ year" : undefined} />
            <Metric label="Money-weighted (IRR, annual)" value={frac(d.money_weighted_return_annualized, 2, true)} />
            <div className="space-y-0.5 text-[11.5px]">{d.benchmarks.map((b) => <div key={b.symbol} className="flex justify-between"><span className="text-muted">{b.symbol}</span>{b.error ? <span className="text-faint">n/a</span> : <Change value={b.total_return ?? null} />}</div>)}</div>
          </div>
          {d.warnings.map((w) => <ErrorBox key={w} message={w} />)}
          <LineChartSimple data={chart} height={240} yFormat={(v) => `${v.toFixed(1)}%`} zero
            series={[{ key: "Portfolio", name: "Portfolio" }, ...d.benchmarks.filter((b) => !b.error).map((b) => ({ key: b.symbol, name: b.symbol, dashed: true }))]} />
          {d.correlation && (
            <div><div className="label mb-1">Correlation of holdings (daily returns, last {d.correlation.days} days)</div>
              <div className="overflow-x-auto"><table className="text-[11px]"><thead><tr><th />{d.correlation.tickers.map((t) => <th key={t} className="px-2 text-muted">{t}</th>)}</tr></thead>
                <tbody>{d.correlation.matrix.map((row, i) => <tr key={i}><td className="pr-2 text-muted">{d.correlation!.tickers[i]}</td>{row.map((v, j) => (
                  <td key={j} className="num px-2 py-0.5 text-center" style={{ background: `rgba(20,184,166,${Math.max(0, v) * 0.35})` }}>{v.toFixed(2)}</td>))}</tr>)}</tbody></table></div>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

export default function Portfolio() {
  const list = useApi<{ portfolios: { id: number; name: string; transactions: number }[] }>("/portfolios");
  const [pid, setPid] = useState<number | null>(null);
  const [version, setVersion] = useState(0);
  const [newName, setNewName] = useState("");
  const { busy, error, run } = useAction();
  useEffect(() => {
    if (list.data && (pid === null || !list.data.portfolios.some((p) => p.id === pid))) setPid(list.data.portfolios[0]?.id ?? null);
  }, [list.data, pid]);
  const snap = useApi<Snapshot>(pid ? `/portfolios/${pid}?v=${version}` : null);
  const txs = useApi<{ transactions: Tx[] }>(pid ? `/portfolios/${pid}/transactions?v=${version}` : null);
  const bump = () => { setVersion((v) => v + 1); list.refetch(); };
  const s = snap.data?.summary;
  const current = list.data?.portfolios.find((p) => p.id === pid);
  const txCols: Column<Tx>[] = [
    { key: "trade_date", label: "Date" }, { key: "kind", label: "Type" }, { key: "ticker", label: "Ticker", render: (t) => t.ticker ?? "—" },
    { key: "quantity", label: "Qty / ratio", align: "right", render: (t) => num(t.quantity, 4), value: (t) => t.quantity },
    { key: "price", label: "Price", align: "right", render: (t) => money(t.price), value: (t) => t.price },
    { key: "amount", label: "Amount", align: "right", render: (t) => money(t.amount), value: (t) => t.amount },
    { key: "fees", label: "Fees", align: "right", render: (t) => money(t.fees), value: (t) => t.fees },
    { key: "note", label: "Note", render: (t) => <span className="text-muted">{t.note}</span> },
    { key: "del", label: "", render: (t) => <button type="button" aria-label="Delete transaction" className="text-faint hover:text-neg"
      onClick={() => { if (confirm("Delete this transaction?")) void run(async () => { await api.del(`/portfolios/${pid}/transactions/${t.id}`); bump(); }); }}><Trash2 size={13} /></button> },
  ];

  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Investments" title="Portfolio" description="Record transactions manually or by CSV. Holdings, cost basis, returns and allocation are computed from the ledger." />
      <ErrorBox message={error ?? list.error ?? snap.error} />
      <div className="flex flex-wrap items-center gap-2">
        {list.data?.portfolios.map((p) => (
          <button key={p.id} type="button" onClick={() => setPid(p.id)} className={cn("rounded-md border px-3 py-1.5 text-[12px]", p.id === pid ? "border-accent bg-accent/10 text-ink" : "border-line text-muted hover:text-ink")}>{p.name}</button>
        ))}
        <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); void run(async () => { const p = await api.post<{ id: number }>("/portfolios", { name: newName }); setNewName(""); setPid(p.id); list.refetch(); }); }}>
          <Input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="New portfolio" aria-label="New portfolio name" className="w-40 py-1.5" />
          <Button size="sm" type="submit" disabled={!newName.trim()} loading={busy}><Plus size={12} /> Create</Button>
        </form>
        {current && <>
          <Button size="sm" variant="ghost" onClick={() => { const name = prompt("Rename portfolio", current.name); if (name) void run(async () => { await api.patch(`/portfolios/${current.id}`, { name }); list.refetch(); }); }}>Rename</Button>
          <Button size="sm" variant="danger" onClick={() => { if (confirm(`Delete "${current.name}" and all its transactions?`)) void run(async () => { await api.del(`/portfolios/${current.id}`); setPid(null); list.refetch(); }); }}>Delete</Button>
        </>}
      </div>
      {!pid ? <Unavailable>No portfolios yet. Create one to start recording transactions.</Unavailable> : (
        <>
          {s && (
            <div className="panel grid grid-cols-2 gap-4 p-4 md:grid-cols-4 xl:grid-cols-7">
              <Metric label="Total value" value={money(s.total_value)} sub={s.tracks_cash ? `incl. cash ${money(s.cash)}` : "holdings only"} />
              <Metric label="Day change" value={money(s.day_change)} sub={frac(s.day_change_pct, 2, true)} valueClass={(s.day_change ?? 0) >= 0 ? "text-pos" : "text-neg"} />
              <Metric label="Total gain" value={money(s.total_gain)} sub={`${frac(s.total_return_pct, 2, true)} of ${s.return_basis}`} valueClass={s.total_gain >= 0 ? "text-pos" : "text-neg"} />
              <Metric label="Unrealized" value={money(s.unrealized)} />
              <Metric label="Realized" value={money(s.realized)} />
              <Metric label="Dividends" value={money(s.dividends)} />
              <Metric label="Fees paid" value={money(s.fees)} />
            </div>
          )}
          {s && !s.priced && <ErrorBox message="Some holdings have no current price; totals and weights exclude them." />}
          <Card title="Holdings" subtitle={snap.data?.methodology} bodyClass="p-0">
            <DataTable rows={(snap.data?.holdings ?? []).filter((h) => h.open)} columns={HOLDING_COLS} rowKey={(h) => h.ticker} storageKey="holdings"
              searchText={(h) => `${h.ticker} ${h.name ?? ""}`} initialSort={{ key: "market_value", dir: "desc" }} empty="No open positions." />
          </Card>
          <div className="grid gap-4 xl:grid-cols-3">
            <Card title="Sector allocation">{snap.data?.sector_allocation.length ? snap.data.sector_allocation.map((x) => (
              <div key={x.sector} className="mb-1.5 text-[12px]"><div className="flex justify-between"><span className="text-muted">{x.sector}</span><span className="num text-ink">{frac(x.weight, 1)}</span></div><Bar value={x.weight ?? 0} max={1} /></div>
            )) : <Unavailable>No priced holdings.</Unavailable>}</Card>
            <Card title="Asset allocation">{snap.data?.asset_allocation.map((x) => (
              <div key={x.asset} className="mb-1.5 flex justify-between text-[12px]"><span className="text-muted">{x.asset}</span><span className="num text-ink">{money(x.value)} ({frac(s?.total_value ? x.value / s.total_value : null, 1)})</span></div>
            ))}{!s?.tracks_cash && <Note>Record deposits and withdrawals to track cash.</Note>}</Card>
            <Card title="Concentration" footer="HHI = sum of squared weights; effective positions = 1 / HHI.">
              <div className="grid grid-cols-2 gap-3">
                <Metric label="Largest holding" value={frac(snap.data?.concentration.top_holding_weight, 1)} />
                <Metric label="Top 5" value={frac(snap.data?.concentration.top5_weight, 1)} />
                <Metric label="HHI" value={num(snap.data?.concentration.hhi, 3)} />
                <Metric label="Effective positions" value={num(snap.data?.concentration.effective_positions, 1)} />
              </div>
            </Card>
          </div>
          <Performance pid={pid} version={version} />
          <Card title="Add transaction" subtitle="Buys and sells are per share; record splits as a ratio and dividends as a cash amount">
            <TxForm pid={pid} onDone={bump} />
          </Card>
          <Card title="Transaction history" bodyClass="p-0" action={
            <label className="flex cursor-pointer items-center gap-1 rounded-md border border-line px-2 py-1 text-[11px] text-muted hover:text-ink">
              <Upload size={12} /> Import CSV
              <input type="file" accept=".csv,text/csv" className="hidden" onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (!file) return;
                const form = new FormData(); form.append("file", file);
                void run(async () => { const r = await api.upload<{ imported: number }>(`/portfolios/${pid}/import`, form); alert(`Imported ${r.imported} transactions.`); bump(); }); }} />
            </label>}
            footer="CSV columns: date (YYYY-MM-DD), type (buy|sell|dividend|split|deposit|withdrawal), ticker, quantity, price, amount, fees, note. All rows are validated together; nothing is saved if any row fails.">
            <DataTable rows={txs.data?.transactions ?? []} columns={txCols} rowKey={(t) => t.id} searchText={(t) => `${t.ticker ?? ""} ${t.kind} ${t.note}`} maxHeight={420} empty="No transactions yet." />
          </Card>
        </>
      )}
    </div>
  );
}
