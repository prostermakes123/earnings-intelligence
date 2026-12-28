import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { CartesianGrid, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { api } from "../lib/api";
import { Button, Input, PageHeader, Select, TabPanel, Tabs } from "../components/ui";
import { Card, ErrorBox, LineChartSimple, Metric, Note, PALETTE, frac, money, num, useAction } from "../components/fi";

type Perf = { days: number; cumulative_return?: number; annualized_return?: number; volatility?: number; sharpe?: number | null; sortino?: number | null;
  max_drawdown?: number; win_rate?: number | null; exposure?: number };
interface Backtest { ticker: string; benchmark: string; start: string; end: string; split_date: string; trades: number;
  full: { strategy: Perf; benchmark: Perf }; in_sample: { strategy: Perf; benchmark: Perf }; out_of_sample: { strategy: Perf; benchmark: Perf };
  equity: { date: string; strategy: number; benchmark: number; position: number }[]; assumptions: Record<string, string> }
interface Fit { n: number; r_squared: number | null; coefficients: Record<string, number>; std_errors: Record<string, number>; t_stats: Record<string, number | null>;
  start: string; end: string; [k: string]: unknown }

const PERIODS = ["1y", "2y", "5y", "10y", "max"];
const STRATS: Record<string, { label: string; params: [string, string, number][] }> = {
  buy_and_hold: { label: "Buy and hold", params: [] },
  ma_crossover: { label: "Moving-average crossover", params: [["fast", "Fast moving average (days)", 50], ["slow", "Slow moving average (days)", 200]] },
  momentum: { label: "Time-series momentum", params: [["lookback", "Lookback (days)", 126], ["threshold", "Entry threshold (return)", 0]] },
  mean_reversion: { label: "Mean reversion (z-score)", params: [["window", "Window (days)", 20], ["entry_z", "Enter below −z", 1.5], ["exit_z", "Exit above −z", 0]] },
};
const tickers = (s: string) => s.split(/[\s,]+/).map((x) => x.trim().toUpperCase()).filter(Boolean);
const L = ({ label, hint, children, className }: { label: string; hint?: string; children: ReactNode; className?: string }) => (
  <label className={className}><span className="label mb-1 block">{label}</span>{children}{hint && <span className="mt-1 block text-[12px] text-faint">{hint}</span>}</label>
);
const PeriodSelect = ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
  <Select value={value} onChange={(e) => onChange(e.target.value)} className="w-24">{PERIODS.map((p) => <option key={p}>{p}</option>)}</Select>
);

function PerfTable({ r }: { r: Backtest }) {
  const rows: [string, (p: Perf) => string][] = [["Cumulative return", (p) => frac(p.cumulative_return, 1, true)], ["Annualized return", (p) => frac(p.annualized_return, 1, true)],
    ["Volatility (ann.)", (p) => frac(p.volatility, 1)], ["Sharpe", (p) => num(p.sharpe, 2)], ["Sortino", (p) => num(p.sortino, 2)],
    ["Max drawdown", (p) => frac(p.max_drawdown, 1)], ["Win rate (days in market)", (p) => frac(p.win_rate, 1)], ["Exposure", (p) => frac(p.exposure, 0)]];
  const sections = [["Full period", r.full], ["In-sample", r.in_sample], [`Out-of-sample (from ${r.split_date})`, r.out_of_sample]] as const;
  return (
    <div className="overflow-x-auto"><table className="w-full text-[12px]">
      <thead className="text-[12px] text-muted"><tr><th className="px-3 py-2 text-left">Metric</th>{sections.map(([l]) => <th key={l} colSpan={2} className="px-3 text-center">{l}</th>)}</tr>
        <tr><th />{sections.map(([l]) => [<th key={l + "s"} className="px-3 text-right normal-case">Strategy</th>, <th key={l + "b"} className="px-3 text-right normal-case">{r.benchmark}</th>])}</tr></thead>
      <tbody>{rows.map(([label, f]) => <tr key={label} className="border-t border-line-soft"><td className="px-3 py-1.5 text-muted">{label}</td>
        {sections.map(([l, s]) => [<td key={l + "s"} className="num px-3 text-right text-ink">{f(s.strategy)}</td>, <td key={l + "b"} className="num px-3 text-right text-muted">{f(s.benchmark)}</td>])}</tr>)}</tbody>
    </table></div>
  );
}

