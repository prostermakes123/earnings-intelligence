import { useState } from "react";
import { api } from "../lib/api";
import { Button, Input, PageHeader } from "../components/ui";
import { Card, ErrorBox, Note, Unavailable, frac, num, pts, tone, useAction } from "../components/fi";
import { EarningsTabs } from "../components/EarningsExtras";
import { cn } from "../lib/format";

interface Window { days: number; status: string; return?: number; excess_return?: number }
interface Quarter {
  period: string; fiscal_year: number; fiscal_quarter: number; eps_actual: number | null; eps_estimate: number | null; eps_surprise_pct: number | null;
  eps_qoq_change_pct: number | null; eps_yoy_change_pct: number | null; report_date: string | null; revenue_actual: number | null;
  revenue_estimate: number | null; revenue_surprise_pct: number | null; price_reaction: { windows: Window[] } | null;
}
interface Company { ticker: string; quarters: Quarter[]; error?: string; note?: string; sources?: string }

function reaction(q: Quarter, days: number) {
  const w = q.price_reaction?.windows.find((x) => x.days === days);
  return w && w.status !== "pending" ? w : null;
}

export default function EarningsCompare() {
  const [tickers, setTickers] = useState("MSFT,GOOGL");
  const [data, setData] = useState<Company[] | null>(null);
  const { busy, error, run } = useAction();
  async function load() {
    const r = await run(() => api.get<{ companies: Company[] }>(`/earnings/compare?tickers=${encodeURIComponent(tickers)}`));
    if (r) setData(r.companies);
  }
  return (
    <div className="space-y-5 animate-fade-up">
      <EarningsTabs />
      <PageHeader eyebrow="Earnings intelligence" title="Earnings history & comparison"
        description="Quarter-by-quarter EPS against consensus, quarter-over-quarter and year-over-year change, revenue surprises, and the stock's move after each report." />
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); void load(); }}>
        <label className="block"><span className="label mb-1 block">Tickers (up to 5, comma-separated)</span>
          <Input value={tickers} onChange={(e) => setTickers(e.target.value.toUpperCase())} className="w-72" /></label>
        <Button variant="primary" type="submit" loading={busy}>Compare</Button>
      </form>
      <ErrorBox message={error} />
      {!data ? <Unavailable>Enter tickers and press Compare.</Unavailable> : (
        <div className="space-y-4">
          {data.map((c) => (
            <Card key={c.ticker} title={c.ticker} subtitle={c.sources} footer={c.note} bodyClass="p-0">
              {c.error ? <div className="p-4"><ErrorBox message={c.error} /></div> : c.quarters.length === 0 ? <div className="p-4"><Unavailable>No earnings history returned.</Unavailable></div> : (
                <div className="overflow-x-auto">
                  <table className="w-full text-[12px]">
                    <thead className="bg-surface text-[10px] uppercase tracking-wider text-muted">
                      <tr>{["Quarter", "Reported", "EPS", "Est.", "Surprise", "EPS q/q", "EPS y/y", "Revenue", "Rev. est.", "Rev. surprise", "1-day move", "vs SPY", "5-day move"].map((h) => <th key={h} className="px-3 py-2 text-right first:text-left">{h}</th>)}</tr>
                    </thead>
                    <tbody>
                      {c.quarters.map((q) => {
                        const one = reaction(q, 1), five = reaction(q, 5);
                        return (
                          <tr key={q.period} className="border-t border-line-soft">
                            <td className="px-3 py-1.5 text-left text-ink">FY{q.fiscal_year} Q{q.fiscal_quarter}<span className="ml-1 text-faint">({q.period})</span></td>
                            <td className="num px-3 py-1.5 text-right text-muted">{q.report_date ?? "—"}</td>
                            <td className="num px-3 py-1.5 text-right">{num(q.eps_actual)}</td>
                            <td className="num px-3 py-1.5 text-right text-muted">{num(q.eps_estimate)}</td>
                            <td className={cn("num px-3 py-1.5 text-right", tone(q.eps_surprise_pct))}>{pts(q.eps_surprise_pct, 1, true)}</td>
                            <td className={cn("num px-3 py-1.5 text-right", tone(q.eps_qoq_change_pct))}>{pts(q.eps_qoq_change_pct, 1, true)}</td>
                            <td className={cn("num px-3 py-1.5 text-right", tone(q.eps_yoy_change_pct))}>{pts(q.eps_yoy_change_pct, 1, true)}</td>
                            <td className="num px-3 py-1.5 text-right">{q.revenue_actual ? `${(q.revenue_actual / 1e9).toFixed(2)}B` : "—"}</td>
                            <td className="num px-3 py-1.5 text-right text-muted">{q.revenue_estimate ? `${(q.revenue_estimate / 1e9).toFixed(2)}B` : "—"}</td>
                            <td className={cn("num px-3 py-1.5 text-right", tone(q.revenue_surprise_pct))}>{pts(q.revenue_surprise_pct, 1, true)}</td>
                            <td className={cn("num px-3 py-1.5 text-right", tone(one?.return))}>{frac(one?.return, 2, true)}</td>
                            <td className={cn("num px-3 py-1.5 text-right", tone(one?.excess_return))}>{frac(one?.excess_return, 2, true)}</td>
                            <td className={cn("num px-3 py-1.5 text-right", tone(five?.return))}>{frac(five?.return, 2, true)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          ))}
          <Note>Revenue and report dates come from Finnhub's earnings calendar; when the calendar has no row for a quarter they show as "—". Price moves use the last close before the report as the base.</Note>
        </div>
      )}
    </div>
  );
}
