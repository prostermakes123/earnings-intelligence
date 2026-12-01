import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, FlaskConical, History, Play, TrendingUp } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { BacktestGroup, BacktestResult } from "../lib/types";
import { cn, fmtDateTime, fmtScore, SERIES_COLORS } from "../lib/format";
import {
  Badge,
  Button,
  EmptyState,
  ErrorState,
  Field,
  Input,
  PageHeader,
  SectionHeader,
  Select,
  StatCard,
} from "../components/ui";
import { TrendChart } from "../components/charts";

interface RunSummary {
  id: number;
  created_at: string | null;
  params: Record<string, unknown>;
}

interface StoredRun {
  id: number;
  created_at: string | null;
  params: Record<string, unknown>;
  results: Omit<BacktestResult, "params">;
}

interface ResultsResponse {
  latest: StoredRun | null;
  history: RunSummary[];
}

function pct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}%`;
}

function tone(value: number | null | undefined): string {
  if (value === null || value === undefined) return "text-muted";
  return value > 0 ? "text-pos" : value < 0 ? "text-neg" : "text-neu";
}

export default function Backtesting() {
  const results = useApi<ResultsResponse>("/backtest/results");
  const [active, setActive] = useState<(BacktestResult & { id?: number; created_at?: string | null }) | null>(null);
  const [window, setWindow] = useState("5");
  const [minSamples, setMinSamples] = useState("5");
  const [cost, setCost] = useState("5");
  const [running, setRunning] = useState(false);
  const [loadingRun, setLoadingRun] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const autoRan = useRef(false);

  useEffect(() => {
    if (results.data?.latest && !active) {
      const { results: body, ...meta } = results.data.latest;
      setActive({ ...body, ...meta });
    }
  }, [results.data, active]);

  async function run() {
    setRunning(true);
    setError(null);
    try {
      const payload = await api.post<BacktestResult & { id: number; created_at: string }>("/backtest/run", {
        window: Number(window),
        min_samples: Number(minSamples),
        cost_bps: Number(cost),
      });
      setActive(payload);
      results.refetch();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backtest failed.");
    } finally {
      setRunning(false);
    }
  }

  useEffect(() => {
    if (autoRan.current) return;
    if (!results.loading && results.data && !results.data.latest) {
      autoRan.current = true;
      void run();
    }
  }, [results.loading, results.data]);

  async function loadRun(id: number) {
    setLoadingRun(true);
    try {
      const payload = await api.get<{ id: number; created_at: string | null; params: Record<string, unknown>; results: Omit<BacktestResult, "params"> }>(
        `/backtest/${id}`,
      );
      setActive({ id: payload.id, created_at: payload.created_at, params: payload.params, ...payload.results });
    } finally {
      setLoadingRun(false);
    }
  }

  const groups = useMemo(() => {
    if (!active) return [] as { key: string; group: BacktestGroup }[];
    return Object.entries(active.groups).map(([key, group]) => ({ key, group }));
  }, [active]);

  const equityRows = useMemo(() => {
    if (!active) return [];
    const max = Math.max(0, ...groups.map(({ group }) => group.equity_curve?.length ?? 0));
    const rows: Record<string, any>[] = [];
    for (let index = 0; index < max; index += 1) {
      const row: Record<string, any> = { label: String(index + 1) };
      groups.forEach(({ key, group }) => {
        row[key] = group.equity_curve?.[index] ?? null;
      });
      rows.push(row);
    }
    return rows;
  }, [active, groups]);

  const equitySeries = groups
    .filter(({ group }) => (group.equity_curve?.length ?? 0) > 1)
    .map(({ key, group }, index) => ({
      key,
      name: group.label.replace(/\s*\(.*\)/, ""),
      color: SERIES_COLORS[index % SERIES_COLORS.length],
    }));

  const headline = groups.find(({ key }) => key === "positive")?.group;

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Historical research"
        title="Backtesting"
        description="Test whether earnings-call sentiment has historically been associated with subsequent returns. Results are descriptive statistics, not a trading strategy or recommendation."
        actions={<Badge tone="neutral">research only</Badge>}
      />

      <div className="panel overflow-hidden">
        <SectionHeader title="Run configuration" subtitle="Every run is stored with its parameters for audit" icon={<FlaskConical size={14} />} />
        <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Holding window" hint="Trading sessions after the base close">
            <Select value={window} onChange={(event) => setWindow(event.target.value)}>
              {[1, 3, 5, 10, 20].map((value) => (
                <option key={value} value={value}>
                  {value} trading days
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Minimum samples" hint="Groups below this are marked exploratory">
            <Input type="number" min={2} max={100} value={minSamples} onChange={(event) => setMinSamples(event.target.value)} />
          </Field>
          <Field label="Round-trip cost" hint="Basis points deducted from each event">
            <Input type="number" min={0} max={200} step={0.5} value={cost} onChange={(event) => setCost(event.target.value)} />
          </Field>
          <div className="flex items-end">
            <Button variant="primary" className="w-full" onClick={run} loading={running}>
              <Play size={13} /> Run backtest
            </Button>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
          <span>No look-ahead: only sentiment stored for each historical call is used.</span>
          <span>·</span>
          <span>Benchmark-adjusted with the configured index.</span>
          <span>·</span>
          <span>Costs applied per event.</span>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-neg/25 bg-neg/[0.06] px-3 py-2 text-[12px] text-neg">
          <AlertTriangle size={13} /> {error}
        </div>
      )}

      {results.loading || running ? (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {Array.from({ length: 4 }).map((_, index) => (
              <div key={index} className="skeleton h-24 rounded-xl" />
            ))}
          </div>
          <div className="skeleton h-72 rounded-xl" />
        </div>
      ) : results.error ? (
        <div className="panel">
          <ErrorState message={results.error} onRetry={results.refetch} />
        </div>
      ) : !active ? (
        <div className="panel">
          <EmptyState
            title="No backtest results yet"
            message="Run a backtest to measure historical sentiment/return associations across analyzed calls."
            action={<Button onClick={run} loading={running}><Play size={13} /> Run first backtest</Button>}
          />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard
              label="Events evaluated"
              value={active.sample_size}
              sub={`${Object.keys(active.groups).length} sentiment buckets`}
              icon={<TrendingUp size={14} />}
            />
            <StatCard
              label="Sentiment / return correlation"
              value={active.correlation === null ? "—" : active.correlation.toFixed(2)}
              tone={active.correlation === null ? "default" : Math.abs(active.correlation) > 0.3 ? "accent" : "default"}
              sub="Pearson r across events"
            />
            <StatCard
              label="Positive bucket mean"
              value={pct(headline?.mean_return)}
              tone={(headline?.mean_return ?? 0) > 0 ? "positive" : "negative"}
              sub={`${headline?.n ?? 0} events · net of costs`}
            />
            <StatCard
              label="Window / cost"
              value={`${String(active.params.window_trading_days)}d`}
              sub={`${String(active.params.transaction_cost_bps)} bps · min n ${String(active.params.min_samples)}`}
            />
          </div>

          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
            <div className="panel overflow-hidden">
              <SectionHeader title="Cumulative equity by sentiment bucket" subtitle="Equal-weight sequential events, net of round-trip costs" />
              {equitySeries.length === 0 ? (
                <EmptyState title="No equity curves" message="Buckets need at least two events to plot a curve." />
              ) : (
                <div className="px-3 pb-2 pt-4">
                  <TrendChart
                    data={equityRows}
                    series={equitySeries}
                    height={286}
                    yDomain={["auto", "auto"]}
                    showZero={false}
                    formatter={(value: number) => `${Number(value).toFixed(3)}×`}
                  />
                </div>
              )}
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
                {equitySeries.map((series) => (
                  <span key={series.key} className="flex items-center gap-1.5">
                    <span className="h-1.5 w-1.5 rounded-full" style={{ background: series.color }} />
                    {series.name}
                  </span>
                ))}
              </div>
            </div>

            <div className="panel overflow-hidden">
              <SectionHeader title="Run history" subtitle="Stored parameter sets" icon={<History size={14} />} />
              <div className="max-h-[340px] divide-y divide-line-soft overflow-y-auto">
                {(results.data?.history ?? []).map((run) => (
                  <button
                    key={run.id}
                    onClick={() => loadRun(run.id)}
                    disabled={loadingRun}
                    className={cn(
                      "flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-white/[0.025] disabled:opacity-60",
                      active.id === run.id && "bg-accent/[0.05]",
                    )}
                  >
                    <div>
                      <div className="text-[11.5px] text-ink">
                        Run #{run.id} · {String(run.params.window_trading_days ?? "?")}d · {String(run.params.transaction_cost_bps ?? "?")} bps
                      </div>
                      <div className="text-[10px] text-faint">{fmtDateTime(run.created_at)}</div>
                    </div>
                    <Badge tone={active.id === run.id ? "accent" : "muted"}>{active.id === run.id ? "viewing" : "load"}</Badge>
                  </button>
                ))}
                {!results.data?.history.length && <EmptyState title="No stored runs" message="Run a backtest to create history." />}
              </div>
              <div className="border-t border-line-soft px-4 py-2.5 text-[10.5px] leading-relaxed text-faint">
                {String(active.note ?? "Historical association only; not a trading recommendation.")}
              </div>
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Bucket statistics" subtitle="Sample size, central tendency, dispersion, confidence interval and drawdown" />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1000px] text-left">
                <thead className="border-b border-line bg-base/30">
                  <tr className="text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2.5 font-medium">Bucket</th>
                    <th className="px-3 py-2.5 text-right font-medium">n</th>
                    <th className="px-3 py-2.5 text-right font-medium">Mean</th>
                    <th className="px-3 py-2.5 text-right font-medium">Median</th>
                    <th className="px-3 py-2.5 text-right font-medium">Win rate</th>
                    <th className="px-3 py-2.5 text-right font-medium">Stdev</th>
                    <th className="px-3 py-2.5 text-right font-medium">95% CI</th>
                    <th className="px-3 py-2.5 text-right font-medium">Min / max</th>
                    <th className="px-3 py-2.5 text-right font-medium">Max DD</th>
                    <th className="px-3 py-2.5 text-right font-medium">Excess</th>
                    <th className="px-4 py-2.5 font-medium">Sample</th>
                  </tr>
                </thead>
                <tbody>
                  {groups.map(({ key, group }) => (
                    <tr key={key} className="border-b border-line-soft last:border-0 hover:bg-white/[0.02]">
                      <td className="px-4 py-2.5">
                        <div className="text-[12px] text-ink">{group.label}</div>
                        <div className="num text-[9.5px] text-faint">{key}</div>
                      </td>
                      <td className="num px-3 py-2.5 text-right text-[11.5px] text-muted">{group.n}</td>
                      <td className={cn("num px-3 py-2.5 text-right text-[12px] font-semibold", tone(group.mean_return))}>{pct(group.mean_return)}</td>
                      <td className={cn("num px-3 py-2.5 text-right text-[11.5px]", tone(group.median_return))}>{pct(group.median_return)}</td>
                      <td className="num px-3 py-2.5 text-right text-[11.5px] text-muted">{group.win_rate === null ? "—" : `${(group.win_rate * 100).toFixed(0)}%`}</td>
                      <td className="num px-3 py-2.5 text-right text-[11.5px] text-muted">{group.stdev?.toFixed(2) ?? "—"}%</td>
                      <td className="num px-3 py-2.5 text-right text-[10.5px] text-muted">
                        {group.ci95_low === undefined ? "—" : `${pct(group.ci95_low)} … ${pct(group.ci95_high)}`}
                      </td>
                      <td className="num px-3 py-2.5 text-right text-[10.5px] text-muted">
                        {pct(group.min_return)} / {pct(group.max_return)}
                      </td>
                      <td className={cn("num px-3 py-2.5 text-right text-[11.5px]", tone(group.max_drawdown))}>
                        {group.max_drawdown === undefined ? "—" : `${(group.max_drawdown * 100).toFixed(1)}%`}
                      </td>
                      <td className={cn("num px-3 py-2.5 text-right text-[11.5px]", tone(group.excess_mean))}>{pct(group.excess_mean)}</td>
                      <td className="px-4 py-2.5">
                        {group.sufficient_data ? <Badge tone="positive">adequate</Badge> : <Badge tone="warning">small n</Badge>}
                      </td>
                    </tr>
                  ))}
                  {groups.length === 0 && (
                    <tr>
                      <td colSpan={11} className="px-4 py-8 text-center text-[12px] text-muted">
                        No bucket had enough aligned events for this configuration.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Event-level observations" subtitle="Sentiment at call time vs subsequent return" action={<Badge tone="muted">{active.events.length} events</Badge>} />
            <div className="max-h-[420px] overflow-auto">
              <table className="w-full min-w-[820px] text-left">
                <thead className="sticky top-0 border-b border-line bg-[#121a1d]">
                  <tr className="text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2.5 font-medium">Ticker</th>
                    <th className="px-3 py-2.5 font-medium">Date</th>
                    <th className="px-3 py-2.5 text-right font-medium">Sentiment</th>
                    <th className="px-3 py-2.5 text-right font-medium">Δ prior</th>
                    <th className="px-3 py-2.5 text-right font-medium">Mgmt score</th>
                    <th className="px-3 py-2.5 text-right font-medium">Return</th>
                    <th className="px-3 py-2.5 text-right font-medium">Benchmark</th>
                    <th className="px-4 py-2.5 text-right font-medium">Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {active.events.map((event) => (
                    <tr key={event.call_id} className="border-b border-line-soft last:border-0 hover:bg-white/[0.02]">
                      <td className="px-4 py-2 text-[11.5px] text-ink">{event.ticker}</td>
                      <td className="num px-3 py-2 text-[11px] text-muted">{event.date}</td>
                      <td className={cn("num px-3 py-2 text-right text-[11.5px] font-medium", event.score > 0 ? "text-pos" : event.score < 0 ? "text-neg" : "text-neu")}>
                        {fmtScore(event.score)}
                      </td>
                      <td className={cn("num px-3 py-2 text-right text-[11px]", tone(event.delta))}>{fmtScore(event.delta)}</td>
                      <td className={cn("num px-3 py-2 text-right text-[11px]", tone(event.management_score))}>{fmtScore(event.management_score)}</td>
                      <td className={cn("num px-3 py-2 text-right text-[11.5px] font-medium", tone(event.return_pct))}>{pct(event.return_pct)}</td>
                      <td className={cn("num px-3 py-2 text-right text-[11px]", tone(event.benchmark_return))}>{pct(event.benchmark_return)}</td>
                      <td className="px-4 py-2 text-right">
                        {event.transcript_id ? (
                          <Link to={`/results/${event.transcript_id}`} className="text-[11px] text-accent hover:underline">
                            open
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
          </div>

          <div className="panel border-neu/20 bg-neu/[0.03] p-4">
            <div className="flex items-start gap-2.5">
              <AlertTriangle size={15} className="mt-0.5 shrink-0 text-neu" />
              <div className="text-[11.5px] leading-relaxed text-muted">
                <span className="font-medium text-neu">Interpretation limits.</span> These are in-sample descriptive
                statistics over a small, demo-heavy sample. Confidence intervals are normal approximations and should
                be treated as indicative. The analysis does not control for earnings surprise, guidance revisions,
                macro shocks, or overlapping event windows. It is not a strategy backtest and must not be read as a
                buy/sell signal.
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