function BacktestTab() {
  const [f, setF] = useState({ ticker: "SPY", strategy: "ma_crossover", period: "10y", benchmark: "SPY", cost_bps: "5", slippage_bps: "2", oos_fraction: "0.3" });
  const [params, setParams] = useState<Record<string, string>>({});
  const [r, setR] = useState<Backtest | null>(null);
  const { busy, error, run } = useAction();
  const spec = STRATS[f.strategy];
  return (
    <div className="space-y-4">
      <Card title="Strategy backtest" subtitle="Daily adjusted closes; signals computed at the close are filled at the next close.">
        <form className="grid gap-2 md:grid-cols-4 xl:grid-cols-8" onSubmit={(e) => { e.preventDefault(); void run(async () => setR(await api.post<Backtest>("/quant/backtest", {
          ticker: f.ticker, strategy: f.strategy, period: f.period, benchmark: f.benchmark, cost_bps: Number(f.cost_bps), slippage_bps: Number(f.slippage_bps), oos_fraction: Number(f.oos_fraction),
          params: Object.fromEntries(spec.params.map(([k, , d]) => [k, Number(params[k] ?? d)])) }))); }}>
          <L label="Ticker"><Input value={f.ticker} onChange={(e) => setF({ ...f, ticker: e.target.value.toUpperCase() })} /></L>
          <L label="Strategy" className="md:col-span-2"><Select value={f.strategy} onChange={(e) => setF({ ...f, strategy: e.target.value })}>{Object.entries(STRATS).map(([k, s]) => <option key={k} value={k}>{s.label}</option>)}</Select></L>
          {spec.params.map(([k, label, d]) => <L key={k} label={label}><Input inputMode="decimal" value={params[k] ?? String(d)} onChange={(e) => setParams({ ...params, [k]: e.target.value })} /></L>)}
          <L label="Period"><PeriodSelect value={f.period} onChange={(v) => setF({ ...f, period: v })} /></L>
          <L label="Benchmark"><Input value={f.benchmark} onChange={(e) => setF({ ...f, benchmark: e.target.value.toUpperCase() })} /></L>
          <L label="Commission (bps)" hint="Cost per trade; 1 bp = 0.01%."><Input inputMode="decimal" value={f.cost_bps} onChange={(e) => setF({ ...f, cost_bps: e.target.value })} /></L>
          <L label="Slippage (bps)" hint="Price drift on each fill."><Input inputMode="decimal" value={f.slippage_bps} onChange={(e) => setF({ ...f, slippage_bps: e.target.value })} /></L>
          <L label="Out-of-sample share" hint="Held back to test on data the rules never saw."><Select value={f.oos_fraction} onChange={(e) => setF({ ...f, oos_fraction: e.target.value })}>{["0.2", "0.3", "0.4", "0.5"].map((x) => <option key={x} value={x}>{Number(x) * 100}%</option>)}</Select></L>
          <div className="flex items-end"><Button variant="primary" type="submit" loading={busy} className="w-full">Run</Button></div>
        </form>
      </Card>
      <ErrorBox message={error} />
      {r && <>
        <Card title={`${STRATS[f.strategy]?.label ?? ""} on ${r.ticker} vs ${r.benchmark}`} subtitle={`${r.start} → ${r.end} · ${r.trades} position changes · growth of $1`}>
          <LineChartSimple data={r.equity} height={260} yFormat={(v) => `$${v.toFixed(2)}`} series={[{ key: "strategy", name: "Strategy" }, { key: "benchmark", name: r.benchmark, dashed: true }]} />
        </Card>
        <Card title="Performance" bodyClass="p-0" footer={Object.values(r.assumptions).join(" ")}><PerfTable r={r} /></Card>
      </>}
    </div>
  );
}

