import { useState } from "react";
import { Plus, Trash2, Upload } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Button, Input, PageHeader, Select } from "../components/ui";
import { Bar, Card, DataTable, ErrorBox, LineChartSimple, Metric, Note, Unavailable, frac, money, useAction, type Column } from "../components/fi";

interface Report { month: string; income: number; spending: number; net: number; savings_rate: number | null; total_budget: number; budget_used: number | null;
  budget_available: number | null; categories: { category: string; spent: number; limit: number | null; used: number | null }[]; trend: { month: string; income: number; spending: number }[] }
interface Flow { id: number; kind: "income" | "expense"; flow_date: string; amount: number; category: string; description: string }
interface Category { id: number; name: string; monthly_limit: number }
interface Recurring { id: number; kind: string; amount: number; category: string; description: string; start_month: string; end_month: string | null }
interface Goal { id: number; name: string; target_amount: number; current_amount: number; target_date: string | null; progress: number; monthly_needed?: number }

const thisMonth = () => new Date().toISOString().slice(0, 7);
const today = () => new Date().toISOString().slice(0, 10);

export default function Budgeting() {
  const [month, setMonth] = useState(thisMonth());
  const [v, setV] = useState(0);
  const bump = () => setV((x) => x + 1);
  const report = useApi<Report>(`/personal/report?month=${month}&v=${v}`);
  const flows = useApi<{ flows: Flow[] }>(`/personal/flows?month=${month}&v=${v}`);
  const cats = useApi<{ categories: Category[] }>(`/personal/categories?v=${v}`);
  const recurring = useApi<{ recurring: Recurring[] }>(`/personal/recurring?v=${v}`);
  const goals = useApi<{ goals: Goal[] }>(`/personal/goals?v=${v}`);
  const { busy, error, run } = useAction();
  const [flow, setFlow] = useState({ kind: "expense", flow_date: today(), amount: "", category: "", description: "" });
  const [cat, setCat] = useState({ name: "", monthly_limit: "" });
  const [rec, setRec] = useState({ kind: "expense", amount: "", category: "", description: "", start_month: thisMonth(), end_month: "" });
  const [goal, setGoal] = useState({ name: "", target_amount: "", current_amount: "0", target_date: "" });
  const r = report.data;
  const catNames = cats.data?.categories.map((c) => c.name) ?? [];
  const del = (path: string, what: string) => { if (confirm(`Delete this ${what}?`)) void run(async () => { await api.del(path); bump(); }); };
  const trash = (path: string, what: string) => <button type="button" aria-label={`Delete ${what}`} className="text-faint hover:text-neg" onClick={() => del(path, what)}><Trash2 size={13} /></button>;
  const flowCols: Column<Flow>[] = [
    { key: "flow_date", label: "Date" }, { key: "kind", label: "Type", render: (x) => <span className={x.kind === "income" ? "text-pos" : "text-muted"}>{x.kind}</span> },
    { key: "category", label: "Category" }, { key: "description", label: "Description", render: (x) => <span className="text-muted">{x.description}</span> },
    { key: "amount", label: "Amount", align: "right", render: (x) => <span className={x.kind === "income" ? "text-pos" : "text-ink"}>{x.kind === "income" ? "+" : "−"}{money(x.amount)}</span>, value: (x) => (x.kind === "income" ? x.amount : -x.amount) },
    { key: "del", label: "", render: (x) => trash(`/personal/flows/${x.id}`, "transaction") },
  ];

  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Personal finance" title="Budget" description="Income, spending, category budgets, recurring items and savings goals. Stored only in your local database."
        actions={<label className="flex items-center gap-2 text-[12px] text-muted">Month<Input type="month" value={month} onChange={(e) => e.target.value && setMonth(e.target.value)} className="w-40 py-1.5" /></label>} />
      <ErrorBox message={error ?? report.error} />
      {r && (
        <div className="panel grid grid-cols-2 gap-4 p-4 md:grid-cols-5">
          <Metric label="Income" value={money(r.income)} valueClass="text-pos" />
          <Metric label="Spending" value={money(r.spending)} />
          <Metric label="Net" value={money(r.net)} valueClass={r.net >= 0 ? "text-pos" : "text-neg"} />
          <Metric label="Savings rate" value={frac(r.savings_rate, 1)} sub="(income − spending) / income" />
          <Metric label="Budget remaining" value={money(r.budget_available)} sub={r.budget_used == null ? "no budgets set" : `${frac(r.budget_used, 0)} of ${money(r.total_budget, 0)} used`} />
        </div>
      )}
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Spending by category" subtitle="Recorded transactions plus active recurring items">
          {r?.categories.length ? r.categories.map((c) => (
            <div key={c.category} className="mb-2 text-[12px]">
              <div className="flex justify-between"><span className="text-ink">{c.category}</span>
                <span className={cn("num", c.used != null && c.used > 1 ? "text-neg" : "text-muted")}>{money(c.spent)}{c.limit != null ? ` / ${money(c.limit, 0)}` : ""}</span></div>
              <Bar value={c.limit ? c.spent : 0} max={c.limit ?? 1} color={c.used != null && c.used > 1 ? "#F43F5E" : c.used != null && c.used > 0.85 ? "#F59E0B" : "#14B8A6"} />
            </div>
          )) : <Unavailable>No spending or budgets for this month.</Unavailable>}
        </Card>
        <Card title="Last 12 months">{r ? <LineChartSimple data={r.trend} xKey="month" height={230} yFormat={(x) => money(x, 0)}
          series={[{ key: "income", name: "Income", color: "#22C55E" }, { key: "spending", name: "Spending", color: "#F43F5E" }]} /> : <div className="skeleton h-56 rounded" />}</Card>
      </div>

      <Card title="Add income or expense">
        <form className="grid gap-2 md:grid-cols-6" onSubmit={(e) => { e.preventDefault(); void run(async () => {
          await api.post("/personal/flows", { ...flow, category: flow.category || "Uncategorized" }); setFlow({ ...flow, amount: "", description: "" }); bump(); }); }}>
          <Select value={flow.kind} onChange={(e) => setFlow({ ...flow, kind: e.target.value })} aria-label="Type"><option>expense</option><option>income</option></Select>
          <Input type="date" value={flow.flow_date} onChange={(e) => setFlow({ ...flow, flow_date: e.target.value })} required aria-label="Date" />
          <Input inputMode="decimal" placeholder="Amount" value={flow.amount} onChange={(e) => setFlow({ ...flow, amount: e.target.value })} required aria-label="Amount" />
          <Input list="budget-cats" placeholder="Category" value={flow.category} onChange={(e) => setFlow({ ...flow, category: e.target.value })} aria-label="Category" />
          <Input placeholder="Description" value={flow.description} onChange={(e) => setFlow({ ...flow, description: e.target.value })} aria-label="Description" />
          <Button variant="primary" type="submit" loading={busy}><Plus size={12} /> Add</Button>
          <datalist id="budget-cats">{catNames.map((c) => <option key={c} value={c} />)}</datalist>
        </form>
      </Card>

      <Card title={`Transactions in ${month}`} bodyClass="p-0" action={
        <label className="flex cursor-pointer items-center gap-1 rounded-md border border-line px-2 py-1 text-[11px] text-muted hover:text-ink"><Upload size={12} /> Import CSV
          <input type="file" accept=".csv,text/csv" className="hidden" onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (!file) return;
            const form = new FormData(); form.append("file", file);
            void run(async () => { const x = await api.upload<{ imported: number; skipped_duplicates: number }>("/personal/flows/import", form);
              alert(`Imported ${x.imported} rows; skipped ${x.skipped_duplicates} already imported.`); bump(); }); }} /></label>}
        footer="CSV columns: date (YYYY-MM-DD), amount, description, category, and optional type (income|expense). Without type, negative amounts are expenses. Re-importing the same file skips rows already imported.">
        <DataTable rows={flows.data?.flows ?? []} columns={flowCols} rowKey={(x) => x.id} searchText={(x) => `${x.category} ${x.description}`} maxHeight={380} empty="No transactions this month." />
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Category budgets" subtitle="Monthly limits">
          <form className="mb-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => { await api.post("/personal/categories", cat); setCat({ name: "", monthly_limit: "" }); bump(); }); }}>
            <Input placeholder="Category" value={cat.name} onChange={(e) => setCat({ ...cat, name: e.target.value })} required aria-label="Category name" />
            <Input inputMode="decimal" placeholder="Monthly limit" value={cat.monthly_limit} onChange={(e) => setCat({ ...cat, monthly_limit: e.target.value })} required aria-label="Monthly limit" className="w-36" />
            <Button type="submit" loading={busy}><Plus size={12} /></Button>
          </form>
          {cats.data?.categories.map((c) => (
            <div key={c.id} className="flex items-center gap-2 border-t border-line-soft py-1.5 text-[12px]"><span className="flex-1 text-ink">{c.name}</span>
              <button type="button" className="num text-muted hover:text-ink" title="Change limit" onClick={() => { const x = prompt(`Monthly limit for ${c.name}`, String(c.monthly_limit));
                if (x != null && x !== "") void run(async () => { await api.put(`/personal/categories/${c.id}`, { name: c.name, monthly_limit: x }); bump(); }); }}>{money(c.monthly_limit)}</button>
              {trash(`/personal/categories/${c.id}`, "category")}</div>
          ))}
        </Card>
        <Card title="Recurring income and expenses" subtitle="Counted automatically in every month they are active">
          <form className="mb-3 grid gap-2 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); void run(async () => {
            await api.post("/personal/recurring", { ...rec, category: rec.category || "Uncategorized", end_month: rec.end_month || null }); setRec({ ...rec, amount: "", description: "" }); bump(); }); }}>
            <Select value={rec.kind} onChange={(e) => setRec({ ...rec, kind: e.target.value })} aria-label="Type"><option>expense</option><option>income</option></Select>
            <Input inputMode="decimal" placeholder="Monthly amount" value={rec.amount} onChange={(e) => setRec({ ...rec, amount: e.target.value })} required aria-label="Monthly amount" />
            <Input list="budget-cats" placeholder="Category" value={rec.category} onChange={(e) => setRec({ ...rec, category: e.target.value })} aria-label="Category" />
            <Input placeholder="Description (e.g. rent)" value={rec.description} onChange={(e) => setRec({ ...rec, description: e.target.value })} aria-label="Description" />
            <Input type="month" value={rec.start_month} onChange={(e) => setRec({ ...rec, start_month: e.target.value })} required aria-label="Start month" title="Start month" />
            <div className="flex gap-2"><Input type="month" value={rec.end_month} onChange={(e) => setRec({ ...rec, end_month: e.target.value })} aria-label="End month (optional)" title="End month (optional)" />
              <Button type="submit" loading={busy}><Plus size={12} /></Button></div>
          </form>
          {recurring.data?.recurring.map((x) => (
            <div key={x.id} className="flex items-center gap-2 border-t border-line-soft py-1.5 text-[12px]">
              <span className={x.kind === "income" ? "text-pos" : "text-ink"}>{x.description || x.category}</span><span className="text-faint">{x.category} · {x.start_month}–{x.end_month ?? "ongoing"}</span>
              <span className="num ml-auto">{money(x.amount)}/mo</span>{trash(`/personal/recurring/${x.id}`, "recurring item")}</div>
          ))}
        </Card>
      </div>

      <Card title="Savings goals">
        <form className="mb-3 grid gap-2 md:grid-cols-5" onSubmit={(e) => { e.preventDefault(); void run(async () => {
          await api.post("/personal/goals", { ...goal, target_date: goal.target_date || null }); setGoal({ name: "", target_amount: "", current_amount: "0", target_date: "" }); bump(); }); }}>
          <Input placeholder="Goal (e.g. emergency fund)" value={goal.name} onChange={(e) => setGoal({ ...goal, name: e.target.value })} required aria-label="Goal name" />
          <Input inputMode="decimal" placeholder="Target amount" value={goal.target_amount} onChange={(e) => setGoal({ ...goal, target_amount: e.target.value })} required aria-label="Target amount" />
          <Input inputMode="decimal" placeholder="Saved so far" value={goal.current_amount} onChange={(e) => setGoal({ ...goal, current_amount: e.target.value })} required aria-label="Saved so far" />
          <Input type="date" value={goal.target_date} onChange={(e) => setGoal({ ...goal, target_date: e.target.value })} aria-label="Target date (optional)" />
          <Button type="submit" loading={busy}><Plus size={12} /> Add goal</Button>
        </form>
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{goals.data?.goals.map((g) => (
          <div key={g.id} className="rounded-md border border-line-soft p-3 text-[12px]">
            <div className="flex items-center gap-2"><b className="flex-1 text-ink">{g.name}</b>
              <button type="button" className="text-accent hover:underline" onClick={() => { const x = prompt(`Amount saved toward ${g.name}`, String(g.current_amount));
                if (x != null && x !== "") void run(async () => { await api.put(`/personal/goals/${g.id}`, { name: g.name, target_amount: g.target_amount, current_amount: x, target_date: g.target_date }); bump(); }); }}>Update</button>
              {trash(`/personal/goals/${g.id}`, "goal")}</div>
            <div className="num mt-1 text-muted">{money(g.current_amount)} of {money(g.target_amount)} · {frac(g.progress, 0)}</div>
            <div className="mt-1"><Bar value={g.progress} max={1} /></div>
            <div className="mt-1 text-[11px] text-faint">{g.target_date ? `Target ${g.target_date}` : "No target date"}{g.monthly_needed != null ? ` · ${money(g.monthly_needed)}/month needed` : ""}</div>
          </div>
        ))}</div>
        {goals.data?.goals.length === 0 && <Unavailable>No goals yet.</Unavailable>}
      </Card>
      <Note>Personal financial data stays in the local database on this machine and is never sent to AI models or third parties.</Note>
    </div>
  );
}
