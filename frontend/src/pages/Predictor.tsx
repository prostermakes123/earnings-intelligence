import { useMemo, useState } from "react";
import { AlertTriangle, BrainCircuit, Dices, Play, TrendingUp } from "lucide-react";
import { Area, ComposedChart, CartesianGrid, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../lib/api";
import { cn, SERIES_COLORS } from "../lib/format";
import { Badge, Button, EmptyState, Field, Input, PageHeader, SectionHeader, Select, StatCard } from "../components/ui";
import { ChartTooltip } from "../components/charts";

interface Perf {
  total_return: number;
  cagr: number | null;
  volatility: number;
  sharpe: number | null;
  max_drawdown: number;
}

type Quantiles = Record<"p5" | "p25" | "p50" | "p75" | "p95", number>;

interface PredictorResult {
  ticker: string;
  period: string;
  params: { cost_bps: number; train_fraction: number; retrain_every_days: number; model: string };
  history: { start: string; end: string; bars: number };
  test_period: { start: string; end: string; days: number; train_days_initial: number };
  strategy: Perf & { hit_rate: number | null; information_coefficient: number | null; long_days: number; short_days: number; trades: number };
  buy_and_hold: Perf;
  equity: { date: string; strategy: number; buy_and_hold: number }[];
  monte_carlo: {
    paths: number;
    block_days: number;
    strategy_final: Quantiles;
    benchmark_final: Quantiles;
    prob_beats_benchmark: number;
    prob_loss: number;
    fan: { p5: number[]; p50: number[]; p95: number[] };
  };
  next_day: { as_of: string; predicted_return: number; signal: "long" | "short" | "flat" };
  feature_importance: { feature: string; importance: number }[];
}

const STRATEGY = SERIES_COLORS[0];
const BENCHMARK = SERIES_COLORS[1];

function pct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined) return "—";
  return `${value > 0 ? "+" : ""}${(value * 100).toFixed(digits)}%`;
}

function num(value: number | null | undefined, digits = 2): string {
  return value === null || value === undefined ? "—" : value.toFixed(digits);
}

function toneOf(value: number | null | undefined): "positive" | "negative" | "default" {
  return value ? (value > 0 ? "positive" : "negative") : "default";
}

const FEATURE_LABELS: Record<string, string> = {
  ret_1d: "Return, today",
  ret_2d: "Return, 1 day ago",
  ret_3d: "Return, 2 days ago",
  ret_4d: "Return, 3 days ago",
  ret_5d: "Return, 4 days ago",
  px_vs_sma5: "Price vs 5-day MA",
  px_vs_sma20: "Price vs 20-day MA",
  px_vs_sma50: "Price vs 50-day MA",
  sma5_vs_sma20: "5-day vs 20-day MA",
  vol_5d: "5-day volatility",
  vol_20d: "20-day volatility",
  volume_ratio: "Volume vs 20-day avg",
};