function CoefTable({ fit, labels }: { fit: Fit; labels?: Record<string, string> }) {
  return (
    <table className="w-full text-[12px]"><thead className="text-[12px] text-muted"><tr>{["Term", "Coefficient", "Std. error", "t-stat"].map((h) => <th key={h} className="px-2 py-1 text-right first:text-left">{h}</th>)}</tr></thead>
      <tbody>{Object.keys(fit.coefficients).map((k) => <tr key={k} className="border-t border-line-soft"><td className="px-2 py-1 text-muted">{labels?.[k] ?? k}</td>
        <td className="num px-2 text-right text-ink">{num(fit.coefficients[k], 4)}</td><td className="num px-2 text-right">{num(fit.std_errors[k], 4)}</td>
        <td className="num px-2 text-right">{num(fit.t_stats[k], 2)}</td></tr>)}</tbody></table>
  );
}

function FactorTab() {
  const [ticker, setTicker] = useState("AAPL");
  const [benchmark, setBenchmark] = useState("SPY");
  const [period, setPeriod] = useState("5y");
  const [capm, setCapm] = useState<Fit | null>(null);
  const [ff, setFf] = useState<Fit | null>(null);
  const [y, setY] = useState("NVDA");
  const [xs, setXs] = useState("SPY, QQQ");
  const [reg, setReg] = useState<Fit | null>(null);
  const a = useAction(), b = useAction(), c = useAction();
  return (
    <div className="space-y-4">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); setCapm(null); setFf(null);
        void a.run(async () => setCapm(await api.post<Fit>("/quant/capm", { ticker, benchmark, period })));
        void b.run(async () => setFf(await api.post<Fit>("/quant/fama-french", { ticker, period }))); }}>
        <L label="Ticker"><Input value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} className="w-28" /></L>
        <L label="Market proxy"><Input value={benchmark} onChange={(e) => setBenchmark(e.target.value.toUpperCase())} className="w-28" /></L>
        <L label="Period"><PeriodSelect value={period} onChange={setPeriod} /></L>
        <Button variant="primary" type="submit" loading={a.busy || b.busy}>Estimate CAPM & Fama-French</Button>
      </form>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="CAPM" subtitle={capm ? `${capm.start} → ${capm.end} · ${capm.n} daily returns` : "Excess returns regressed on market excess returns"} footer={capm ? `${capm.risk_free_note} ${capm.interpretation_note}` : undefined}>
          <ErrorBox message={a.error} />
          {capm && <div className="space-y-3"><div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Metric label="Beta" value={num(capm.beta as number, 2)} /><Metric label="Alpha (annualized)" value={frac(capm.alpha_annualized as number, 2, true)} />
            <Metric label="R²" value={num(capm.r_squared, 3)} /><Metric label="CAPM expected return" value={frac(capm.capm_expected_return as number, 1)}
              sub={`rf ${frac(capm.risk_free_annual as number, 2)} + β × premium ${frac(capm.market_premium_annual as number, 1)}`} /></div>
            <CoefTable fit={capm} labels={{ intercept: "Alpha (daily)", market: "Beta" }} /></div>}
        </Card>
        <Card title="Fama-French 3-factor" subtitle={ff ? `${ff.start} → ${ff.end} · ${ff.n} days` : "Loadings on market, size (SMB) and value (HML)"} footer={ff ? `${ff.source} ${ff.note}` : undefined}>
          <ErrorBox message={b.error} />
          {ff && <div className="space-y-3"><div className="grid grid-cols-2 gap-3"><Metric label="Alpha (annualized)" value={frac(ff.alpha_annualized as number, 2, true)} /><Metric label="R²" value={num(ff.r_squared, 3)} /></div>
            <CoefTable fit={ff} labels={{ intercept: "Alpha (daily)", mkt_rf: "Market − rf", smb: "SMB (size)", hml: "HML (value)" }} /></div>}
        </Card>
      </div>
      <Card title="Multi-factor regression" subtitle="Daily returns of one asset on one or more others (OLS with intercept)">
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); void c.run(async () => setReg(await api.post<Fit>("/quant/regression", { y, x: tickers(xs), period }))); }}>
          <L label="Dependent (y)"><Input value={y} onChange={(e) => setY(e.target.value.toUpperCase())} className="w-28" /></L>
          <L label="Explanatory (x), comma-separated"><Input value={xs} onChange={(e) => setXs(e.target.value.toUpperCase())} className="w-64" /></L>
          <Button type="submit" loading={c.busy}>Fit</Button>
        </form>
        <ErrorBox message={c.error} />
        {reg && <div className="mt-3 space-y-2"><p className="text-[12px] text-muted">{reg.start} → {reg.end} · n = {reg.n} · R² {num(reg.r_squared, 3)}</p><CoefTable fit={reg} /></div>}
      </Card>
    </div>
  );
}

