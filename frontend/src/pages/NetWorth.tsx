import { useState } from "react";
import { Link } from "react-router-dom";
import { Plus, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { Button, Input, PageHeader, Select } from "../components/ui";
import { Card, ErrorBox, LineChartSimple, Metric, Note, Unavailable, money, useAction } from "../components/fi";

interface Item { id: number; side: "asset" | "liability"; category: string; name: string; value: number; updated_at: string }
interface NW { assets: number; liabilities: number; net_worth: number; linked_portfolios_value: number | null; items: Item[];
  history: { date: string; assets: number; liabilities: number; net_worth: number }[]; formula: string }

const CATS = { asset: ["cash", "savings", "investments", "other"], liability: ["credit_card", "loan", "other"] } as const;
const LABEL: Record<string, string> = { cash: "Cash & checking", savings: "Savings", investments: "Investment accounts", credit_card: "Credit cards", loan: "Loans", other: "Other" };

export default function NetWorth() {
  const [v, setV] = useState(0);
  const nw = useApi<NW>(`/personal/networth?v=${v}`);
  const { busy, error, run } = useAction();
  const [f, setF] = useState<{ side: "asset" | "liability"; category: string; name: string; value: string }>({ side: "asset", category: "cash", name: "", value: "" });
  const d = nw.data;
  const section = (side: "asset" | "liability") => {
    const items = d?.items.filter((i) => i.side === side) ?? [];
    return (
      <Card title={side === "asset" ? "Assets" : "Liabilities"} bodyClass="p-0">
        {side === "asset" && d?.linked_portfolios_value != null && (
          <div className="flex items-center gap-2 border-b border-line-soft px-4 py-2 text-[12px]"><span className="flex-1 text-ink">Linked portfolios <span className="text-faint">(live market value)</span></span>
            <Link to="/portfolio" className="text-[11px] text-accent">View</Link><span className="num w-28 text-right">{money(d.linked_portfolios_value)}</span><span className="w-[13px]" /></div>
        )}
        {items.length ? items.map((i) => (
          <div key={i.id} className="flex items-center gap-2 border-b border-line-soft px-4 py-2 text-[12px] last:border-0">
            <span className="flex-1 text-ink">{i.name} <span className="text-faint">· {LABEL[i.category] ?? i.category} · updated {new Date(i.updated_at).toLocaleDateString()}</span></span>
            <button type="button" className="num w-28 text-right hover:text-accent" title="Update balance" onClick={() => { const x = prompt(`Current balance of ${i.name}`, String(i.value));
              if (x != null && x !== "") void run(async () => { await api.put(`/personal/balances/${i.id}`, { side: i.side, category: i.category, name: i.name, value: x }); setV((n) => n + 1); }); }}>{money(i.value)}</button>
            <button type="button" aria-label="Delete" className="text-faint hover:text-neg" onClick={() => { if (confirm(`Delete ${i.name}?`)) void run(async () => { await api.del(`/personal/balances/${i.id}`); setV((n) => n + 1); }); }}><Trash2 size={13} /></button>
          </div>
        )) : <div className="px-4 py-3 text-[12px] text-faint">None recorded.</div>}
      </Card>
    );
  };
  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Personal finance" title="Net Worth" description="Track accounts, investments and debts. Portfolio holdings are included at current market value. Click a balance to update it." />
      <ErrorBox message={error ?? nw.error} />
      {d && (
        <div className="panel grid grid-cols-3 gap-4 p-4">
          <Metric label="Net worth" value={money(d.net_worth)} valueClass={d.net_worth >= 0 ? "text-accent" : "text-neg"} />
          <Metric label="Total assets" value={money(d.assets)} />
          <Metric label="Total liabilities" value={money(d.liabilities)} />
        </div>
      )}
      <Card title="Add an account or debt">
        <form className="grid gap-2 md:grid-cols-5" onSubmit={(e) => { e.preventDefault(); void run(async () => { await api.post("/personal/balances", f); setF({ ...f, name: "", value: "" }); setV((n) => n + 1); }); }}>
          <Select value={f.side} onChange={(e) => { const side = e.target.value as "asset" | "liability"; setF({ ...f, side, category: CATS[side][0] }); }} aria-label="Asset or liability"><option value="asset">Asset</option><option value="liability">Liability</option></Select>
          <Select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} aria-label="Category">{CATS[f.side].map((c) => <option key={c} value={c}>{LABEL[c]}</option>)}</Select>
          <Input placeholder="Name (e.g. Checking)" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required aria-label="Name" />
          <Input inputMode="decimal" placeholder="Balance" value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} required aria-label="Balance" />
          <Button variant="primary" type="submit" loading={busy}><Plus size={12} /> Add</Button>
        </form>
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">{section("asset")}{section("liability")}</div>
      <Card title="Net worth history" subtitle="One point per day on which the page was opened or a balance changed" footer={d?.formula}>
        {d && d.history.length > 1 ? <LineChartSimple data={d.history} height={240} yFormat={(x) => money(x, 0)}
          series={[{ key: "net_worth", name: "Net worth" }, { key: "assets", name: "Assets", dashed: true }, { key: "liabilities", name: "Liabilities", dashed: true, color: "#F43F5E" }]} />
          : <Unavailable>History builds up as balances are recorded over time.</Unavailable>}
      </Card>
      <Note>No bank or brokerage credentials are stored; balances are entered manually. Data stays in the local database.</Note>
    </div>
  );
}
