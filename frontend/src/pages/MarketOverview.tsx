import { useState } from "react";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { PageHeader } from "../components/ui";
import { Card, Change, ErrorBox, LineChartSimple, Note, num } from "../components/fi";

interface Quote { symbol: string; label: string; price: number | null; change: number | null; change_pct: number | null; day_high: number | null; day_low: number | null;
  fifty_two_week_high: number | null; fifty_two_week_low: number | null; as_of: string | null; error?: string }
interface Overview { indices: Quote[]; yields: Quote[]; sectors: Quote[]; notes: Record<string, string> }
const RANGES = ["1mo", "3mo", "6mo", "1y", "5y"];

function QuoteTable({ rows, yields, onPick, selected }: { rows: Quote[]; yields?: boolean; onPick?: (s: string) => void; selected?: string }) {
  return (
    <table className="w-full text-[12px]">
      <thead className="text-[12px] text-muted">
        <tr><th className="px-3 py-1.5 text-left">Name</th><th className="px-3 py-1.5 text-right">Last</th><th className="px-3 py-1.5 text-right">Change</th>
          <th className="hidden px-3 py-1.5 text-right md:table-cell">Day range</th><th className="hidden px-3 py-1.5 text-right lg:table-cell">52-week range</th></tr>
      </thead>
      <tbody>
        {rows.map((q) => (
          <tr key={q.symbol} onClick={onPick ? () => onPick(q.symbol) : undefined} tabIndex={onPick ? 0 : undefined}
            onKeyDown={onPick ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(q.symbol); } } : undefined}
            className={cn("border-t border-line-soft row-hover", onPick && "cursor-pointer", selected === q.symbol && "bg-accent/[0.06]")}>
            <td className="px-3 py-1.5"><span className="text-ink">{q.label}</span> <span className="num text-[12px] text-faint">{q.symbol}</span></td>
            {q.error || q.price == null ? <td colSpan={4} className="px-3 py-1.5 text-right text-faint">Unavailable</td> : <>
              <td className="num px-3 py-1.5 text-right text-ink">{num(q.price, 2)}{yields ? "%" : ""}</td>
              <td className="px-3 py-1.5 text-right">{yields ? <span className="num text-neu">{q.change == null ? "—" : `${q.change >= 0 ? "+" : ""}${(q.change * 100).toFixed(0)} bp`}</span> : <Change value={q.change_pct} />}</td>
              <td className="num hidden px-3 py-1.5 text-right text-muted md:table-cell">{num(q.day_low, 2)} – {num(q.day_high, 2)}</td>
              <td className="num hidden px-3 py-1.5 text-right text-muted lg:table-cell">{num(q.fifty_two_week_low, 2)} – {num(q.fifty_two_week_high, 2)}</td>
            </>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function MarketOverview() {
  const o = useApi<Overview>("/markets/overview");
  const [symbol, setSymbol] = useState("^GSPC");
  const [range, setRange] = useState("1y");
  const chart = useApi<{ prices: { date: string; close: number }[] }>(`/markets/chart/${encodeURIComponent(symbol)}?range=${range}`);
  const label = [...(o.data?.indices ?? []), ...(o.data?.sectors ?? []), ...(o.data?.yields ?? [])].find((q) => q.symbol === symbol)?.label ?? symbol;
  const sectors = [...(o.data?.sectors ?? [])].sort((a, b) => (b.change_pct ?? -9) - (a.change_pct ?? -9));
  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Markets" title="Market Overview" description="US indices, volatility, Treasury yields and sector performance. Click a row to chart it." />
      <ErrorBox message={o.error} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
        <Card title="Indices" bodyClass="p-0">{o.data ? <QuoteTable rows={o.data.indices} onPick={setSymbol} selected={symbol} /> : <div className="skeleton m-4 h-40 rounded" />}</Card>
        <Card title={`${label} chart`} subtitle="Daily closes" action={<div className="flex gap-1">{RANGES.map((r) => (
          <button key={r} type="button" onClick={() => setRange(r)} className={cn("rounded border px-1.5 py-0.5 text-[12px]", r === range ? "border-accent text-ink" : "border-line text-muted")}>{r}</button>
        ))}</div>}>
          {chart.error ? <ErrorBox message={chart.error} /> : <LineChartSimple data={chart.data?.prices ?? []} series={[{ key: "close", name: label }]} height={230} yFormat={(v) => num(v, 2)} />}
        </Card>
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Treasury yields" subtitle={o.data?.notes.yields} bodyClass="p-0">{o.data ? <QuoteTable rows={o.data.yields} yields onPick={setSymbol} selected={symbol} /> : <div className="skeleton m-4 h-32 rounded" />}</Card>
        <Card title="Sector performance (SPDR sector ETFs)" subtitle="Today, best to worst" bodyClass="p-0">{o.data ? <QuoteTable rows={sectors} onPick={setSymbol} selected={symbol} /> : <div className="skeleton m-4 h-40 rounded" />}</Card>
      </div>
      <Note>{o.data?.notes.delay} For the full yield curve and economic data, see Macroeconomic Intelligence.</Note>
    </div>
  );
}