interface BS { d1: number; d2: number; call: Record<string, number>; put: Record<string, number>; put_call_parity_gap: number; assumptions: string }

function OptionsTab() {
  const [f, setF] = useState({ spot: "100", strike: "100", days: "365", rate: "4.0", volatility: "20", dividend_yield: "0" });
  const [ticker, setTicker] = useState("");
  const [r, setR] = useState<BS | null>(null);
  const { busy, error, run } = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <div className="space-y-4">
      <Card title="Black-Scholes option pricing" subtitle="European options. Rate, volatility and dividend yield are annual percentages.">
        <form className="grid gap-2 md:grid-cols-4 xl:grid-cols-8" onSubmit={(e) => { e.preventDefault(); void run(async () => setR(await api.post<BS>("/quant/black-scholes", {
          spot: Number(f.spot), strike: Number(f.strike), days: Number(f.days), rate: Number(f.rate) / 100, volatility: Number(f.volatility) / 100, dividend_yield: Number(f.dividend_yield) / 100 }))); }}>
          <L label="Spot"><Input inputMode="decimal" value={f.spot} onChange={set("spot")} /></L>
          <L label="Strike"><Input inputMode="decimal" value={f.strike} onChange={set("strike")} /></L>
          <L label="Days to expiry"><Input inputMode="decimal" value={f.days} onChange={set("days")} /></L>
          <L label="Risk-free rate %"><Input inputMode="decimal" value={f.rate} onChange={set("rate")} /></L>
          <L label="Volatility %"><Input inputMode="decimal" value={f.volatility} onChange={set("volatility")} /></L>
          <L label="Dividend yield %"><Input inputMode="decimal" value={f.dividend_yield} onChange={set("dividend_yield")} /></L>
          <div className="flex items-end"><Button variant="primary" type="submit" loading={busy} className="w-full">Price</Button></div>
        </form>
        <form className="mt-3 flex flex-wrap items-end gap-2 border-t border-line-soft pt-3" onSubmit={(e) => { e.preventDefault(); void run(async () => {
          const h = await api.post<{ spot: number; annualized_volatility: number }>("/quant/historical-volatility", { ticker, period: "1y" });
          setF({ ...f, spot: h.spot.toFixed(2), strike: h.spot.toFixed(0), volatility: (h.annualized_volatility * 100).toFixed(1) }); }); }}>
          <L label="Fill spot and 1-year historical volatility from"><Input value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} placeholder="Ticker" className="w-28" /></L>
          <Button size="sm" type="submit" disabled={!ticker} loading={busy}>Fill</Button>
        </form>
      </Card>
      <ErrorBox message={error} />
      {r && (
        <Card title="Prices and Greeks" footer={`${r.assumptions} Vega and rho per 1 percentage point; theta per calendar day. Put-call parity check: ${r.put_call_parity_gap.toExponential(2)}.`}>
          <table className="w-full text-[12.5px]"><thead className="text-[12px] text-muted"><tr>{["", "Price", "Delta", "Gamma", "Vega", "Theta", "Rho"].map((h) => <th key={h} className="px-2 py-1 text-right first:text-left">{h}</th>)}</tr></thead>
            <tbody>{(["call", "put"] as const).map((k) => <tr key={k} className="border-t border-line-soft"><td className="px-2 py-1.5 capitalize text-ink">{k}</td>
              <td className="num px-2 text-right font-semibold text-accent">{money(r[k].price)}</td>
              {["delta", "gamma", "vega", "theta", "rho"].map((g) => <td key={g} className="num px-2 text-right">{num(r[k][g], 4)}</td>)}</tr>)}</tbody></table>
          <p className="mt-2 text-[12px] text-faint">d1 = {num(r.d1, 4)} · d2 = {num(r.d2, 4)}</p>
        </Card>
      )}
    </div>
  );
}

