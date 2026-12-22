import { useState } from "react";
import { Send } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Button, PageHeader, Textarea } from "../components/ui";
import { Card, ErrorBox, LineChartSimple, Note, ResearchAnswerView, Unavailable, num, useAction, type ResearchAnswer } from "../components/fi";

interface Indicator { series_id: string; label: string; unit: string; frequency: string; date: string; value: number; previous_date: string | null; previous_value: number | null;
  year_ago_value: number | null; five_years_ago_value: number | null; history: { date: string; value: number }[]; source_url: string }
interface Curve { points: { tenor: string; current: number; month_ago: number | null; year_ago: number | null; date: string }[]; spread_10y_2y: number | null;
  spread_10y_3m: number | null; inverted_10y_3m: boolean | null }
interface Snapshot { indicators: Indicator[]; yield_curve: Curve; errors: string[]; source: string }

const unit = (i: Indicator, v: number | null) => (v == null ? "—" : `${num(v, 2)}${i.unit.startsWith("%") || i.unit === "%" ? "%" : i.unit === "pp" ? " pp" : ""}`);
const EXAMPLES = ["What is happening with inflation?", "How has the yield curve changed over the past year?", "What are the implications of the current rate level for technology valuations?",
  "Which sectors have historically been sensitive to interest rates?"];

export default function Macro() {
  const snap = useApi<Snapshot>("/macro/snapshot");
  const cal = useApi<{ available: boolean; reason?: string; releases: { date: string; release: string; key: boolean }[] }>("/macro/calendar?days=30");
  const [selected, setSelected] = useState("CPIAUCSL");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<ResearchAnswer | null>(null);
  const ask = useAction();
  const sel = snap.data?.indicators.find((i) => i.series_id === selected);
  const submit = (q: string) => void ask.run(async () => { setQuestion(q); setAnswer(await api.post<ResearchAnswer>("/macro/ask", { question: q })); });

  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Markets" title="Macroeconomic Intelligence" description="Inflation, rates, growth, jobs, sentiment and production from FRED, with the Treasury yield curve and an AI macro analyst." />
      <ErrorBox message={snap.error} />
      {snap.data && snap.data.errors.length > 0 && <Note>Some series could not be loaded: {snap.data.errors.join("; ")}</Note>}
      <Card title="Indicators" subtitle="Click a row to chart its history. Dates are the observation period; FRED publishes them later." bodyClass="p-0">
        {!snap.data ? <div className="skeleton m-4 h-64 rounded" /> : (
          <div className="overflow-x-auto"><table className="w-full text-[12px]">
            <thead className="text-[12px] text-muted"><tr>{["Indicator", "Latest", "Period", "Previous", "1 year ago", "5 years ago", "Source"].map((h) => <th key={h} className="px-3 py-2 text-right first:text-left">{h}</th>)}</tr></thead>
            <tbody>{snap.data.indicators.map((i) => (
              <tr key={i.series_id} onClick={() => setSelected(i.series_id)} tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelected(i.series_id); } }} className={cn("cursor-pointer border-t border-line-soft row-hover", i.series_id === selected && "bg-accent/[0.06]")}>
                <td className="px-3 py-1.5 text-ink">{i.label} <span className="text-[12px] text-faint">{i.unit}</span></td>
                <td className="num px-3 py-1.5 text-right font-semibold text-ink">{unit(i, i.value)}</td>
                <td className="num px-3 py-1.5 text-right text-muted">{i.date}</td>
                <td className="num px-3 py-1.5 text-right text-muted">{unit(i, i.previous_value)}</td>
                <td className="num px-3 py-1.5 text-right text-muted">{unit(i, i.year_ago_value)}</td>
                <td className="num px-3 py-1.5 text-right text-muted">{unit(i, i.five_years_ago_value)}</td>
                <td className="px-3 py-1.5 text-right"><a href={i.source_url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()} className="text-accent hover:underline">{i.series_id}</a></td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title={sel ? `${sel.label} (${sel.unit})` : "History"} subtitle="Last 10 years">
          {sel ? <LineChartSimple data={sel.history} series={[{ key: "value", name: sel.label }]} height={240} yFormat={(v) => num(v, 2)} zero /> : <Unavailable>Select an indicator.</Unavailable>}
        </Card>
        <Card title="Treasury yield curve" subtitle={snap.data ? `10y–2y ${num(snap.data.yield_curve.spread_10y_2y, 2)} pp · 10y–3m ${num(snap.data.yield_curve.spread_10y_3m, 2)} pp${snap.data.yield_curve.inverted_10y_3m ? " · inverted (10y below 3m)" : ""}` : undefined}>
          {snap.data ? <LineChartSimple data={snap.data.yield_curve.points} xKey="tenor" height={240} yFormat={(v) => `${num(v, 2)}%`}
            series={[{ key: "current", name: "Latest" }, { key: "month_ago", name: "1 month ago", dashed: true }, { key: "year_ago", name: "1 year ago", dashed: true }]} /> : <div className="skeleton h-60 rounded" />}
        </Card>
      </div>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <Card title="AI macro analyst" subtitle="Answers use the indicator data above plus recent headlines, and separate historical relationships from causal claims and forecasts.">
          <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (question.trim()) submit(question); }}>
            <Textarea rows={2} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask about inflation, rates, the yield curve…" aria-label="Macro question" />
            <div className="flex flex-wrap items-center gap-1.5">
              {EXAMPLES.map((x) => <button key={x} type="button" onClick={() => submit(x)} className="rounded-full border border-line px-2 py-0.5 text-[12px] text-muted hover:text-ink">{x}</button>)}
              <Button variant="primary" size="sm" type="submit" className="ml-auto" loading={ask.busy}><Send size={12} /> Ask</Button>
            </div>
          </form>
          <div className="mt-3"><ErrorBox message={ask.error} />{answer && <ResearchAnswerView answer={answer} onFollowUp={submit} />}</div>
        </Card>
        <Card title="Economic calendar" subtitle="Upcoming FRED release dates (next 30 days)">
          {!cal.data ? <div className="skeleton h-40 rounded" /> : !cal.data.available ? <Unavailable>{cal.data.reason}</Unavailable> : (
            <div className="max-h-[360px] space-y-0.5 overflow-y-auto text-[12px]">{cal.data.releases.slice(0, 80).map((r) => (
              <div key={r.date + r.release} className="flex justify-between gap-2"><span className={r.key ? "text-ink" : "text-muted"}>{r.release}</span><span className="num shrink-0 text-faint">{r.date}</span></div>
            ))}</div>
          )}
        </Card>
      </div>
      <Note>{snap.data?.source} Year-over-year inflation is computed from index levels (12 monthly observations back).</Note>
    </div>
  );
}