function EquityChart({ result }: { result: PredictorResult }) {
  const data = useMemo(
    () =>
      result.equity.map((row, i) => ({
        label: row.date,
        strategy: row.strategy,
        buy_and_hold: row.buy_and_hold,
        mc_band: [result.monte_carlo.fan.p5[i], result.monte_carlo.fan.p95[i]],
        mc_median: result.monte_carlo.fan.p50[i],
      })),
    [result],
  );
  const fmt = (value: any) => (Array.isArray(value) ? `${value[0].toFixed(2)}× – ${value[1].toFixed(2)}×` : `${Number(value).toFixed(3)}×`);
  const axis = { fill: "#94A3B8", fontSize: 11, fontFamily: "Inter, sans-serif" };
  return (
    <div style={{ height: 320 }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
          <CartesianGrid stroke="#1B2940" strokeDasharray="3 4" vertical={false} />
          <XAxis dataKey="label" tick={axis} axisLine={false} tickLine={false} minTickGap={48} />
          <YAxis tick={axis} axisLine={false} tickLine={false} domain={["auto", "auto"]} width={54} tickFormatter={(v) => `${Number(v).toFixed(1)}×`} />
          <Tooltip content={<ChartTooltip formatter={fmt} />} cursor={{ stroke: "#2A3B55", strokeDasharray: "3 3" }} />
          <Area dataKey="mc_band" name="Monte Carlo 5–95%" stroke="none" fill={STRATEGY} fillOpacity={0.1} isAnimationActive={false} />
          <Line dataKey="mc_median" name="Monte Carlo median" stroke={STRATEGY} strokeOpacity={0.55} strokeDasharray="4 4" strokeWidth={1.2} dot={false} isAnimationActive={false} />
          <Line dataKey="buy_and_hold" name="Buy & hold" stroke={BENCHMARK} strokeWidth={1.7} dot={false} isAnimationActive={false} />
          <Line dataKey="strategy" name="Long/short model" stroke={STRATEGY} strokeWidth={2} dot={false} isAnimationActive={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

function OutcomeRow({ label, q, color }: { label: string; q: Quantiles; color: string }) {
  return (
    <tr className="border-b border-line-soft last:border-0">
      <td className="px-4 py-2 text-[12px] text-ink">
        <span className="mr-2 inline-block h-1.5 w-1.5 rounded-full align-middle" style={{ background: color }} />
        {label}
      </td>
      {(["p5", "p25", "p50", "p75", "p95"] as const).map((key) => (
        <td key={key} className={cn("num px-3 py-2 text-right text-[11.5px]", q[key] > 0 ? "text-pos" : q[key] < 0 ? "text-neg" : "text-muted")}>
          {pct(q[key])}
        </td>
      ))}
    </tr>
  );
}

export default function Predictor() {
  const [ticker, setTicker] = useState("AAPL");
  const [period, setPeriod] = useState("5y");
  const [cost, setCost] = useState("5");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PredictorResult | null>(null);

  async function run() {
    setRunning(true);
    setError(null);
    try {
      setResult(await api.post<PredictorResult>("/predictor/run", { ticker: ticker.trim(), period, cost_bps: Number(cost) }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Prediction failed.");
    } finally {
      setRunning(false);
    }
  }

  const s = result?.strategy;
  const b = result?.buy_and_hold;
  const mc = result?.monte_carlo;
  const maxImportance = Math.max(...(result?.feature_importance.map((f) => f.importance) ?? [1]));

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Quant research"
        title="Return Predictor"
        description="A Random Forest trained on moving averages, lagged returns and rolling volatility predicts next-day returns. A long/short strategy is backtested walk-forward against buy-and-hold and stress-tested with Monte Carlo resampling."
        actions={<Badge tone="neutral">research only</Badge>}
      />

      <form
        className="panel overflow-hidden"
        onSubmit={(event) => {
          event.preventDefault();
          void run();
        }}
      >
        <SectionHeader title="Run configuration" subtitle="Daily adjusted prices from Yahoo Finance" icon={<BrainCircuit size={14} />} />
        <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Ticker" hint="Any Yahoo symbol, e.g. AAPL, MSFT, SPY">
            <Input value={ticker} maxLength={12} aria-label="Ticker" onChange={(event) => setTicker(event.target.value.toUpperCase())} required />
          </Field>
          <Field label="History" hint="First 60% trains the initial model">
            <Select value={period} onChange={(event) => setPeriod(event.target.value)}>
              <option value="2y">2 years</option>
              <option value="5y">5 years</option>
              <option value="10y">10 years</option>
            </Select>
          </Field>
          <Field label="Cost per position change" hint="Basis points, charged on every flip">
            <Input type="number" min={0} max={100} step={0.5} value={cost} onChange={(event) => setCost(event.target.value)} />
          </Field>
          <div className="flex items-end">
            <Button variant="primary" className="w-full" type="submit" loading={running}>
              <Play size={13} /> Train &amp; backtest
            </Button>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
          <span>Walk-forward: retrained quarterly on past data only, so no look-ahead.</span>
          <span>·</span>
          <span>Long when the predicted return is above 0, short when below.</span>
          <span>·</span>
          <span>Monte Carlo: 1,000 paired block-bootstrap paths.</span>
        </div>
      </form>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-neg/25 bg-neg/[0.06] px-3 py-2 text-[12px] text-neg">
          <AlertTriangle size={13} /> {error}
        </div>
      )}

      {running ? (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="skeleton h-24 rounded-xl" />
            ))}
          </div>
          <div className="skeleton h-80 rounded-xl" />
        </div>
      ) : !result || !s || !b || !mc ? (
        <div className="panel">
          <EmptyState title="No model run yet" message="Pick a ticker and press Train & backtest. A run takes a few seconds." />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard
              label={`Next-day call · ${result.ticker}`}
              value={result.next_day.signal.toUpperCase()}
              tone={result.next_day.signal === "long" ? "positive" : result.next_day.signal === "short" ? "negative" : "default"}
              sub={`Predicted ${pct(result.next_day.predicted_return, 2)} after the ${result.next_day.as_of} close`}
              icon={<TrendingUp size={14} />}
            />
            <StatCard
              label="Model vs buy & hold"
              value={pct(s.total_return)}
              tone={toneOf(s.total_return)}
              sub={`Buy & hold ${pct(b.total_return)} over ${result.test_period.days} test days`}
            />
            <StatCard
              label="Hit rate / IC"
              value={s.hit_rate === null ? "—" : `${(s.hit_rate * 100).toFixed(1)}%`}
              tone={s.hit_rate !== null && s.hit_rate > 0.52 ? "accent" : "default"}
              sub={`Information coefficient ${num(s.information_coefficient, 3)} · coin flip is 50%`}
            />
            <StatCard
              label="P(beats buy & hold)"
              value={`${(mc.prob_beats_benchmark * 100).toFixed(0)}%`}
              tone={mc.prob_beats_benchmark >= 0.5 ? "positive" : "negative"}
              sub={`P(loss) ${(mc.prob_loss * 100).toFixed(0)}% across ${mc.paths.toLocaleString()} resampled paths`}
              icon={<Dices size={14} />}
            />
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader
              title="Out-of-sample equity"
              subtitle={`${result.test_period.start} → ${result.test_period.end} · growth of $1, net of costs · shaded band is the Monte Carlo 5–95% range`}
            />
            <div className="px-3 pb-2 pt-4">
              <EquityChart result={result} />
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
              <span className="flex items-center gap-1.5"><span className="h-1.5 w-3 rounded-full" style={{ background: STRATEGY }} />Long/short model</span>
              <span className="flex items-center gap-1.5"><span className="h-1.5 w-3 rounded-full" style={{ background: BENCHMARK }} />Buy &amp; hold</span>
              <span className="flex items-center gap-1.5"><span className="h-1.5 w-3 rounded-sm opacity-40" style={{ background: STRATEGY }} />Monte Carlo 5–95% (dashed: median)</span>
            </div>
          </div>

          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
            <div className="panel overflow-hidden">
              <SectionHeader title="Performance" subtitle="Test period only; Sharpe assumes a 0% risk-free rate" />
              <div className="overflow-x-auto">
                <table className="w-full min-w-[520px] text-left">
                  <thead className="border-b border-line bg-base/30">
                    <tr className="text-[10px] uppercase tracking-[0.1em] text-muted">
                      <th className="px-4 py-2.5 font-medium">Metric</th>
                      <th className="px-3 py-2.5 text-right font-medium">Model</th>
                      <th className="px-4 py-2.5 text-right font-medium">Buy &amp; hold</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[
                      ["Total return", pct(s.total_return), pct(b.total_return)],
                      ["CAGR", pct(s.cagr), pct(b.cagr)],
                      ["Volatility (ann.)", pct(s.volatility), pct(b.volatility)],
                      ["Sharpe", num(s.sharpe), num(b.sharpe)],
                      ["Max drawdown", pct(s.max_drawdown), pct(b.max_drawdown)],
                      ["Days long / short", `${s.long_days} / ${s.short_days}`, `${result.test_period.days} / 0`],
                      ["Position changes", String(s.trades), "1"],
                    ].map(([label, model, bench]) => (
                      <tr key={label} className="border-b border-line-soft last:border-0">
                        <td className="px-4 py-2 text-[12px] text-muted">{label}</td>
                        <td className="num px-3 py-2 text-right text-[12px] text-ink">{model}</td>
                        <td className="num px-4 py-2 text-right text-[12px] text-ink">{bench}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
                {result.params.model} · initial training {result.test_period.train_days_initial} days · retrained every {result.params.retrain_every_days} days · {result.params.cost_bps} bps per flip
              </div>
            </div>

            <div className="panel overflow-hidden">
              <SectionHeader title="Feature importance" subtitle="Final model, trained on all history" />
              <div className="space-y-2 p-4">
                {result.feature_importance.map(({ feature, importance }) => (
                  <div key={feature} className="grid grid-cols-[140px_minmax(0,1fr)_44px] items-center gap-2 text-[11.5px]">
                    <span className="truncate text-muted">{FEATURE_LABELS[feature] ?? feature}</span>
                    <div className="h-2 overflow-hidden rounded-full bg-white/[0.04]">
                      <div className="h-full rounded-full" style={{ width: `${(importance / maxImportance) * 100}%`, background: STRATEGY, opacity: 0.8 }} />
                    </div>
                    <span className="num text-right text-faint">{(importance * 100).toFixed(1)}%</span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader
              title="Monte Carlo outcome distribution"
              subtitle={`Total return over ${result.test_period.days} days across ${mc.paths.toLocaleString()} paths, resampled in ${mc.block_days}-day blocks on the same days for both series`}
            />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-left">
                <thead className="border-b border-line bg-base/30">
                  <tr className="text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2.5 font-medium">Series</th>
                    {["5th", "25th", "Median", "75th", "95th"].map((h) => (
                      <th key={h} className="px-3 py-2.5 text-right font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <OutcomeRow label="Long/short model" q={mc.strategy_final} color={STRATEGY} />
                  <OutcomeRow label="Buy & hold" q={mc.benchmark_final} color={BENCHMARK} />
                </tbody>
              </table>
            </div>
          </div>

          <div className="panel border-neu/20 bg-neu/[0.03] p-4">
            <div className="flex items-start gap-2.5">
              <AlertTriangle size={15} className="mt-0.5 shrink-0 text-neu" />
              <div className="text-[11.5px] leading-relaxed text-muted">
                <span className="font-medium text-neu">Interpretation limits.</span> Next-day returns are mostly noise. An
                information coefficient near 0 and a hit rate near 50% mean the model has no edge, and a single lucky equity
                curve can hide that, which is why the Monte Carlo range is shown. Costs are a flat estimate; slippage,
                borrow fees for shorts and taxes are ignored. This is a research exercise, not a trading signal.
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