interface MC { fan: { day: number; p5: number; p25: number; p50: number; p75: number; p95: number }[]; final_percentiles: Record<string, number>; prob_loss: number;
  expected_final: number; var_95: number; cvar_95: number; inputs: { spot: number; mu: number; sigma: number; days: number; paths: number; estimated_from: string }; note: string }

function MonteCarloTab() {
  const [f, setF] = useState({ ticker: "SPY", period: "5y", days: "252", paths: "5000", mu: "", sigma: "" });
  const [r, setR] = useState<MC | null>(null);
  const { busy, error, run } = useAction();
  return (
    <div className="space-y-4">
      <Card title="Monte Carlo price simulation" subtitle="Geometric Brownian motion. Leave drift and volatility blank to estimate them from history.">
        <form className="grid gap-2 md:grid-cols-4 xl:grid-cols-7" onSubmit={(e) => { e.preventDefault(); void run(async () => setR(await api.post<MC>("/quant/monte-carlo", {
          ticker: f.ticker || null, period: f.period, days: Number(f.days), paths: Number(f.paths),
          mu: f.mu === "" ? null : Number(f.mu) / 100, sigma: f.sigma === "" ? null : Number(f.sigma) / 100 }))); }}>
          <L label="Ticker"><Input value={f.ticker} onChange={(e) => setF({ ...f, ticker: e.target.value.toUpperCase() })} /></L>
          <L label="Estimation period"><PeriodSelect value={f.period} onChange={(v) => setF({ ...f, period: v })} /></L>
          <L label="Horizon (trading days)"><Input inputMode="numeric" value={f.days} onChange={(e) => setF({ ...f, days: e.target.value })} /></L>
          <L label="Paths"><Input inputMode="numeric" value={f.paths} onChange={(e) => setF({ ...f, paths: e.target.value })} /></L>
          <L label="Drift % (optional)"><Input inputMode="decimal" value={f.mu} onChange={(e) => setF({ ...f, mu: e.target.value })} /></L>
          <L label="Volatility % (optional)"><Input inputMode="decimal" value={f.sigma} onChange={(e) => setF({ ...f, sigma: e.target.value })} /></L>
          <div className="flex items-end"><Button variant="primary" type="submit" loading={busy} className="w-full">Simulate</Button></div>
        </form>
      </Card>
      <ErrorBox message={error} />
      {r && <>
        <div className="panel grid grid-cols-2 gap-4 p-4 md:grid-cols-6">
          <Metric label="Start price" value={money(r.inputs.spot)} sub={r.inputs.estimated_from} />
          <Metric label="Drift / volatility" value={`${frac(r.inputs.mu, 1)} / ${frac(r.inputs.sigma, 1)}`} />
          <Metric label="Median outcome" value={money(r.final_percentiles.p50)} sub={`5–95%: ${money(r.final_percentiles.p5)}–${money(r.final_percentiles.p95)}`} />
          <Metric label="Probability of loss" value={frac(r.prob_loss, 1)} />
          <Metric label="VaR 95%" value={frac(r.var_95, 1)} sub="loss at the 5th percentile" />
          <Metric label="CVaR 95%" value={frac(r.cvar_95, 1)} sub="average loss beyond VaR" />
        </div>
        <Card title="Simulated price percentiles" subtitle={`${r.inputs.paths.toLocaleString()} paths over ${r.inputs.days} trading days`} footer={r.note}>
          <LineChartSimple data={r.fan} xKey="day" height={260} yFormat={(v) => `$${v.toFixed(0)}`}
            series={[{ key: "p95", name: "95th", dashed: true, color: PALETTE[6] }, { key: "p75", name: "75th", color: PALETTE[5] }, { key: "p50", name: "Median", color: PALETTE[0] },
              { key: "p25", name: "25th", color: PALETTE[5] }, { key: "p5", name: "5th", dashed: true, color: PALETTE[6] }]} />
        </Card>
      </>}
    </div>
  );
}

