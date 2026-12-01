import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { ArrowUpRight, CalendarRange, RefreshCw, ScatterChart as ScatterIcon } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { CompanyRow } from "../lib/types";
import { cn, fmtDate, fmtNumber, fmtScore } from "../lib/format";
import {
  Badge,
  Button,
  EmptyState,
  ErrorState,
  PageHeader,
  SectionHeader,
  Select,
  StatCard,
} from "../components/ui";
import { ChartTooltip } from "../components/charts";

interface EventRow {
  call_id: number;
  transcript_id: number | null;
  period: string;
  earnings_date: string;
  window: number;
  return_pct: number;
  benchmark_return: number | null;
  abnormal_return: number | null;
  base_close: number | null;
  end_close: number | null;
  price_change: number | null;
  volume_change_pct: number | null;
}

interface WindowSummary {
  n: number;
  average_return: number | null;
  average_benchmark: number | null;
  average_abnormal: number | null;
  win_rate: number | null;
}

interface EventStudyResponse {
  ticker: string;
  company_name: string;
  windows: Record<string, WindowSummary>;
  events: EventRow[];
}

interface SentimentResponse {
  ticker: string;
  company_name: string;
  history: { period: string; earnings_date: string; score: number }[];
}

function returnColor(value: number | null | undefined) {
  if (value === null || value === undefined) return "text-muted";
  return value > 0 ? "text-pos" : value < 0 ? "text-neg" : "text-neu";
}