interface Opt { weights: Record<string, number>; expected_return: number; volatility: number; sharpe: number | null }
interface OptResult { min_variance: Opt | null; max_sharpe: Opt | null; equal_weight: Opt; frontier: { expected_return: number; volatility: number }[];
  assets: { ticker: string; expected_return: number; volatility: number }[]; start: string; end: string; risk_free_note: string; note: string }
interface Corr { tickers: string[]; matrix: number[][]; annualized_volatility: Record<string, number>; start: string; end: string; days: number }

function PortfolioTab() {
  const [list, setList] = useState("AAPL, MSFT, NVDA, JPM, XOM, JNJ");
  const [period, setPeriod] = useState("5y");
  const [opt, setOpt] = useState<OptResult | null>(null);
  const [corr, setCorr] = useState<Corr | null>(null);
  const { busy, error, run } = useAction();
  const portfolios = opt ? ([["Minimum variance", opt.min_variance], ["Maximum Sharpe", opt.max_sharpe], ["Equal weight", opt.equal_weight]] as const) : [];
  const pct = (v: number) => `${(v * 100).toFixed(0)}%`;
  return (
    <div className="space-y-4">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => {
        const body = { tickers: tickers(list), period };
        const [o, c] = await Promise.all([api.post<OptResult>("/quant/optimize", body), api.post<Corr>("/quant/correlation", body)]);
        setOpt(o); setCorr(c); }); }}>
        <L label="Assets (2–12, comma-separated)" className="min-w-[280px] flex-1"><Input value={list} onChange={(e) => setList(e.target.value.toUpperCase())} /></L>
        <L label="Period"><PeriodSelect value={period} onChange={setPeriod} /></L>
        <Button variant="primary" type="submit" loading={busy}>Optimize & correlate</Button>
      </form>
      <ErrorBox message={error} />
      {opt && <>
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
          <Card title="Efficient frontier" subtitle={`${opt.start} → ${opt.end} · annualized`} footer={`${opt.note} ${opt.risk_free_note}`}>
            <div className="h-[280px]"><ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
                <CartesianGrid stroke="#1A1C1F" strokeDasharray="3 4" />
                <XAxis type="number" dataKey="volatility" name="Volatility" tickFormatter={pct} tick={{ fill: "#9BA0A6", fontSize: 11 }} domain={["auto", "auto"]} />
                <YAxis type="number" dataKey="expected_return" name="Return" tickFormatter={pct} tick={{ fill: "#9BA0A6", fontSize: 11 }} width={48} domain={["auto", "auto"]} />
                <ZAxis range={[40, 40]} />
                <Tooltip formatter={(v) => pct(Number(v))} contentStyle={{ background: "#0A0B0C", border: "1px solid #26292D", fontSize: 11 }} />
                <Scatter name="Frontier" data={opt.frontier} fill={PALETTE[0]} line={{ stroke: PALETTE[0] }} />
                <Scatter name="Assets" data={opt.assets} fill={PALETTE[2]} />
              </ScatterChart>
            </ResponsiveContainer></div>
            <p className="text-[12px] text-faint">Teal: frontier portfolios. Amber: individual assets ({opt.assets.map((a) => a.ticker).join(", ")}).</p>
          </Card>
          <Card title="Portfolios" bodyClass="p-0">
            <table className="w-full text-[12px]"><thead className="text-[12px] text-muted"><tr><th className="px-3 py-2 text-left">Weight</th>{portfolios.map(([l]) => <th key={l} className="px-3 text-right">{l}</th>)}</tr></thead>
              <tbody>
                {opt.assets.map((a) => <tr key={a.ticker} className="border-t border-line-soft"><td className="px-3 py-1 text-ink">{a.ticker}</td>{portfolios.map(([l, p]) => <td key={l} className="num px-3 text-right">{p ? frac(p.weights[a.ticker], 1) : "—"}</td>)}</tr>)}
                {([["Expected return", (p: Opt) => frac(p.expected_return, 1)], ["Volatility", (p: Opt) => frac(p.volatility, 1)], ["Sharpe", (p: Opt) => num(p.sharpe, 2)]] as const).map(([l, fn]) => (
                  <tr key={l} className="border-t border-line text-muted"><td className="px-3 py-1">{l}</td>{portfolios.map(([k, p]) => <td key={k} className="num px-3 text-right text-ink">{p ? fn(p) : "—"}</td>)}</tr>))}
              </tbody></table>
          </Card>
        </div>
      </>}
      {corr && (
        <Card title="Correlation matrix" subtitle={`Daily returns, ${corr.start} → ${corr.end} (${corr.days} days)`}>
          <div className="overflow-x-auto"><table className="text-[12px]"><thead><tr><th />{corr.tickers.map((t) => <th key={t} className="px-2 text-muted">{t}</th>)}<th className="px-3 text-muted">Ann. vol</th></tr></thead>
            <tbody>{corr.matrix.map((row, i) => <tr key={i}><td className="pr-3 text-muted">{corr.tickers[i]}</td>{row.map((v, j) => (
              <td key={j} className="num px-2 py-1 text-center" style={{ background: v >= 0 ? `rgba(20,184,166,${v * 0.4})` : `rgba(244,63,94,${-v * 0.4})` }}>{v.toFixed(2)}</td>))}
              <td className="num px-3 text-right">{frac(corr.annualized_volatility[corr.tickers[i]], 1)}</td></tr>)}</tbody></table></div>
        </Card>
      )}
    </div>
  );
}

const MORE = [["/predictor", "Return Predictor", "Walk-forward Random Forest on earnings sentiment features, with a long/short backtest and Monte Carlo."],
  ["/backtesting", "Sentiment backtesting", "Test trading rules built on earnings sentiment signals."], ["/event-study", "Event study", "Abnormal returns around earnings events."],
  ["/drift", "Sentiment drift", "How sentiment changes between earnings reports."], ["/sentiment", "Sentiment trends", "Long-run sentiment series by company."],
  ["/models", "Model performance", "Accuracy and calibration of the sentiment models."]] as const;

export default function QuantLab() {
  const [tab, setTab] = useState<"backtest" | "factors" | "options" | "mc" | "portfolio">("backtest");
  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Research" title="Quant lab" description="Backtests with costs, slippage and out-of-sample results; factor models; option pricing; simulation; correlation and portfolio optimization." />
      <Tabs panelId="quant-panel" value={tab} onChange={setTab} tabs={[{ value: "backtest", label: "Backtesting" }, { value: "factors", label: "Factor models" }, { value: "options", label: "Options" },
        { value: "mc", label: "Monte Carlo" }, { value: "portfolio", label: "Optimization & correlation" }]} />
      <TabPanel id="quant-panel" value={tab}>{tab === "backtest" ? <BacktestTab /> : tab === "factors" ? <FactorTab /> : tab === "options" ? <OptionsTab /> : tab === "mc" ? <MonteCarloTab /> : <PortfolioTab />}</TabPanel>
      <Card title="Earnings-sentiment research tools">
        <div className="grid gap-2 md:grid-cols-3">{MORE.map(([to, label, desc]) => (
          <Link key={to} to={to} className="rounded-md border border-line-soft p-3 hover:border-accent/40"><div className="text-[12.5px] font-medium text-ink">{label}</div><div className="mt-0.5 text-[12px] text-muted">{desc}</div></Link>
        ))}</div>
      </Card>
      <Note>All results are historical and hypothetical. Past performance does not indicate future results; survivorship bias applies because tickers are chosen today.</Note>
    </div>
  );
}