export default function EventStudy() {
  const companies = useApi<{ companies: CompanyRow[] }>("/companies");
  const [ticker, setTicker] = useState("");
  const [window, setWindow] = useState("5");
  const [recomputing, setRecomputing] = useState(false);

  useEffect(() => {
    if (!ticker && companies.data?.companies.length) setTicker(companies.data.companies[0].ticker);
  }, [companies.data, ticker]);

  const study = useApi<EventStudyResponse>(ticker ? `/event-study/${ticker}?window=${window}` : null);
  const sentiment = useApi<SentimentResponse>(ticker ? `/companies/${ticker}/sentiment` : null);

  const windows = useMemo(() => {
    const entries = Object.entries(study.data?.windows ?? {}).map(([size, summary]) => ({
      size: Number(size),
      label: `${size}d`,
      ...summary,
    }));
    return entries.sort((a, b) => a.size - b.size);
  }, [study.data]);

  const selectedSummary = study.data?.windows[window];
  const selectedEvents = study.data?.events ?? [];

  const scatter = useMemo(() => {
    const scores = new Map((sentiment.data?.history ?? []).map((row) => [row.earnings_date, row.score]));
    return selectedEvents
      .filter((row) => row.abnormal_return !== null && scores.has(row.earnings_date))
      .map((row) => ({
        score: scores.get(row.earnings_date) as number,
        abnormal: row.abnormal_return as number,
        period: row.period,
        date: row.earnings_date,
        ticker,
      }));
  }, [selectedEvents, sentiment.data, ticker]);

  const correlation = useMemo(() => {
    if (scatter.length < 3) return null;
    const xs = scatter.map((point) => point.score);
    const ys = scatter.map((point) => point.abnormal);
    const mx = xs.reduce((a, b) => a + b, 0) / xs.length;
    const my = ys.reduce((a, b) => a + b, 0) / ys.length;
    const num = xs.reduce((sum, x, index) => sum + (x - mx) * (ys[index] - my), 0);
    const den = Math.sqrt(
      xs.reduce((sum, x) => sum + (x - mx) ** 2, 0) * ys.reduce((sum, y) => sum + (y - my) ** 2, 0),
    );
    return den === 0 ? null : num / den;
  }, [scatter]);

  async function recompute() {
    setRecomputing(true);
    try {
      await api.post("/event-study/recompute");
      study.refetch();
    } finally {
      setRecomputing(false);
    }
  }

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Market research"
        title="Event study"
        description="Measure price behavior after each earnings call using actual trading sessions, benchmark-adjusted abnormal returns, and trading-volume context. Historical association only."
        actions={
          <>
            <Select value={ticker} onChange={(event) => setTicker(event.target.value)} className="h-9 w-[150px]">
              {(companies.data?.companies ?? []).map((row) => (
                <option key={row.ticker} value={row.ticker}>
                  {row.ticker} · {row.company}
                </option>
              ))}
            </Select>
            <Button variant="secondary" onClick={recompute} loading={recomputing}>
              <RefreshCw size={13} /> Recompute
            </Button>
          </>
        }
      />

      {!ticker ? (
        <div className="panel">
          <EmptyState title="No tracked company" message="Add a company by analyzing an earnings transcript first." />
        </div>
      ) : study.loading ? (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {Array.from({ length: 4 }).map((_, index) => (
              <div key={index} className="skeleton h-24 rounded-xl" />
            ))}
          </div>
          <div className="skeleton h-80 rounded-xl" />
        </div>
      ) : study.error ? (
        <div className="panel">
          <ErrorState message={study.error} onRetry={study.refetch} />
        </div>
      ) : !study.data ? null : selectedEvents.length === 0 ? (
        <div className="panel">
          <EmptyState
            title="No event-study rows"
            message="Price history or earnings-date alignment is missing for this company. Refresh market data in Settings, then recompute."
            action={
              <Link to="/settings" className="text-[12px] font-medium text-accent hover:underline">
                Open market data settings
              </Link>
            }
          />
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] uppercase tracking-[0.12em] text-faint">Event window</span>
            {[1, 3, 5, 10, 20].map((size) => (
              <button
                key={size}
                onClick={() => setWindow(String(size))}
                className={cn(
                  "num rounded-md border px-2.5 py-1 text-[11.5px] transition-colors",
                  window === String(size)
                    ? "border-accent/40 bg-accent/10 text-ink"
                    : "border-line bg-white/[0.02] text-muted hover:text-ink",
                )}
              >
                {size}d
              </button>
            ))}
            <span className="ml-auto text-[10.5px] text-faint">
              Base = first close on/after earnings date · benchmark {String(study.data.ticker === "SPY" ? "—" : "SPY")}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard
              label={`${window}-day average return`}
              value={selectedSummary?.average_return === null || selectedSummary?.average_return === undefined ? "—" : `${selectedSummary.average_return > 0 ? "+" : ""}${selectedSummary.average_return.toFixed(2)}%`}
              tone={(selectedSummary?.average_return ?? 0) > 0 ? "positive" : (selectedSummary?.average_return ?? 0) < 0 ? "negative" : "default"}
              sub={`${selectedSummary?.n ?? 0} earnings events`}
            />
            <StatCard
              label="Benchmark average"
              value={selectedSummary?.average_benchmark === null || selectedSummary?.average_benchmark === undefined ? "—" : `${selectedSummary.average_benchmark > 0 ? "+" : ""}${selectedSummary.average_benchmark.toFixed(2)}%`}
              sub="Same-window SPY return"
            />
            <StatCard
              label="Average abnormal return"
              value={selectedSummary?.average_abnormal === null || selectedSummary?.average_abnormal === undefined ? "—" : `${selectedSummary.average_abnormal > 0 ? "+" : ""}${selectedSummary.average_abnormal.toFixed(2)}%`}
              tone={(selectedSummary?.average_abnormal ?? 0) > 0 ? "positive" : (selectedSummary?.average_abnormal ?? 0) < 0 ? "negative" : "default"}
              sub="Stock minus benchmark"
            />
            <StatCard
              label="Positive-return rate"
              value={selectedSummary?.win_rate === null || selectedSummary?.win_rate === undefined ? "—" : `${(selectedSummary.win_rate * 100).toFixed(0)}%`}
              sub="Share of events with return > 0"
            />
          </div>

          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
            <div className="panel overflow-hidden">
              <SectionHeader title="Average return by event window" subtitle="Absolute, benchmark, and abnormal returns" />
              <div className="px-3 pb-2 pt-4" style={{ height: 300 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={windows} margin={{ top: 8, right: 12, left: -14, bottom: 0 }}>
                    <CartesianGrid stroke="#1c262a" strokeDasharray="3 4" vertical={false} />
                    <XAxis dataKey="label" tick={{ fill: "#91A0A5", fontSize: 11 }} axisLine={false} tickLine={false} />
                    <YAxis tick={{ fill: "#91A0A5", fontSize: 11 }} axisLine={false} tickLine={false} width={52} tickFormatter={(value) => `${Number(value).toFixed(1)}%`} />
                    <Tooltip content={<ChartTooltip formatter={(value: number) => `${Number(value).toFixed(2)}%`} />} cursor={{ fill: "rgba(255,255,255,0.03)" }} />
                    <ReferenceLine y={0} stroke="#3a4a50" strokeDasharray="2 3" />
                    <Bar dataKey="average_return" name="Stock" fill="#42DCA0" fillOpacity={0.85} radius={[3, 3, 0, 0]} maxBarSize={20} />
                    <Bar dataKey="average_benchmark" name="Benchmark" fill="#5AA9FF" fillOpacity={0.7} radius={[3, 3, 0, 0]} maxBarSize={20} />
                    <Bar dataKey="average_abnormal" name="Abnormal" radius={[3, 3, 0, 0]} maxBarSize={20}>
                      {windows.map((entry) => (
                        <Cell key={entry.size} fill={(entry.average_abnormal ?? 0) >= 0 ? "#39D98A" : "#FF5C67"} fillOpacity={0.9} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div className="flex items-center gap-4 border-t border-line-soft px-4 py-2 text-[10.5px] text-muted">
                <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm bg-accent" /> Stock</span>
                <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm bg-[#5AA9FF]" /> Benchmark</span>
                <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm bg-pos" /> Abnormal</span>
              </div>
            </div>

            <div className="panel overflow-hidden">
              <SectionHeader
                title="Sentiment vs abnormal return"
                subtitle={`Each dot is an earnings event · ${window}-day window`}
                icon={<ScatterIcon size={14} />}
                action={correlation === null ? <Badge tone="muted">n &lt; 3</Badge> : <Badge tone={Math.abs(correlation) > 0.3 ? "accent" : "muted"}>r = {correlation.toFixed(2)}</Badge>}
              />
              {scatter.length === 0 ? (
                <EmptyState title="Not enough paired observations" message="Requires both sentiment history and aligned price returns." />
              ) : (
                <div className="px-3 pb-2 pt-4" style={{ height: 264 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <ScatterChart margin={{ top: 8, right: 14, left: -16, bottom: 0 }}>
                      <CartesianGrid stroke="#1c262a" strokeDasharray="3 4" />
                      <XAxis
                        type="number"
                        dataKey="score"
                        domain={[-1, 1]}
                        tick={{ fill: "#91A0A5", fontSize: 11 }}
                        axisLine={false}
                        tickLine={false}
                        tickFormatter={(value) => Number(value).toFixed(1)}
                        name="Sentiment"
                      />
                      <YAxis
                        type="number"
                        dataKey="abnormal"
                        tick={{ fill: "#91A0A5", fontSize: 11 }}
                        axisLine={false}
                        tickLine={false}
                        width={52}
                        tickFormatter={(value) => `${Number(value).toFixed(0)}%`}
                        name="Abnormal"
                      />
                      <ZAxis range={[64, 64]} />
                      <ReferenceLine x={0} stroke="#3a4a50" strokeDasharray="2 3" />
                      <ReferenceLine y={0} stroke="#3a4a50" strokeDasharray="2 3" />
                      <Tooltip
                        cursor={{ strokeDasharray: "3 3", stroke: "#2c3b41" }}
                        content={({ active, payload }: any) => {
                          if (!active || !payload?.length) return null;
                          const point = payload[0].payload;
                          return (
                            <div className="rounded-lg border border-line bg-[#0d1416]/95 px-3 py-2 text-[11px] shadow-xl">
                              <div className="font-medium text-ink">{point.period}</div>
                              <div className="mt-1 text-muted">Sentiment {fmtScore(point.score)}</div>
                              <div className="text-muted">Abnormal {point.abnormal.toFixed(2)}%</div>
                            </div>
                          );
                        }}
                      />
                      <Scatter data={scatter} fill="#42DCA0" fillOpacity={0.85} />
                    </ScatterChart>
                  </ResponsiveContainer>
                </div>
              )}
              <div className="border-t border-line-soft px-4 py-2 text-[10.5px] leading-relaxed text-faint">
                Correlation is descriptive. A small sample can produce a large coefficient by chance; this is not a
                predictive claim.
              </div>
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader
              title="Event detail"
              subtitle="Close-to-close returns, benchmark adjustment, price change and volume context"
              icon={<CalendarRange size={14} />}
              action={<Badge tone="muted">{selectedEvents.length} events</Badge>}
            />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[900px] text-left">
                <thead className="border-b border-line bg-base/30">
                  <tr className="text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2.5 font-medium">Period</th>
                    <th className="px-3 py-2.5 font-medium">Date</th>
                    <th className="px-3 py-2.5 text-right font-medium">Base</th>
                    <th className="px-3 py-2.5 text-right font-medium">End</th>
                    <th className="px-3 py-2.5 text-right font-medium">Return</th>
                    <th className="px-3 py-2.5 text-right font-medium">Benchmark</th>
                    <th className="px-3 py-2.5 text-right font-medium">Abnormal</th>
                    <th className="px-3 py-2.5 text-right font-medium">Volume Δ</th>
                    <th className="px-4 py-2.5 text-right font-medium">Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {selectedEvents.map((row) => (
                    <tr key={row.call_id} className="border-b border-line-soft last:border-0 hover:bg-white/[0.025]">
                      <td className="px-4 py-2.5 text-[12px] text-ink">{row.period}</td>
                      <td className="num px-3 py-2.5 text-[11.5px] text-muted">{fmtDate(row.earnings_date)}</td>
                      <td className="num px-3 py-2.5 text-right text-[11.5px] text-muted">{row.base_close === null ? "—" : `$${fmtNumber(row.base_close, 2)}`}</td>
                      <td className="num px-3 py-2.5 text-right text-[11.5px] text-muted">{row.end_close === null ? "—" : `$${fmtNumber(row.end_close, 2)}`}</td>
                      <td className={cn("num px-3 py-2.5 text-right text-[12px] font-semibold", returnColor(row.return_pct))}>
                        {row.return_pct > 0 ? "+" : ""}
                        {row.return_pct.toFixed(2)}%
                      </td>
                      <td className={cn("num px-3 py-2.5 text-right text-[11.5px]", returnColor(row.benchmark_return))}>
                        {row.benchmark_return === null ? "—" : `${row.benchmark_return > 0 ? "+" : ""}${row.benchmark_return.toFixed(2)}%`}
                      </td>
                      <td className={cn("num px-3 py-2.5 text-right text-[11.5px] font-medium", returnColor(row.abnormal_return))}>
                        {row.abnormal_return === null ? "—" : `${row.abnormal_return > 0 ? "+" : ""}${row.abnormal_return.toFixed(2)}%`}
                      </td>
                      <td className={cn("num px-3 py-2.5 text-right text-[11.5px]", returnColor(row.volume_change_pct))}>
                        {row.volume_change_pct === null ? "—" : `${row.volume_change_pct > 0 ? "+" : ""}${row.volume_change_pct.toFixed(0)}%`}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        {row.transcript_id ? (
                          <Link to={`/results/${row.transcript_id}`} className="inline-flex items-center gap-1 text-[11.5px] text-accent hover:underline">
                            Analysis <ArrowUpRight size={11} />
                          </Link>
                        ) : (
                          <span className="text-[11px] text-faint">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="border-t border-line-soft px-4 py-2.5 text-[10.5px] leading-relaxed text-faint">
              Window definition: base is the first trading close on or after the earnings date; the end is the close N
              trading sessions later. Returns are simple close-to-close changes. Abnormal return subtracts the
              same-window benchmark return. Volume Δ compares the base session's volume with the prior 20-session
              average.
            </div>
          </div>
        </>
      )}
    </div>
  );
}
