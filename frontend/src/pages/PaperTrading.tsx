import { announce } from "../lib/announce";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ChevronRight, Download, OctagonX, Pause, Play, Plus, RefreshCw, RotateCcw, Square } from "lucide-react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Badge, Button, Field, Input, PageHeader, Select, Tabs, TabPanel, Toggle, HowItWorks } from "../components/ui";
import { ChartTooltip } from "../components/charts";
import { confirmDialog } from "../components/Confirm";
import { Bar, Card, Change, DataTable, ErrorBox, LineChartSimple, Metric, Note, Unavailable, frac, money, num, tone, useAction, type Column } from "../components/fi";

// ---------------------------------------------------------------- API shapes

type State = "STOPPED" | "STARTING" | "RUNNING" | "PAUSED" | "ERROR";
interface Agent { agent_id: number; name: string; profile: "standard" | "aggressive"; state: State; emergency_stop: boolean; last_cycle_at: string | null; last_monitor_at: string | null; last_error: string | null;
  consecutive_errors: number; cycle_running: boolean; scan_interval_minutes: number;
  market: { session_date: string; time_et: string; open: boolean; trading_window: boolean; reason: string; closes_at?: string } }
interface Account { label: string; id: number; created_at: string; starting_balance: number; cash: number; positions_value: number; equity: number;
  unrealized_pl: number; realized_pl: number; fees_paid: number; total_return: number; daily_pl: number; daily_return: number; buying_power: number;
  deployable_under_limits: number; open_positions: number; priced: boolean; entries_blocked_today: boolean;
  sector_exposure: { sector: string; value: number; weight: number }[]; concentration: { largest: number | null; top3: number | null; invested: number };
  reconciliation: { ok: boolean; cash: string; expected_cash: string; realized_pl: string; expected_realized_pl: string; quantity_mismatches: Record<string, unknown> };
  agent: Agent; options_premium?: number }
interface Position { ticker: string; name: string | null; sector: string | null; quantity: number; avg_price: number; current_price: number | null;
  price_as_of: string | null; market_value: number; cost_basis: number; unrealized_pl: number; return_pct: number | null; weight: number | null;
  stop_price: number | null; take_profit_price: number | null; strategy: string | null; entry_date: string;
  asset_type?: "stock" | "option"; underlying?: string | null; option_right?: "call" | "put" | null; strike?: number | null; expiry?: string | null; contracts?: number | null }
interface Order { id: number; ticker: string; side: string; order_type: string; time_in_force: string; quantity: number; filled_quantity: number;
  limit_price: number | null; stop_price: number | null; avg_fill_price: number | null; status: string; reject_reason: string | null; strategy: string | null;
  reason: string | null; created_at: string; updated_at: string | null }
interface Trade { trade_id: number; ticker: string; company: string | null; side: string; order_type: string; quantity: number; price: number;
  reference_price: number | null; total_value: number; fees: number; slippage: number; realized_pl: number | null; strategy: string | null;
  entry_at: string | null; exit_at: string | null; executed_at: string; reasoning: string | null; order_status: string | null; market_conditions: { state?: string } }
interface Check { check: string; passed: boolean; detail?: string }
interface Decision { id: number; ts: string; ticker: string; action: string; outcome: string; strategy: string | null; signal_strength: number | null;
  price: number | null; proposed_quantity: number | null; proposed_value: number | null; indicators: Record<string, number | null>;
  ai: { valid?: boolean; verdict?: string; confidence?: number; summary?: string; error?: string; key_risks?: string[]; catalysts?: string[]; news_assessment?: string } | null;
  risk_checks: Check[]; market: { state?: string }; rationale: string | null; exit_conditions: string | null; rejection_reason: string | null }
interface LogEvent { id: number; ts: string; category: string; level: string; ticker: string | null; message: string }
interface RiskEvent { id: number; ts: string; kind: string; severity: string; ticker: string | null; message: string }
interface Stats { trades: number; win_rate?: number; avg_win?: number | null; avg_loss?: number | null; profit_factor?: number | null; expectancy?: number;
  total_pnl?: number; avg_holding_days?: number; sufficient_sample?: boolean }
interface HistStats { trades: number; win_rate?: number; expectancy?: number; profit_factor?: number | null; avg_holding_days?: number }
interface Perf { starting_balance: number; equity: number; total_return: number; since: string; equity_curve: { date: string; equity: number }[];
  drawdown_curve: { ts: string; equity: number; drawdown: number }[]; notes: string[]; max_drawdown: number; annualized_return: number | null;
  sharpe: number | null; sortino: number | null; volatility: number | null; trading: Stats & { fills: number; closed_trades: number; fills_per_week: number };
  strategies: { key: string; name: string; enabled: boolean; weight: number; open_positions: number; live: Stats;
    historical: { ts: string; trades: number; win_rate: number | null; profit_factor: number | null; expectancy: number | null; note: string;
      details: { full?: HistStats; in_sample?: HistStats; out_of_sample?: HistStats; split_date?: string | null } } | null }[];
  benchmarks: { symbol: string; label: string; total_return?: number | null; curve?: { date: string; value: number }[]; error?: string }[] }
interface Strategy { key: string; name: string; description: string; enabled: boolean; weight: number; params: Record<string, number>;
  default_params: Record<string, number>; backtestable: boolean; weight_updated_at: string | null }
interface Strategies { strategies: Strategy[]; evaluation_state: { running: boolean; started_at: string | null; finished_at: string | null; error: string | null };
  weight_policy: string }
type SettingsValue = number | boolean | string;
interface SettingsResp { settings: Record<string, SettingsValue>; fixed: Record<string, SettingsValue>; ranges: Record<string, { min: number; max: number }> }

// The API base of the agent being viewed. Set in PaperTrading's render before any child reads it; the agent's
// view is keyed by its id, so switching agents remounts every child with the new base.
let P = "/paper-trading";
const agentBase = (id: number) => (id === 1 ? "/paper-trading" : `/paper-trading/a/${id}`);
const AGENT_KEY = "fi.paperAgent";
const SIM ="Simulated paper trading. No real orders are sent and no real money is used. Fill prices are simulated from live quotes with spread, slippage and fees.";
const when = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : "—");
const pct = (v: number | null | undefined) => frac(v, 2);
const DONE: Record<string, string> = { start: "Agent started", pause: "Agent paused", resume: "Agent resumed", stop: "Agent stopped", cycle: "Cycle finished", "emergency-stop": "Emergency stop on" };
const STATE_LABEL: Record<State, string> = { RUNNING: "Running", PAUSED: "Paused", ERROR: "Error", STOPPED: "Stopped", STARTING: "Starting" };
const STATE_TONE: Record<State, "positive" | "warning" | "negative" | "muted" | "info"> = { RUNNING: "positive", PAUSED: "warning", ERROR: "negative", STOPPED: "muted", STARTING: "info" };
const STATUS_TONE: Record<string, "positive" | "negative" | "warning" | "muted" | "info"> = { FILLED: "positive", REJECTED: "negative", PENDING: "info",
  PARTIALLY_FILLED: "warning", CANCELLED: "muted", EXPIRED: "muted", submitted: "positive", rejected: "negative", hold: "muted" };

const TABS = [
  { value: "overview", label: "Overview" }, { value: "positions", label: "Open positions" }, { value: "orders", label: "Orders" },
  { value: "history", label: "Trade history" }, { value: "performance", label: "Strategy performance" }, { value: "model", label: "Quant model" },
  { value: "activity", label: "Agent activity" }, { value: "settings", label: "Settings" },
] as const;
type TabKey = (typeof TABS)[number]["value"];
interface AgentRow { id: number; name: string; profile: "standard" | "aggressive"; state: State; emergency_stop: boolean; account_id: number; equity: number;
  starting_balance: number; total_return: number; positions: number; last_cycle_at: string | null }
interface AgentsResp { agents: AgentRow[]; profiles: Record<string, string> }

/** Polls an endpoint; `v` forces an immediate refresh after an action. */
function usePoll<T>(path: string, v: number, ms = 15000) {
  const r = useApi<T>(`${path}${path.includes("?") ? "&" : "?"}v=${v}`);
  const { refetch } = r;
  useEffect(() => {
    const t = setInterval(refetch, ms);
    return () => clearInterval(t);
  }, [refetch, ms]);
  return r;
}

export default function PaperTrading() {
  const [agentId, setAgentId] = useState<number>(() => Number(localStorage.getItem(AGENT_KEY)) || 1);
  const [av, setAv] = useState(0);
  const agents = usePoll<AgentsResp>(`/paper-trading/agents`, av, 30000);
  const list = agents.data?.agents ?? [];
  const known = !agents.data || list.some((x) => x.id === agentId);
  const id = known ? agentId : 1; // a deleted or unknown agent falls back to agent #1
  P = agentBase(id);
  const [comparing, setComparing] = useState(false);
  const pick = (n: number) => { localStorage.setItem(AGENT_KEY, String(n)); setAgentId(n); setComparing(false); };
  return (
    <div className="space-y-4 animate-fade-up">
      <AgentBar agents={list} current={comparing ? null : id} onPick={pick} onCompare={() => setComparing(true)} profiles={agents.data?.profiles ?? {}}
        onCreated={(n) => { setAv((x) => x + 1); pick(n); }} />
      {comparing ? <CompareView /> : <AgentView key={id} onChange={() => setAv((x) => x + 1)} />}
    </div>
  );
}

const HOW: Record<"standard" | "aggressive", string[]> = {
  standard: [
    "On each scan the agent checks its universe during the trading window and rule-based strategies propose entries.",
    "If AI review is required, Gemini reads each candidate and can veto it; it can never approve something the rules rejected.",
    "Fixed risk limits (position size, sector exposure, total invested, daily loss) have the final say, and with the regime filter on, entries pause while the market is risk-off.",
    "Accepted trades fill at simulated prices from live quotes, with spread, slippage and fees. Each position gets a stop-loss and a take-profit.",
    "Every decision is logged under Agent activity, including the rejected candidates and why.",
  ],
  aggressive: [
    "Every scan scores the whole universe with the quant model: two gradient-boosted models on candles, price, volume, market, SEC earnings dates and XBRL fundamentals, blended into a chance the stock is higher in 5 trading days.",
    "Headline sentiment, Congress trade disclosures and 13F fund changes nudge that chance by small, capped amounts.",
    "Strong views buy calls or puts. Upcoming earnings buy a straddle when the stock usually moves more than the options price in. After an earnings beat with a strong reaction it buys the stock (post-earnings drift); after a miss, a put.",
    "Long options only, so a trade can lose its whole premium but never more. Fills use the real quoted ask to buy and bid to sell, plus commission. Fixed limits on premium at risk, position size, cash buffer and daily loss have the final say.",
    "Directional trades only run while the model passes walk-forward validation (Quant model tab). Every decision, including the rejected ones, is in the activity log.",
  ],
};

function AgentView({ onChange }: { onChange: () => void }) {
  const { tab: raw } = useParams();
  const navigate = useNavigate();
  const [v, setV] = useState(0);
  const bump = () => { setV((x) => x + 1); onChange(); };
  const account = usePoll<Account>(`${P}/account`, v);
  const a = account.data;
  const aggressive = a?.agent.profile === "aggressive";
  const tabs = TABS.filter((t) => t.value !== "model" || aggressive);
  const tab: TabKey = tabs.some((t) => t.value === raw) ? (raw as TabKey) : "overview";
  return (
    <>
      <PageHeader title={a ? a.agent.name : "Paper trading agent"}
        description={aggressive
          ? `Options, earnings and post-earnings-drift trades driven by the quant model, with fixed risk limits on top. It trades a ${money(a.starting_balance)} virtual account; every decision, fill and rejection is recorded.`
          : `Rule-based strategies propose trades, an AI reviewer can veto them, and fixed risk limits have the final say. It trades a ${a ? money(a.starting_balance) : "$100,000"} virtual account, and every decision, fill and rejection is recorded.`}
        actions={a && <StateBadge agent={a.agent} />} />
      <p className="border-l-2 border-warn pl-3 text-[13px] text-warn">{aggressive ? `${SIM} Option fills use the real quoted bid and ask.` : SIM}</p>
      <HowItWorks steps={HOW[aggressive ? "aggressive" : "standard"]} />
      <ErrorBox message={account.error} />
      {a && <Controls a={a} onDone={bump} />}
      <div className="overflow-x-auto [mask-image:linear-gradient(to_right,black_85%,transparent)] md:[mask-image:none]"><Tabs panelId="paper-panel" tabs={tabs} value={tab} onChange={(t) => navigate(t === "overview" ? "/paper" : `/paper/${t}`)} /></div>
      <TabPanel id="paper-panel" value={tab}>
      {tab === "overview" && a && <Overview a={a} v={v} />}
      {tab === "positions" && <Positions v={v} />}
      {tab === "orders" && <Orders v={v} />}
      {tab === "history" && <History v={v} />}
      {tab === "performance" && <Performance v={v} onDone={bump} aggressive={aggressive} />}
      {tab === "model" && aggressive && <QuantModel v={v} />}
      {tab === "activity" && <Activity v={v} />}
      {tab === "settings" && <SettingsTab onDone={bump} a={a} />}
      </TabPanel>
    </>
  );
}

// ---------------------------------------------------------------- agents

function AgentBar({ agents, current, onPick, onCompare, profiles, onCreated }: { agents: AgentRow[]; current: number | null; onPick: (id: number) => void;
  onCompare: () => void; profiles: Record<string, string>; onCreated: (id: number) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <nav aria-label="Paper agents" className="flex flex-wrap items-center gap-2">
      {agents.map((x) => (
        <button key={x.id} type="button" onClick={() => onPick(x.id)} aria-current={x.id === current ? "page" : undefined}
          className={cn("flex min-h-9 items-center gap-2 rounded-lg border px-3 py-1.5 text-left text-[13px] transition-colors",
            x.id === current ? "border-accent/60 bg-accent/10 text-ink" : "border-line text-muted hover:border-line-strong hover:text-ink")}>
          <span className={cn("size-2 rounded-full", x.state === "RUNNING" ? "bg-pos" : x.state === "PAUSED" ? "bg-warn" : x.state === "ERROR" ? "bg-neg" : "bg-faint")}
            aria-label={STATE_LABEL[x.state]} role="img" />
          <span className="font-medium">{x.name}</span>
          {x.profile === "aggressive" && <Badge tone="warning">Aggressive</Badge>}
          <span className={cn("num text-[12px]", tone(x.total_return))}>{pct(x.total_return)}</span>
        </button>
      ))}
      {agents.length > 1 && <button type="button" onClick={onCompare} aria-current={current === null ? "page" : undefined}
        className={cn("min-h-9 rounded-lg border px-3 py-1.5 text-[13px] transition-colors",
          current === null ? "border-accent/60 bg-accent/10 text-ink" : "border-line text-muted hover:border-line-strong hover:text-ink")}>Compare</button>}
      <Button size="sm" variant="ghost" onClick={() => setOpen(true)}><Plus size={12} /> New agent</Button>
      {open && <NewAgentDialog profiles={profiles} onClose={() => setOpen(false)} onCreated={(n) => { setOpen(false); onCreated(n); }} />}
    </nav>
  );
}

function NewAgentDialog({ profiles, onClose, onCreated }: { profiles: Record<string, string>; onClose: () => void; onCreated: (id: number) => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState("Aggressive options agent");
  const [profile, setProfile] = useState<"aggressive" | "standard">("aggressive");
  const [balance, setBalance] = useState("100000");
  const { busy, error, run } = useAction();
  useEffect(() => { ref.current?.showModal(); }, []);
  const create = () => void run(async () => {
    const r = await api.post<{ id: number }>("/paper-trading/agents", { name, profile, starting_balance: Number(balance) });
    announce(`Agent ${name} created`);
    onCreated(r.id);
  });
  return (
    <dialog ref={ref} onClose={onClose} aria-labelledby="new-agent-title"
      className="m-auto w-[min(520px,calc(100vw-2rem))] rounded-xl border border-line bg-raised p-0 text-ink shadow-2xl backdrop:bg-black/70">
      <form method="dialog" className="space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); create(); }}>
        <h2 id="new-agent-title" className="text-[16px] font-semibold">New paper agent</h2>
        <p className="text-[13px] text-muted">Each agent has its own virtual account, settings, controls and history. It starts stopped. Virtual money only: nothing reaches a broker.</p>
        <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required autoFocus /></Field>
        <fieldset className="space-y-2">
          <legend className="mb-1 text-[12.5px] font-medium text-muted">Type</legend>
          {(["aggressive", "standard"] as const).map((k) => (
            <label key={k} className={cn("flex cursor-pointer gap-3 rounded-lg border p-3 text-[13px]", profile === k ? "border-accent/60 bg-accent/5" : "border-line")}>
              <input type="radio" name="profile" value={k} checked={profile === k} onChange={() => setProfile(k)} className="mt-0.5 accent-[var(--color-accent)]" />
              <span><span className="font-medium text-ink">{k === "aggressive" ? "Aggressive" : "Standard"}</span>
                <span className="block text-muted">{(profiles[k] ?? "").split(": ").slice(1).join(": ")}</span>
                {k === "aggressive" && <span className="mt-1 block text-[12px] text-warn">High risk by design: option premiums can go to zero, and the limits allow far larger bets than the standard agent.</span>}</span>
            </label>
          ))}
        </fieldset>
        <Field label="Starting balance (virtual $)" hint="Between $1,000 and $10,000,000."><Input inputMode="decimal" value={balance} onChange={(e) => setBalance(e.target.value)} /></Field>
        <ErrorBox message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={() => ref.current?.close()}>Cancel</Button>
          <Button type="submit" variant="primary" loading={busy} disabled={!name.trim()}>Create agent</Button>
        </div>
      </form>
    </dialog>
  );
}

function StateBadge({ agent }: { agent: Agent }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Badge tone={STATE_TONE[agent.state]} dot>{STATE_LABEL[agent.state]}</Badge>
      {agent.emergency_stop && <Badge tone="negative">Emergency stop on</Badge>}
      <Badge tone={agent.market.trading_window ? "positive" : "muted"}>{agent.market.trading_window ? "Trading window open" : `Market: ${agent.market.reason}`}</Badge>
    </div>
  );
}

// One relative format for the status line; exact time in the tooltip.
const ago = (iso: string | null) => {
  if (!iso) return "never";
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
};

function Controls({ a, onDone }: { a: Account; onDone: () => void }) {
  const { busy, error, run } = useAction();
  const s = a.agent.state;
  const act = async (path: string, ask?: Parameters<typeof confirmDialog>[0]) => {
    if (ask && !(await confirmDialog(ask))) return;
    void run(async () => { await api.post(`${P}/${path}`); announce(DONE[path] ?? "Done"); onDone(); });
  };
  const halted = a.agent.emergency_stop;
  // Only the actions that make sense in the current state are shown.
  return (
    <Card bodyClass="p-3">
      <div className="flex flex-wrap items-center gap-2">
        {s === "STOPPED" && <Button size="sm" variant="primary" loading={busy} onClick={() => act("start")}><Play size={12} /> Start</Button>}
        {(s === "PAUSED" || s === "ERROR") && <Button size="sm" variant="primary" loading={busy} disabled={halted} title={halted ? "Clear the emergency stop by stopping and starting again" : undefined} onClick={() => act("resume")}><Play size={12} /> Resume</Button>}
        {s === "RUNNING" && <Button size="sm" loading={busy} onClick={() => act("pause")}><Pause size={12} /> Pause</Button>}
        {(s === "RUNNING" || s === "PAUSED") && <Button size="sm" loading={busy} disabled={a.agent.cycle_running} onClick={() => act("cycle")}><RefreshCw size={12} /> Run cycle now</Button>}
        {s !== "STOPPED" && <Button size="sm" variant="ghost" loading={busy} onClick={() => void act("stop", { title: "Stop the agent?", message: "The agent stops scanning and trading until you start it again.", confirmLabel: "Stop agent",
            details: ["Pending buy orders are cancelled.", "Open positions are kept.", "Their stop-loss and take-profit orders stay on file but are not acted on while stopped."] })}><Square size={12} /> Stop</Button>}
        <span className="text-[12px] text-faint sm:ml-2">
          {a.agent.cycle_running ? "Cycle running. " : ""}<span title={a.agent.last_cycle_at ? new Date(a.agent.last_cycle_at).toLocaleString() : undefined}>Last cycle {ago(a.agent.last_cycle_at)}</span> · scans every {a.agent.scan_interval_minutes} min · market time {a.agent.market.time_et.slice(11)} ET
        </span>
        <Button size="sm" variant="danger" className="ml-auto" loading={busy} disabled={halted} title={halted ? "Already halted" : undefined}
          onClick={() => void act("emergency-stop", { title: "Emergency stop?", message: "Halts all agent activity immediately.", confirmLabel: "Emergency stop", danger: true,
            details: ["Every open order is cancelled, including stop-losses and take-profits.", "Open positions are kept, now without protective orders.",
              "Nothing is submitted until you stop and start the agent again.", "This is simulated paper trading: no real orders exist."] })}>
          <OctagonX size={12} /> {halted ? "Halted" : "Emergency stop"}</Button>
      </div>
      <div className="mt-2 space-y-1"><ErrorBox message={error} /><ErrorBox message={a.agent.last_error && `Last error: ${a.agent.last_error}`} /></div>
      {a.entries_blocked_today && <p className="mt-2 text-[12px] text-neg">Daily loss limit reached: no new entries until the next session. Exits and stops continue.</p>}
      {a.agent.state === "PAUSED" && <p className="mt-2 text-[12px] text-muted">Paused: no new positions. Stop-losses, take-profits and exit reviews continue.</p>}
    </Card>
  );
}

// ---------------------------------------------------------------- overview

function Overview({ a, v }: { a: Account; v: number }) {
  const decisions = usePoll<{ decisions: Decision[] }>(`${P}/decisions?limit=8`, v);
  const risk = usePoll<{ events: RiskEvent[] }>(`${P}/risk-events?limit=6`, v, 60000);
  const perf = usePoll<Perf>(`${P}/performance`, v, 60000);
  return (
    <>
      <section className="panel grid overflow-hidden lg:grid-cols-[minmax(0,1fr)_minmax(0,520px)]">
        <div className="p-5">
          <h2 className="text-[14px] font-semibold text-ink">Account equity</h2>
          <div className="animate-figure mt-1 flex flex-wrap items-baseline gap-x-4">
            <span className="figure text-[52px] leading-none text-ink md:text-[64px]">{money(a.equity)}</span>
            <span className={cn("figure text-[26px] leading-none", tone(a.total_return))}>{frac(a.total_return, 2, true)}</span>
          </div>
          <p className="mt-2 text-[13px] text-muted">
            Since the account opened with {money(a.starting_balance, 0)}. Today <span className={cn("num font-medium", tone(a.daily_pl))}>{money(a.daily_pl)}</span> (<Change value={a.daily_return} />).
          </p>
        </div>
        <dl className="grid grid-cols-2 gap-x-6 border-t border-line-soft bg-surface/60 px-5 py-3 lg:border-l lg:border-t-0">
          {([
            ["Cash", money(a.cash), null],
            ["Positions", money(a.positions_value), `${a.open_positions} open`],
            ["Unrealized P/L", money(a.unrealized_pl), a.unrealized_pl],
            ["Realized P/L", money(a.realized_pl), a.realized_pl],
            ["Fees paid", money(a.fees_paid), null],
            ["Can still invest", money(a.deployable_under_limits), `${pct(a.concentration.invested)} invested; the rest is held back by the max-invested limit`],
          ] as [string, string, number | string | null][]).map(([label, value, extra]) => (
            <div key={label} className="flex items-baseline justify-between gap-3 border-b border-line-soft py-2">
              <dt className="text-[13px] text-muted">{label}</dt>
              <dd className={cn("num text-right text-[14px] font-medium", typeof extra === "number" ? tone(extra) : "text-ink")}>
                {value}{typeof extra === "string" && <span className="block text-[12px] font-normal text-faint">{extra}</span>}
              </dd>
            </div>
          ))}
        </dl>
      </section>
      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Equity vs benchmarks" subtitle={`Since ${when(a.created_at)}, benchmarks scaled to the same starting balance`} className="xl:col-span-2">
          {perf.data ? <EquityChart p={perf.data} /> : <Unavailable>Loading…</Unavailable>}
        </Card>
        <Card title="Allocation" subtitle={a.open_positions ? `Largest position ${pct(a.concentration.largest)} of equity, top three ${pct(a.concentration.top3)}` : "No open positions"}
          footer={a.reconciliation.ok ? "Accounting reconciled: cash and realized P/L match the trade ledger." : undefined}>
          {!a.reconciliation.ok && <ErrorBox message={`Reconciliation mismatch: cash ${a.reconciliation.cash} vs ledger ${a.reconciliation.expected_cash}`} />}
          {!a.priced && <p className="mb-2 text-[12px] text-warn">Some positions have no live price yet; values use the entry price.</p>}
          {a.sector_exposure.length ? a.sector_exposure.map((s) => (
            <div key={s.sector} className="mb-2 text-[12px]">
              <div className="flex justify-between"><span className="text-ink">{s.sector}</span><span className="num text-muted">{money(s.value, 0)} · {pct(s.weight)}</span></div>
              <Bar value={s.weight} max={0.25} />
            </div>
          )) : <Unavailable>No open positions. Cash {money(a.cash)}.</Unavailable>}
        </Card>
      </div>
      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Latest decisions" subtitle="Every candidate, including the ones rejected and why" className="xl:col-span-2" bodyClass="p-0">
          <DecisionList rows={decisions.data?.decisions ?? []} />
        </Card>
        <Card title="Risk events" bodyClass="p-0"><RiskList rows={risk.data?.events ?? []} /></Card>
      </div>
    </>
  );
}

function EquityChart({ p }: { p: Perf }) {
  const up = p.equity >= p.starting_balance;
  const rows = useMemo(() => {
    const map = new Map<string, Record<string, number | string>>();
    for (const e of p.equity_curve) map.set(e.date, { date: e.date, equity: e.equity });
    for (const b of p.benchmarks) for (const c of b.curve ?? []) { const r = map.get(c.date); if (r) r[b.symbol] = c.value; }
    return [...map.values()];
  }, [p]);
  // A comparison over a handful of days reads as a trend that isn't there.
  if (rows.length < 5) return <Unavailable>Not enough history yet: the comparison appears after five trading days ({rows.length} so far). Equity now {money(p.equity)}.</Unavailable>;
  const greys = ["#9BA0A6", "#6E7378", "#C4C8CC", "#555A5F"];
  return <LineChartSimple data={rows} yFormat={(x) => money(x, 0)} series={[{ key: "equity", name: "Paper account", color: up ? "#00C805" : "#FF5000", width: 2.4 },
    ...p.benchmarks.filter((b) => b.curve?.length).map((b, i) => ({ key: b.symbol, name: b.label, dashed: true, color: greys[i % greys.length], width: 1.2 }))]} />;
}

function DecisionList({ rows }: { rows: Decision[] }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!rows.length) return <div className="p-4"><Unavailable>No decisions yet. The agent records one for every candidate it evaluates.</Unavailable></div>;
  return (
    <div>
      {rows.map((d) => (
        <div key={d.id} className="border-b border-line-soft px-4 py-2 last:border-0">
          <button type="button" className="flex w-full flex-wrap items-center gap-2 text-left text-[12px]" onClick={() => setOpen(open === d.id ? null : d.id)}>
            <Badge tone={d.action === "BUY" ? "accent" : d.action === "SELL" ? "warning" : "muted"}>{d.action}</Badge>
            <b className="text-ink">{d.ticker}</b>
            <Badge tone={STATUS_TONE[d.outcome] ?? "muted"}>{d.outcome}</Badge>
            <span className="text-muted">{d.strategy}</span>
            <span className="min-w-0 flex-1 truncate text-faint">{d.rejection_reason ?? d.rationale}</span>
            <span className="text-[12px] text-faint">{when(d.ts)}</span>
          </button>
          {open === d.id && <DecisionDetail d={d} />}
        </div>
      ))}
    </div>
  );
}

function DecisionDetail({ d }: { d: Decision }) {
  const ind = d.indicators ?? {};
  return (
    <div className="mt-2 grid gap-3 rounded-md bg-white/[0.025] p-3 text-[12px] md:grid-cols-2">
      <div className="space-y-1.5">
        <p className="text-ink">{d.rationale}</p>
        {d.rejection_reason && <p className="text-neg">Rejected: {d.rejection_reason}</p>}
        {d.exit_conditions && <p className="text-muted">Exit plan: {d.exit_conditions}</p>}
        <p className="text-faint">Price {money(d.price)} · proposed {num(d.proposed_quantity, 0)} shares ({money(d.proposed_value)}) · signal {num(d.signal_strength)} · regime {d.market?.state ?? "—"}</p>
        <p className="text-faint">{["rsi14", "sma50", "sma200", "atr14", "ret63", "rs63"].filter((k) => ind[k] != null).map((k) => `${k} ${num(ind[k] as number)}`).join(" · ")}</p>
        {d.ai && (d.ai.valid ? (
          <div className="rounded border border-line-soft p-2">
            <div className="label mb-1">AI review (advisory, can only veto) · {d.ai.verdict} · confidence {pct(d.ai.confidence)}</div>
            <p className="text-muted">{d.ai.summary}</p>
            {d.ai.news_assessment && <p className="mt-1 text-faint">News: {d.ai.news_assessment}</p>}
            {!!d.ai.key_risks?.length && <p className="mt-1 text-faint">Risks: {d.ai.key_risks.join("; ")}</p>}
          </div>
        ) : <p className="text-warn">AI review unavailable: {d.ai.error}</p>)}
      </div>
      <div>
        <div className="label mb-1">Risk checks</div>
        {(d.risk_checks ?? []).map((c) => (
          <div key={c.check} className="flex gap-2 py-0.5">
            <span className={c.passed ? "text-pos" : "text-neg"}>{c.passed ? "✓" : "✗"}</span>
            <span className="text-muted">{c.check.replace(/_/g, " ")}</span>
            {c.detail && <span className="text-faint">{c.detail}</span>}
          </div>
        ))}
      </div>
    </div>
  );
}

function RiskList({ rows }: { rows: RiskEvent[] }) {
  if (!rows.length) return <div className="p-4"><Unavailable>No risk events.</Unavailable></div>;
  return <div>{rows.map((r) => (
    <div key={r.id} className="border-b border-line-soft px-4 py-2 text-[12px] last:border-0">
      <div className="flex items-center gap-2"><Badge tone={r.severity === "critical" ? "negative" : r.severity === "warning" ? "warning" : "muted"}>{r.kind.replace(/_/g, " ")}</Badge>
        {r.ticker && <b className="text-ink">{r.ticker}</b>}<span className="ml-auto text-[12px] text-faint">{when(r.ts)}</span></div>
      <p className="mt-1 text-muted">{r.message}</p>
    </div>
  ))}</div>;
}

// ---------------------------------------------------------------- positions and orders

function Positions({ v }: { v: number }) {
  const r = usePoll<{ positions: Position[] }>(`${P}/positions`, v);
  const cols: Column<Position>[] = [
    { key: "ticker", label: "Ticker", render: (p) => p.asset_type === "option"
      ? <span title={p.ticker}><b className="text-ink">{p.underlying} {num(p.strike ?? 0, (p.strike ?? 0) % 1 ? 2 : 0)}{p.option_right === "call" ? "C" : "P"}</b> <span className="text-faint">exp {p.expiry}</span></span>
      : <span><b className="text-ink">{p.ticker}</b> <span className="text-faint">{p.name}</span></span> },
    { key: "sector", label: "Sector", hidden: true },
    { key: "quantity", label: "Qty", align: "right", render: (p) => p.asset_type === "option" ? `${num(p.contracts ?? p.quantity / 100, 0)} contr.` : num(p.quantity, p.quantity % 1 ? 4 : 0) },
    { key: "avg_price", label: "Avg cost", align: "right", render: (p) => money(p.avg_price) },
    { key: "current_price", label: "Price", align: "right", render: (p) => <span title={`as of ${when(p.price_as_of)}`}>{money(p.current_price)}</span> },
    { key: "market_value", label: "Value", align: "right", render: (p) => money(p.market_value) },
    { key: "unrealized_pl", label: "Unrealized", align: "right", render: (p) => <span className={tone(p.unrealized_pl)}>{money(p.unrealized_pl)}</span> },
    { key: "return_pct", label: "Return", align: "right", render: (p) => <Change value={p.return_pct} /> },
    { key: "weight", label: "Weight", align: "right", render: (p) => pct(p.weight) },
    { key: "stop_price", label: "Stop", align: "right", render: (p) => money(p.stop_price) },
    { key: "take_profit_price", label: "Target", align: "right", render: (p) => money(p.take_profit_price) },
    { key: "strategy", label: "Strategy" },
    { key: "entry_date", label: "Opened", render: (p) => when(p.entry_date) },
  ];
  return (
    <Card title="Open positions" bodyClass="p-0" footer="Values use the latest live quote. Stops and targets are simulated GTC orders checked about every minute while the market is open. Option prices are per share; one contract is 100 shares.">
      <ErrorBox message={r.error} />
      <DataTable rows={r.data?.positions ?? []} columns={cols} rowKey={(p) => p.ticker} storageKey="paper.positions" searchText={(p) => `${p.ticker} ${p.name} ${p.strategy}`}
        empty="No open positions" />
    </Card>
  );
}

function Orders({ v }: { v: number }) {
  const [status, setStatus] = useState("open");
  const r = usePoll<{ orders: Order[] }>(`${P}/orders?status=${status === "all" ? "" : status}&limit=500`, v);
  const cols: Column<Order>[] = [
    { key: "created_at", label: "Created", render: (o) => when(o.created_at) },
    { key: "ticker", label: "Ticker", render: (o) => <b className="text-ink">{o.ticker}</b> },
    { key: "side", label: "Side", render: (o) => <span className={o.side === "BUY" ? "text-pos" : "text-neg"}>{o.side}</span> },
    { key: "order_type", label: "Type", render: (o) => `${o.order_type.replace("_", "-")} · ${o.time_in_force}` },
    { key: "quantity", label: "Qty", align: "right", render: (o) => `${num(o.filled_quantity, 0)} / ${num(o.quantity, 0)}` },
    { key: "limit_price", label: "Limit / stop", align: "right", render: (o) => money(o.limit_price ?? o.stop_price) },
    { key: "avg_fill_price", label: "Avg fill", align: "right", render: (o) => money(o.avg_fill_price) },
    { key: "status", label: "Status", render: (o) => <Badge tone={STATUS_TONE[o.status] ?? "muted"}>{o.status}</Badge> },
    { key: "reason", label: "Reason", render: (o) => <span className="block max-w-[360px] truncate text-muted" title={o.reject_reason ?? o.reason ?? ""}>{o.reject_reason ?? o.reason}</span> },
    { key: "strategy", label: "Strategy", hidden: true },
  ];
  return (
    <Card title="Orders" bodyClass="p-0" footer="Lifecycle: PENDING → PARTIALLY_FILLED → FILLED, or REJECTED / CANCELLED / EXPIRED. Day orders expire at the close.">
      <ErrorBox message={r.error} />
      <DataTable rows={r.data?.orders ?? []} columns={cols} rowKey={(o) => o.id} storageKey="paper.orders" searchText={(o) => `${o.ticker} ${o.strategy} ${o.status}`}
        toolbar={<Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Order status" className="!w-44 !py-1 text-[12px]">
          {["open", "all", "FILLED", "PARTIALLY_FILLED", "REJECTED", "CANCELLED", "EXPIRED"].map((s) => <option key={s} value={s}>{s === "open" ? "Open orders" : s === "all" ? "All orders" : s}</option>)}
        </Select>} empty="No orders" />
    </Card>
  );
}

// ---------------------------------------------------------------- history

function History({ v }: { v: number }) {
  const [f, setF] = useState({ ticker: "", side: "", strategy: "", start: "", end: "", result: "", status: "" });
  const qs = new URLSearchParams(Object.entries(f).filter(([, x]) => x)).toString();
  const r = usePoll<{ trades: Trade[] }>(`${P}/trades?${qs}&limit=2000`, v, 60000);
  const [dq, setDq] = useState({ outcome: "", action: "" });
  const dqs = new URLSearchParams(Object.entries({ ...dq, ticker: f.ticker, strategy: f.strategy }).filter(([, x]) => x)).toString();
  const decisions = usePoll<{ decisions: Decision[] }>(`${P}/decisions?${dqs}&limit=100`, v, 60000);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: k === "ticker" ? e.target.value.toUpperCase() : e.target.value });
  const cols: Column<Trade>[] = [
    { key: "executed_at", label: "Time", render: (t) => when(t.executed_at) },
    { key: "ticker", label: "Ticker", render: (t) => <span><b className="text-ink">{t.ticker}</b> <span className="text-faint">{t.company}</span></span> },
    { key: "side", label: "Side", render: (t) => <span className={t.side === "BUY" ? "text-pos" : "text-neg"}>{t.side}</span> },
    { key: "order_type", label: "Order" },
    { key: "quantity", label: "Qty", align: "right", render: (t) => num(t.quantity, t.quantity % 1 ? 4 : 0) },
    { key: "price", label: "Fill (simulated)", align: "right", render: (t) => <span title={`quote ${money(t.reference_price)}`}>{money(t.price)}</span> },
    { key: "total_value", label: "Value", align: "right", render: (t) => money(t.total_value) },
    { key: "fees", label: "Fees", align: "right", render: (t) => money(t.fees) },
    { key: "slippage", label: "Slippage", align: "right", render: (t) => money(t.slippage) },
    { key: "realized_pl", label: "Realized P/L", align: "right", render: (t) => t.side === "SELL" ? <span className={tone(t.realized_pl)}>{money(t.realized_pl)}</span> : "—" },
    { key: "strategy", label: "Strategy" },
    { key: "regime", label: "Regime", value: (t) => t.market_conditions?.state, render: (t) => t.market_conditions?.state ?? "—", hidden: true },
    { key: "order_status", label: "Order status", hidden: true },
    { key: "reasoning", label: "Reasoning", render: (t) => <span className="block max-w-[380px] truncate text-muted" title={t.reasoning ?? ""}>{t.reasoning}</span> },
  ];
  return (
    <>
      <Card title="Filters">
        <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-7">
          <Input placeholder="Ticker" value={f.ticker} onChange={set("ticker")} aria-label="Ticker" />
          <Select value={f.side} onChange={set("side")} aria-label="Side"><option value="">Buy and sell</option><option value="BUY">Buy</option><option value="SELL">Sell</option></Select>
          <Select value={f.strategy} onChange={set("strategy")} aria-label="Strategy"><option value="">All strategies</option>
            {["ma_crossover", "momentum", "mean_reversion", "relative_strength", "earnings_momentum", "ai_multifactor"].map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}</Select>
          <Input type="date" value={f.start} onChange={set("start")} aria-label="From date" />
          <Input type="date" value={f.end} onChange={set("end")} aria-label="To date" />
          <Select value={f.result} onChange={set("result")} aria-label="Result"><option value="">Profit and loss</option><option value="profit">Profitable sells</option><option value="loss">Losing sells</option></Select>
          <Select value={f.status} onChange={set("status")} aria-label="Fill status"><option value="">Any fill</option><option value="FILLED">Complete fill</option><option value="PARTIALLY_FILLED">Partial fill</option></Select>
        </div>
      </Card>
      <Card title="Executed trades" subtitle="One row per simulated fill. Records are permanent and are kept when the account is reset." bodyClass="p-0"
        action={<a className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-1 text-[12px] text-muted hover:text-ink" href={`/api${P}/trades?${qs}&limit=20000&format=csv`}><Download size={12} /> CSV</a>}>
        <ErrorBox message={r.error} />
        <DataTable rows={r.data?.trades ?? []} columns={cols} rowKey={(t) => t.trade_id} storageKey="paper.trades" searchText={(t) => `${t.ticker} ${t.company} ${t.reasoning}`}
          empty="No trades match" maxHeight={520} />
      </Card>
      <Card title="Decisions" subtitle="Every evaluated candidate, including rejected ones, with indicators, AI review and risk checks" bodyClass="p-0"
        action={<div className="flex gap-2">
          <Select value={dq.action} onChange={(e) => setDq({ ...dq, action: e.target.value })} aria-label="Decision action" className="!w-28 !py-1 text-[12px]"><option value="">Any action</option><option>BUY</option><option>SELL</option><option>HOLD</option></Select>
          <Select value={dq.outcome} onChange={(e) => setDq({ ...dq, outcome: e.target.value })} aria-label="Decision outcome" className="!w-32 !py-1 text-[12px]"><option value="">Any outcome</option><option value="submitted">Submitted</option><option value="rejected">Rejected</option><option value="hold">Hold</option></Select>
        </div>}>
        <DecisionList rows={decisions.data?.decisions ?? []} />
      </Card>
    </>
  );
}

// ---------------------------------------------------------------- performance

function Performance({ v, onDone, aggressive }: { v: number; onDone: () => void; aggressive?: boolean }) {
  const r = usePoll<Perf>(`${P}/performance`, v, 60000);
  const s = usePoll<Strategies>(`${P}/strategies`, v, 10000);
  const { busy, error, run } = useAction();
  const p = r.data;
  const ev = s.data?.evaluation_state;
  return (
    <>
      <ErrorBox message={r.error ?? error} />
      {p && <>
        <div className="grid grid-cols-2 gap-4 panel p-4 md:grid-cols-4 xl:grid-cols-6">
          <Metric label="Total return" value={<Change value={p.total_return} />} sub={money(p.equity)} />
          <Metric label="Annualized" value={p.annualized_return == null ? "—" : <Change value={p.annualized_return} />} sub="after 1 year" />
          <Metric label="Sharpe" value={num(p.sharpe)} sub={`Sortino ${num(p.sortino)}`} />
          <Metric label="Max drawdown" value={<span className="text-neg">{pct(p.max_drawdown)}</span>} sub={`Volatility ${pct(p.volatility)}`} />
          <Metric label="Win rate" value={pct(p.trading.win_rate)} sub={`${p.trading.closed_trades} closed trades`} />
          <Metric label="Profit factor" value={num(p.trading.profit_factor)} sub={`${num(p.trading.fills_per_week, 1)} fills / week`} />
          <Metric label="Average win" value={money(p.trading.avg_win)} />
          <Metric label="Average loss" value={money(p.trading.avg_loss)} />
          <Metric label="Avg holding" value={p.trading.avg_holding_days == null ? "—" : `${num(p.trading.avg_holding_days, 1)} d`} />
          <Metric label="Total fills" value={String(p.trading.fills)} />
          {p.benchmarks.map((b) => <Metric key={b.symbol} label={b.label} value={b.error ? "—" : <Change value={b.total_return} />} sub="same period" />)}
        </div>
        {p.notes.length > 0 && <div className="space-y-1">{p.notes.map((n) => <Note key={n}>{n}</Note>)}</div>}
        <div className="grid gap-4 xl:grid-cols-2">
          <Card title="Equity vs benchmarks"><EquityChart p={p} /></Card>
          <Card title="Drawdown">{p.drawdown_curve.length > 1 ? <Drawdown rows={p.drawdown_curve} /> : <Unavailable>Not enough history yet.</Unavailable>}</Card>
        </div>
        {aggressive ? <PlayTable p={p} /> : <Card title="By strategy" bodyClass="p-0" subtitle="Live = this paper account. Historical = rule-only simulation on past daily bars (no AI review)"
          footer={s.data?.weight_policy}>
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line text-left text-[12px] text-muted">
                {["Strategy", "Weight", "Open", "Live trades", "Live win rate", "Live P/L", "Live PF", "Hist. trades", "Hist. win rate", "Hist. expectancy", "In-sample exp.", "Out-of-sample exp."].map((h) =>
                  <th key={h} className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}</tr></thead>
              <tbody>{p.strategies.map((x) => {
                const d = x.historical?.details;
                return (
                  <tr key={x.key} className="border-b border-line-soft last:border-0">
                    <td className="px-3 py-1.5"><span className={x.enabled ? "text-ink" : "text-faint line-through"}>{x.name}</span></td>
                    <td className="num px-3">{num(x.weight)}</td>
                    <td className="num px-3">{x.open_positions}</td>
                    <td className="num px-3">{x.live.trades}{x.live.trades > 0 && !x.live.sufficient_sample && <span className="text-warn" title="Fewer than 30 trades: not statistically meaningful"> *</span>}</td>
                    <td className="num px-3">{pct(x.live.win_rate)}</td>
                    <td className={cn("num px-3", tone(x.live.total_pnl))}>{money(x.live.total_pnl)}</td>
                    <td className="num px-3">{num(x.live.profit_factor)}</td>
                    <td className="num px-3">{x.historical ? x.historical.trades : "—"}</td>
                    <td className="num px-3">{pct(x.historical?.win_rate)}</td>
                    <td className="num px-3"><Change value={x.historical?.expectancy} /></td>
                    <td className="num px-3"><Change value={d?.in_sample?.expectancy} /></td>
                    <td className="num px-3"><Change value={d?.out_of_sample?.expectancy} /></td>
                  </tr>
                );
              })}</tbody>
            </table>
          </div>
        </Card>}
      </>}
      {!aggressive && <Card title="Historical evaluation" subtitle="Walk-forward test of the rule-based strategies on 5 years of daily bars for up to 60 universe tickers. Takes a minute and uses many price requests."
        action={<Button size="sm" loading={busy || ev?.running} onClick={() => void run(async () => { await api.post(`${P}/strategies/evaluate`); onDone(); })}>Run evaluation</Button>}
        footer="Entry at the next close after a signal; stops and targets on daily highs and lows (stop assumed first when both are hit). Today's tickers are used, so results carry survivorship bias. Earnings-momentum and AI multi-factor need data that is not available historically and are not simulated. Past results do not predict future returns.">
        <p className="text-[12px] text-muted">{ev?.running ? `Running since ${when(ev.started_at)}…` : ev?.finished_at ? `Last finished ${when(ev.finished_at)}` : "Not run yet in this session."}</p>
        <ErrorBox message={ev?.error} />
      </Card>}
    </>
  );
}

function PlayTable({ p }: { p: Perf }) {
  return (
    <Card title="By play" bodyClass="p-0" subtitle="Live results of this paper account for each kind of trade. Fewer than 30 trades is not a meaningful sample.">
      <div className="overflow-x-auto">
        <table className="w-full text-[12px]">
          <thead><tr className="border-b border-line text-left text-[12px] text-muted">
            {["Play", "Open", "Closed trades", "Win rate", "P/L", "Profit factor"].map((h) => <th key={h} className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}</tr></thead>
          <tbody>{p.strategies.map((x) => (
            <tr key={x.key} className="border-b border-line-soft last:border-0">
              <td className="px-3 py-1.5 text-ink">{x.name}</td>
              <td className="num px-3">{x.open_positions}</td>
              <td className="num px-3">{x.live.trades}{x.live.trades > 0 && !x.live.sufficient_sample && <span className="text-warn" title="Fewer than 30 trades"> *</span>}</td>
              <td className="num px-3">{pct(x.live.win_rate)}</td>
              <td className={cn("num px-3", tone(x.live.total_pnl))}>{money(x.live.total_pnl)}</td>
              <td className="num px-3">{num(x.live.profit_factor)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </Card>
  );
}

function Drawdown({ rows }: { rows: { ts: string; drawdown: number }[] }) {
  const data = rows.map((r) => ({ ts: r.ts.slice(0, 16).replace("T", " "), dd: r.drawdown }));
  return (
    <div style={{ height: 260 }}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 6, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid stroke="#1A1C1F" strokeDasharray="3 4" vertical={false} />
          <XAxis dataKey="ts" tick={{ fill: "#9BA0A6", fontSize: 11 }} axisLine={false} tickLine={false} minTickGap={50} />
          <YAxis tick={{ fill: "#9BA0A6", fontSize: 11 }} axisLine={false} tickLine={false} width={56} tickFormatter={(x) => frac(Number(x), 1)} />
          <Tooltip content={<ChartTooltip formatter={(x: number) => frac(Number(x), 2)} />} />
          <Area dataKey="dd" name="Drawdown" stroke="#FF5000" fill="#FF5000" fillOpacity={0.15} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

// ---------------------------------------------------------------- activity

function Activity({ v }: { v: number }) {
  const [cat, setCat] = useState("");
  const r = usePoll<{ events: LogEvent[]; categories: string[] }>(`${P}/activity?limit=500${cat ? `&category=${cat}` : ""}`, v, 10000);
  const risk = usePoll<{ events: RiskEvent[] }>(`${P}/risk-events?limit=50`, v, 30000);
  return (
    <div className="grid gap-4 xl:grid-cols-3">
      <Card title="Agent activity log" subtitle="Refreshes every 10 seconds" className="xl:col-span-2" bodyClass="p-0"
        action={<Select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category" className="!w-40 !py-1 text-[12px]">
          <option value="">All categories</option>{(r.data?.categories ?? []).map((c) => <option key={c} value={c}>{c}</option>)}</Select>}>
        <ErrorBox message={r.error} />
        <div className="max-h-[640px] overflow-y-auto">
          {(r.data?.events ?? []).map((e) => (
            <div key={e.id} className="flex gap-3 border-b border-line-soft px-4 py-1.5 text-[12px] last:border-0">
              <span className="num shrink-0 text-[12px] text-faint">{when(e.ts)}</span>
              <span className={cn("w-20 shrink-0 text-[12px]", e.level === "error" || e.level === "critical" ? "text-neg" : e.level === "warning" ? "text-warn" : "text-accent/80")}>{e.category}</span>
              <span className="min-w-0 text-muted">{e.ticker && <b className="mr-1 text-ink">{e.ticker}</b>}{e.message}</span>
            </div>
          ))}
          {r.data && !r.data.events.length && <div className="p-4"><Unavailable>No activity yet.</Unavailable></div>}
        </div>
      </Card>
      <Card title="Risk events" bodyClass="p-0"><RiskList rows={risk.data?.events ?? []} /></Card>
    </div>
  );
}

// ---------------------------------------------------------------- compare agents

interface CompareRow { id: number; name: string; profile: string; state: State; since: string; equity: number; total_return: number; max_drawdown: number;
  sharpe: number | null; win_rate: number | null; profit_factor: number | null; closed_trades: number; fills: number; spy_return: number | null;
  curve: { date: string; ret: number }[]; spy_curve: { date: string; ret: number }[] }

function CompareView() {
  const r = usePoll<{ agents: CompareRow[] }>(`/paper-trading/compare`, 0, 120000);
  const list = r.data?.agents ?? [];
  const rows = useMemo(() => {
    const map = new Map<string, Record<string, number | string>>();
    const put = (d: string, k: string, v: number) => { const x = map.get(d) ?? { date: d }; x[k] = v; map.set(d, x); };
    for (const a of list) for (const c of a.curve) put(c.date, `a${a.id}`, c.ret);
    const oldest = [...list].sort((a, b) => a.since.localeCompare(b.since))[0];  // S&P from the earliest start
    for (const c of oldest?.spy_curve ?? []) put(c.date, "spy", c.ret);
    return [...map.values()].sort((a, b) => String(a.date).localeCompare(String(b.date)));
  }, [list]);
  return (
    <div className="space-y-4">
      <PageHeader title="Compare agents" description="Every paper agent side by side, each measured from the day its current account opened. All virtual money." />
      <ErrorBox message={r.error} />
      <Card title="Return since start" subtitle="Each agent from its own start; the S&P 500 (SPY, dividends reinvested) from the earliest start">
        {rows.length < 5 ? <Unavailable>Not enough history yet: the chart appears after five trading days ({rows.length} so far).</Unavailable>
          : <LineChartSimple data={rows} zero yFormat={(x) => frac(x, 1, true)} series={[
            ...list.map((a, i) => ({ key: `a${a.id}`, name: a.name, color: ["#00C805", "#FFB020", "#8FAFD6", "#C77DFF"][i % 4], width: 2.2 })),
            { key: "spy", name: "S&P 500 (SPY)", dashed: true, color: "#9BA0A6", width: 1.2 }]} />}
      </Card>
      <Card title="Scorecard" bodyClass="p-0" footer="Fewer than 30 closed trades is too few to judge an edge. Max drawdown is the largest fall from a peak.">
        <div className="overflow-x-auto"><table className="w-full text-[12px]">
          <thead><tr className="border-b border-line text-left text-muted">{["Agent", "Since", "Equity", "Return", "S&P same period", "Max drawdown", "Sharpe",
            "Win rate", "Profit factor", "Closed trades"].map((h) => <th key={h} className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}</tr></thead>
          <tbody>{list.map((a) => (
            <tr key={a.id} className="border-b border-line-soft last:border-0">
              <td className="px-3 py-1.5"><span className="font-medium text-ink">{a.name}</span> {a.profile === "aggressive" && <Badge tone="warning">Aggressive</Badge>}</td>
              <td className="whitespace-nowrap px-3">{when(a.since)}</td>
              <td className="num px-3">{money(a.equity)}</td>
              <td className="num px-3"><Change value={a.total_return} /></td>
              <td className="num px-3"><Change value={a.spy_return} /></td>
              <td className="num px-3 text-neg">{pct(a.max_drawdown)}</td>
              <td className="num px-3">{num(a.sharpe)}</td>
              <td className="num px-3">{pct(a.win_rate)}</td>
              <td className="num px-3">{num(a.profit_factor)}</td>
              <td className="num px-3">{a.closed_trades}{a.closed_trades < 30 && a.closed_trades > 0 && <span className="text-warn" title="Fewer than 30 trades"> *</span>}</td>
            </tr>))}</tbody>
        </table></div>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- quant model

interface Win { auc?: number | null; ic?: number | null; spread?: number | null; base_rate?: number | null; long_hit_rate?: number | null; short_hit_rate?: number | null;
  long_signals?: number; short_signals?: number }
interface Fold { fold: number; train_until: string; test_from: string; test_to: string; train_rows: number; direction: Win; market_only_auc: number | null; selection: Win }
interface Imp { feature: string; label: string; importance: number }
interface QuantReport { trained_at: string; horizon_days: number; rows: number; tickers: number; first_date: string; last_labeled_date: string; features: number;
  gate: { min_auc: number; min_ic_t: number; min_spread: number };
  summary: { direction: Win & { market_only_auc: number | null; accuracy?: number | null }; selection: Win & { ic_t: number | null; positive_ic_windows: number; positive_spread_windows: number; windows: number } };
  verdict: { validated: boolean; reasons: string[] }; folds: Fold[]; importance: { market: Imp[]; selection: Imp[] } | Imp[]; caveats: string[] }
interface Signal { ticker: string; p: number | null; p_model: number | null; p_market: number | null; p_selection: number | null; parts: Record<string, number> | null;
  as_of: string; earnings: { date: string; hour?: string } | null; congress: { buyers?: string[]; sellers?: string[] } | null;
  smart_money: { adding?: string[]; cutting?: string[] } | null; days_since_earnings: number | null; earnings_reaction: number | null }
interface LiveStats { predictions: number; days: number; auc: number | null; recent_auc: number | null; base_rate: number | null; long_hit_rate: number | null;
  long_n: number; short_hit_rate: number | null; short_n: number; ic: number | null; first: string | null; last: string | null; pending: boolean; blocked: boolean;
  reason: string; min_days: number; min_auc: number; enabled: boolean }
interface QuantResp { live?: LiveStats; report: QuantReport | null; training: { running: boolean; started_at: string | null; finished_at: string | null; error: string | null; progress: string };
  scan: { ts: string; model: { loaded: boolean; validated: boolean; trained_at: string | null }; scanned: number; failures: number;
    candidates: { ticker: string; play: string; score: number }[]; signals: Signal[];
    congress: { filings?: number; read?: number; error?: string }; smart_money: { funds: number; problems: string[] } } | null }

const PLAY_LABEL: Record<string, string> = { directional: "Call or put", earnings: "Earnings", pead: "Post-earnings drift", pead_put: "Post-earnings drift (put)" };
const f3 = (x: number | null | undefined) => (x == null ? "—" : x.toFixed(3));

function QuantModel({ v }: { v: number }) {
  const [n, setN] = useState(0);
  const r = usePoll<QuantResp>(`${P}/quant?n=${n}`, v, 15000);
  const { busy, error, run } = useAction();
  const q = r.data, rep = q?.report, tr = q?.training, sc = q?.scan;
  const live = q?.live;
  const imp = rep ? (Array.isArray(rep.importance) ? { market: rep.importance, selection: [] } : rep.importance) : null;
  return (
    <div className="space-y-4">
      <ErrorBox message={r.error ?? error ?? tr?.error} />
      <Card title="Prediction model" subtitle={rep ? `Trained ${when(rep.trained_at)} on ${num(rep.rows, 0)} stock-days, ${rep.tickers} stocks, ${rep.first_date} to ${rep.last_labeled_date}. Predicts the next ${rep.horizon_days} trading days.` : "Not trained yet"}
        action={<Button size="sm" loading={busy || tr?.running} onClick={() => void run(async () => { await api.post(`${P}/quant/train`); setN((x) => x + 1); })}>{rep ? "Retrain" : "Train model"}</Button>}
        footer="Two gradient-boosted models: one for the stock's own 5-day direction (market timing), one for whether it beats the other stocks on the same day (stock picking). The chance shown is the first plus the second's tilt. Retrains weekly while an aggressive agent runs.">
        {tr?.running && <p className="mb-3 text-[13px] text-info">Training since {when(tr.started_at)}: {tr.progress || "working"}… This takes several minutes.</p>}
        {rep ? <>
          <div className={cn("mb-4 rounded-lg border p-3 text-[13px]", rep.verdict.validated ? "border-pos/40 bg-pos/5" : "border-warn/40 bg-warn/5")}>
            <p className={cn("font-medium", rep.verdict.validated ? "text-pos" : "text-warn")}>
              {rep.verdict.validated ? "Validated: call and put trades are allowed" : "Not validated: call and put trades are blocked"}</p>
            <ul className="mt-1 list-disc pl-5 text-muted">{rep.verdict.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
            {!rep.verdict.validated && <p className="mt-1 text-muted">Earnings straddles and post-earnings-drift trades do not depend on the model and still run.</p>}
          </div>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <Metric label="Direction AUC" value={f3(rep.summary.direction.auc)} sub={`needs ≥ ${rep.gate.min_auc}; 0.5 is chance`} />
            <Metric label="Stock-picking IC" value={rep.summary.selection.ic == null ? "—" : rep.summary.selection.ic.toFixed(4)}
              sub={`t = ${num(rep.summary.selection.ic_t)}, needs ≥ ${rep.gate.min_ic_t}`} />
            <Metric label="Top − bottom fifth" value={<Change value={rep.summary.selection.spread} />} sub={`5-day, positive in ${rep.summary.selection.positive_spread_windows} of ${rep.summary.selection.windows} windows`} />
            <Metric label="Hit rate when long" value={pct(rep.summary.direction.long_hit_rate)} sub={`vs ${pct(rep.summary.direction.base_rate)} of all 5-day moves up`} />
          </div>
        </> : !tr?.running && <Unavailable>No model yet. Train it to score stocks; until then only earnings and post-earnings-drift trades can run.</Unavailable>}
      </Card>
      {live && (
        <Card title="Live results" subtitle={live.predictions ? `${num(live.predictions, 0)} forecasts scored over ${live.days} trading days, ${live.first} to ${live.last}`
          : "Each forecast is scored 5 trading days after it is made"}
          footer="One forecast per stock per day, stored on the first scan and scored against the closing price 5 trading days later: a test on data the model has never seen. The live check pauses call and put trades if the AUC falls below the limit once there is enough history.">
          <p className={cn("mb-3 text-[13px]", live.blocked ? "font-medium text-neg" : "text-muted")}>{live.blocked ? "Paused: " : ""}{live.reason}
            {!live.predictions && live.pending ? ". The first forecasts are waiting for their outcome." : ""}</p>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <Metric label="Live AUC" value={f3(live.auc)} sub={`last 20 days ${f3(live.recent_auc)}; pauses below ${live.min_auc}`} />
            <Metric label="Hit rate when long" value={pct(live.long_hit_rate)} sub={`${live.long_n} forecasts; ${pct(live.base_rate)} of all went up`} />
            <Metric label="Hit rate when short" value={pct(live.short_hit_rate)} sub={`${live.short_n} forecasts`} />
            <Metric label="Stock-picking IC" value={live.ic == null ? "—" : live.ic.toFixed(4)} sub="average same-day rank correlation" />
          </div>
        </Card>
      )}
      {rep && rep.folds.length > 0 && (
        <Card title="Walk-forward test windows" bodyClass="p-0" subtitle="Each window is scored by models trained only on data that ended 5 trading days before it" footer={rep.caveats.join(" ")}>
          <div className="overflow-x-auto"><table className="w-full text-[12px]">
            <thead><tr className="border-b border-line text-left text-muted">{["Window", "Tested", "Train rows", "Blend AUC", "Timing-only AUC", "Picking IC", "Top − bottom"].map((h) =>
              <th key={h} className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}</tr></thead>
            <tbody>{rep.folds.map((f) => (
              <tr key={f.fold} className="border-b border-line-soft last:border-0">
                <td className="num px-3 py-1.5">{f.fold}</td><td className="whitespace-nowrap px-3">{f.test_from} to {f.test_to}</td>
                <td className="num px-3">{num(f.train_rows, 0)}</td>
                <td className={cn("num px-3", (f.direction.auc ?? 0.5) > 0.5 ? "text-pos" : "text-neg")}>{f3(f.direction.auc)}</td>
                <td className="num px-3">{f3(f.market_only_auc)}</td>
                <td className={cn("num px-3", tone(f.selection.ic))}>{f.selection.ic == null ? "—" : f.selection.ic.toFixed(4)}</td>
                <td className="num px-3"><Change value={f.selection.spread} /></td>
              </tr>))}</tbody>
          </table></div>
        </Card>
      )}
      {imp && (imp.market.length > 0 || imp.selection.length > 0) && (
        <div className="grid gap-4 xl:grid-cols-2">
          {([["Market timing: what moves it most", imp.market], ["Stock picking: what moves it most", imp.selection]] as const).map(([t, rows]) => rows.length > 0 && (
            <Card key={t} title={t} subtitle="Drop in AUC when the input is shuffled, on the newest test window">
              {rows.map((x) => (
                <div key={x.feature} className="mb-2 text-[12px]">
                  <div className="flex justify-between"><span className="text-ink">{x.label}</span><span className="num text-muted">{x.importance.toFixed(4)}</span></div>
                  <Bar value={Math.max(0, x.importance)} max={Math.max(...rows.map((y) => y.importance), 1e-6)} />
                </div>))}
            </Card>))}
        </div>
      )}
      <Card title="Latest scan" bodyClass="p-0" subtitle={sc ? `${when(sc.ts)}: ${sc.scanned} stocks scored${sc.failures ? `, ${sc.failures} without data` : ""}. Congress: ${sc.congress.error ?? `${sc.congress.read ?? 0} of ${sc.congress.filings ?? 0} filings read`}. 13F: ${sc.smart_money.funds} funds.` : "Runs on the agent's next scan while it is running"}
        footer="Chance up = model chance plus capped nudges from headlines, Congress trades and fund 13F changes. Above the long threshold buys calls; below the short threshold buys puts.">
        {sc ? <>
          {sc.candidates.length > 0 && <div className="flex flex-wrap gap-2 border-b border-line-soft px-4 py-3 text-[12px]">
            <span className="text-muted">Candidates:</span>{sc.candidates.map((c) => <Badge key={`${c.ticker}${c.play}`} tone="info">{c.ticker} · {PLAY_LABEL[c.play] ?? c.play}</Badge>)}</div>}
          <div className="overflow-x-auto"><table className="w-full text-[12px]">
            <thead><tr className="border-b border-line text-left text-muted">{["Stock", "Chance up (5 d)", "Timing", "Picking", "Nudges", "Earnings", "Congress", "Funds"].map((h) =>
              <th key={h} className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}</tr></thead>
            <tbody>{sc.signals.map((x) => {
              const nudges = x.parts ? Object.entries(x.parts).filter(([k]) => !["model", "final"].includes(k)) : [];
              return (
                <tr key={x.ticker} className="border-b border-line-soft last:border-0">
                  <td className="px-3 py-1.5 font-medium text-ink">{x.ticker}</td>
                  <td className={cn("num px-3 font-medium", x.p == null ? "text-faint" : x.p >= 0.5 ? "text-pos" : "text-neg")}>{pct(x.p)}</td>
                  <td className="num px-3">{pct(x.p_market)}</td><td className="num px-3">{pct(x.p_selection)}</td>
                  <td className="num px-3 text-muted">{nudges.length ? nudges.map(([k, a]) => `${k.replace("_", " ")} ${a > 0 ? "+" : ""}${(a * 100).toFixed(1)}`).join(", ") : "—"}</td>
                  <td className="px-3 text-muted">{x.earnings ? `next ${x.earnings.date}` : x.days_since_earnings != null && x.days_since_earnings < 30 ? `${x.days_since_earnings} d ago, ${x.earnings_reaction == null ? "" : `${(x.earnings_reaction * 100).toFixed(1)}%`}` : "—"}</td>
                  <td className="num px-3">{x.congress ? `${x.congress.buyers?.length ?? 0} buy / ${x.congress.sellers?.length ?? 0} sell` : "—"}</td>
                  <td className="num px-3">{x.smart_money ? `+${x.smart_money.adding?.length ?? 0} / −${x.smart_money.cutting?.length ?? 0}` : "—"}</td>
                </tr>);
            })}</tbody>
          </table></div>
        </> : <Unavailable>No scan yet. Start the agent; it scans during market hours.</Unavailable>}
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- settings

const GROUPS: { title: string; keys: string[]; note?: string }[] = [
  { title: "Risk limits", keys: ["max_position_pct", "max_sector_pct", "max_invested_pct", "max_options_premium_pct", "cash_buffer_pct", "risk_per_trade_pct", "daily_loss_limit_pct",
    "max_open_positions", "max_orders_per_day", "max_same_direction", "stop_atr_multiple", "take_profit_atr_multiple"] },
  { title: "Options", keys: ["long_threshold", "short_threshold", "option_min_dte", "option_target_dte", "option_max_dte", "option_max_otm_pct", "option_max_spread_pct",
    "option_min_open_interest", "option_min_volume", "max_iv_to_rv", "option_take_profit_pct", "option_stop_loss_pct", "option_exit_dte", "option_stale_minutes", "commission_per_contract"] },
  { title: "Live model check", keys: ["live_min_days", "live_min_auc"],
    note: "Pauses call and put trades when the model's live accuracy falls below the limit. Turn it off under Options and universe." },
  { title: "Earnings plays", keys: ["earnings_lookahead_days", "straddle_edge", "pead_min_surprise_pct", "pead_min_reaction_pct", "pead_hold_days"] },
  { title: "Signal mix", keys: ["news_weight", "congress_weight", "smart_money_weight", "price_crosscheck_pct", "max_candidates_per_cycle"],
    note: "Each weight is the largest shift it can add to the model chance: headlines once, Congress per net member trading, 13F per net fund." },
  { title: "Execution simulation", keys: ["commission_per_share", "commission_min", "half_spread_bps", "slippage_bps", "max_participation", "entry_limit_offset_bps", "stale_price_minutes"] },
  { title: "Schedule and filters", keys: ["scan_interval_minutes", "monitor_interval_seconds", "trade_start_minutes_after_open", "trade_stop_minutes_before_close", "max_new_orders_per_cycle",
    "min_avg_dollar_volume", "min_order_value", "vix_risk_off", "rejection_cooldown_minutes"] },
  { title: "AI review", keys: ["max_ai_calls_per_day", "ai_min_confidence"] },
];
// Plain label and a one-line explanation for each setting key.
const SETTING_HELP: Record<string, [string, string]> = {
  max_position_pct: ["Max size of one position", "Share of equity a single stock may take."],
  max_sector_pct: ["Max exposure to one sector", "Share of equity across one sector."],
  max_invested_pct: ["Max invested overall", "The rest always stays in cash."],
  risk_per_trade_pct: ["Risk per trade", "Equity lost if a trade hits its stop-loss."],
  daily_loss_limit_pct: ["Daily loss limit", "New entries stop for the day once losses reach this share."],
  max_open_positions: ["Max open positions", "Number of stocks held at once."],
  stop_atr_multiple: ["Stop-loss distance", "In multiples of ATR, the stock's typical daily range."],
  take_profit_atr_multiple: ["Take-profit distance", "In multiples of ATR, the stock's typical daily range."],
  commission_per_share: ["Commission per share", "Simulated broker fee, in dollars."],
  commission_min: ["Minimum commission", "Simulated fee floor per order, in dollars."],
  half_spread_bps: ["Half the bid-ask spread", "In basis points (1 bp = 0.01%); added to every simulated fill."],
  slippage_bps: ["Slippage", "Extra price drift on each fill, in basis points."],
  max_participation: ["Max fill per check", "Share of the stock's average daily volume that can fill per check; the rest stays open."],
  entry_limit_offset_bps: ["Entry limit offset", "Entry limit orders are priced this far above the quote, in basis points."],
  stale_price_minutes: ["Max quote age", "Quotes older than this many minutes are not traded on."],
  scan_interval_minutes: ["Scan every (minutes)", "How often the agent looks for new candidates."],
  monitor_interval_seconds: ["Check positions every (seconds)", "How often stops and targets are checked."],
  trade_start_minutes_after_open: ["Start trading after the open", "Minutes to wait after 9:30 ET."],
  trade_stop_minutes_before_close: ["Stop trading before the close", "No new entries this many minutes before 4:00 ET."],
  max_new_orders_per_cycle: ["New orders per scan", "Upper limit on entries in one scan."],
  min_avg_dollar_volume: ["Min average dollar volume", "Skips thinly traded stocks."],
  min_order_value: ["Min order value", "Orders smaller than this, in dollars, are skipped."],
  vix_risk_off: ["VIX level for risk-off", "Above this, the market regime counts as risk-off."],
  rejection_cooldown_minutes: ["Cooldown after a rejection", "Minutes before a rejected ticker is considered again."],
  max_ai_calls_per_day: ["AI reviews per day", "Caps Gemini usage."],
  ai_min_confidence: ["Min AI confidence", "An entry needs a supporting AI review at or above this confidence (0–1)."],
  max_options_premium_pct: ["Max premium at risk", "Total option premium held, as a share of equity."],
  cash_buffer_pct: ["Cash buffer", "Share of equity always left in cash."],
  max_same_direction: ["Max names betting one way", "Calls and stock bet up, puts bet down; straddles count as neither."],
  max_iv_to_rv: ["Max implied vs realized volatility", "Skips calls and puts priced at more than this many times the stock's last-20-day volatility."],
  live_min_days: ["Live days before judging", "Trading days of scored live forecasts before the check can pause trades."],
  live_min_auc: ["Pause below live AUC", "0.5 is chance."],
  max_orders_per_day: ["Max orders per day", "Entries and exits the agent may submit in one day."],
  long_threshold: ["Buy calls above (0–1)", "Chance up needed for a call."],
  short_threshold: ["Buy puts below (0–1)", "Chance up under which it buys a put."],
  option_min_dte: ["Min days to expiry", "Contracts closer to expiry are skipped."],
  option_target_dte: ["Target days to expiry", "The expiry nearest this is chosen."],
  option_max_dte: ["Max days to expiry", "Contracts further out are skipped."],
  option_max_otm_pct: ["Max out of the money (%)", "How far the strike may be from the stock price."],
  option_max_spread_pct: ["Max bid-ask spread (%)", "Wider quotes are not traded, as a share of the mid price."],
  option_min_open_interest: ["Min open interest", "Contracts outstanding."],
  option_min_volume: ["Min volume today", "Contracts traded today."],
  option_take_profit_pct: ["Take profit at (%)", "Gain on the premium that sells the option."],
  option_stop_loss_pct: ["Stop loss at (%)", "Loss on the premium that sells the option."],
  option_exit_dte: ["Close at days to expiry", "Options are sold this close to expiry instead of held."],
  option_stale_minutes: ["Max option quote age", "Minutes; older option quotes are not traded on."],
  commission_per_contract: ["Commission per contract", "Simulated fee, in dollars."],
  earnings_lookahead_days: ["Earnings look-ahead (days)", "Reports within this many days count as upcoming."],
  straddle_edge: ["Straddle edge", "Buy a straddle when the stock usually moves at least this many times what the options price in."],
  pead_min_surprise_pct: ["Min EPS surprise (%)", "For post-earnings drift."],
  pead_min_reaction_pct: ["Min price reaction (%)", "Two-day move after the report, for post-earnings drift."],
  pead_hold_days: ["Drift hold (trading days)", "Post-earnings-drift positions close after this long."],
  news_weight: ["Headline weight", "Largest shift from headline sentiment (0–1 scale)."],
  congress_weight: ["Congress weight", "Shift per net member buying or selling."],
  smart_money_weight: ["13F fund weight", "Shift per net fund adding or cutting."],
  price_crosscheck_pct: ["Price cross-check (%)", "Skip a trade when a second price source differs by more."],
  max_candidates_per_cycle: ["Candidates per scan", "Top-ranked ideas looked at each scan."],
};
const BOOLS: Record<string, string> = { trade_directional_options: "Buy calls and puts on strong model views", trade_earnings_options: "Trade options around earnings",
  trade_pead_stocks: "Buy post-earnings drift", require_validated_model: "Only trade model views while the model passes validation", use_news: "Use headline sentiment",
  use_congress_trades: "Use Congress trade disclosures", use_13f: "Use 13F fund changes", live_check: "Pause model trades when live accuracy drops", price_crosscheck: "Check prices against a second source", require_ai_review: "Require a supporting AI review before any entry", regime_filter: "Block entries when the market regime is risk-off",
  fractional_shares: "Allow fractional shares", include_watchlists: "Include my watchlist tickers in the universe", include_etfs: "Include liquid ETFs in the universe" };

const PCT_KEYS = new Set(["max_position_pct", "max_sector_pct", "max_invested_pct", "risk_per_trade_pct", "daily_loss_limit_pct", "max_participation", "max_options_premium_pct",
  "cash_buffer_pct", "option_max_otm_pct", "option_max_spread_pct", "option_take_profit_pct", "option_stop_loss_pct", "price_crosscheck_pct"]);
// Strategy parameter labels, checked against signal_generator.py. Third item: value is a fraction shown as %.
const PARAM_HELP: Record<string, [string, string, boolean?]> = {
  cross_lookback: ["Cross within (trading days)", "The 50/200-day golden cross must be this recent."],
  max_hold_days: ["Max holding period (days)", "Positions are closed after this long."],
  min_momentum: ["Min 6-month momentum (%)", "Price gain over 6 months, skipping the latest month.", true],
  rsi_entry: ["Buy when RSI is below", "Oversold level that allows an entry."],
  rsi_exit: ["Sell when RSI rises above", "Recovery level that triggers the exit."],
  min_rs: ["Min outperformance vs S&P 500 (%)", "Over the last 3 months.", true],
  min_surprise_pct: ["Min EPS beat (%)", "Reported EPS above the estimate by at least this much."],
  max_days_since_quarter: ["Max days since quarter end", "Older earnings beats are ignored."],
  min_score: ["Buy at score (0–1)", "Combined trend and fundamentals score needed to buy."],
  exit_score: ["Sell below score (0–1)", "The position is closed when the score falls under this."],
};
const FIXED_TEXT: Record<string, (v: unknown) => string> = {
  margin: (v) => (v ? "Margin is allowed." : "No margin: buys only use available cash."),
  short_selling: (v) => (v ? "Short selling is allowed." : "No short selling."),
  options_trading: (v) => (v ? "Options: buying calls and puts only." : "No options trading."),
  selling_options: (v) => (v ? "Selling options is allowed." : "Never sells options: the most a trade can lose is its premium."),
  execution: (v) => `Execution is ${v}: no real orders are ever sent.`,
  currency: (v) => `All amounts are in ${v}.`,
};
const trim = (n: number) => String(Number(n.toFixed(6)));
const toText = (k: string, v: SettingsValue) => (typeof v === "number" ? trim(PCT_KEYS.has(k) ? v * 100 : v) : String(v ?? ""));
const fromText = (k: string, t: string) => { const n = Number(t); return t.trim() === "" || !Number.isFinite(n) ? NaN : PCT_KEYS.has(k) ? n / 100 : n; };
const DRAFT_KEY = "fi.paperDraft";
type StratDraft = Record<string, { enabled: boolean; params: Record<string, string> }>;

function SettingsTab({ onDone, a }: { onDone: () => void; a: Account | null }) {
  const [v, setV] = useState(0);
  const r = useApi<SettingsResp & { defaults: Record<string, SettingsValue> }>(`${P}/settings?v=${v}`);
  const st = useApi<Strategies>(`${P}/strategies?v=${v}`);
  const accounts = useApi<{ accounts: { id: number; status: string; starting_balance: number; cash: number; realized_pl: number; created_at: string; archived_at: string | null; trades: number }[] }>(`${P}/accounts?v=${v}`);
  // One draft for settings + strategies, in display units (% for fractions). Kept in sessionStorage so switching tabs loses nothing.
  const stored = (() => { try { return JSON.parse(sessionStorage.getItem(DRAFT_KEY) ?? "null") as { s: Record<string, string | boolean>; x: StratDraft } | null; } catch { return null; } })();
  const [draft, setDraft] = useState<Record<string, string | boolean>>(stored?.s ?? {});
  const [sdraft, setSdraft] = useState<StratDraft>(stored?.x ?? {});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { busy, error, run } = useAction();
  const s = r.data;
  const serverDraft = (): Record<string, string | boolean> => s ? Object.fromEntries(Object.entries(s.settings).map(([k, x]) => [k, typeof x === "boolean" ? x : toText(k, x)])) : {};
  const serverStrats = (): StratDraft => Object.fromEntries((st.data?.strategies ?? []).map((x) => [x.key, { enabled: x.enabled, params: Object.fromEntries(Object.entries(x.params).map(([k, p]) => [k, trim(PARAM_HELP[k]?.[2] ? p * 100 : p)])) }]));
  useEffect(() => { if (s) setDraft((d) => ({ ...serverDraft(), ...d })); }, [s]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (st.data) setSdraft((d) => ({ ...serverStrats(), ...d })); }, [st.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const value = (k: string): SettingsValue => { const t = draft[k]; return typeof t === "boolean" ? t : k === "extra_tickers" || k === "blocked_tickers" ? String(t ?? "") : fromText(k, String(t ?? "")); };
  const changed: Record<string, SettingsValue> = s ? Object.fromEntries(Object.keys(s.settings).filter((k) => k in draft && (typeof s.settings[k] === "number" ? Math.abs((value(k) as number) - (s.settings[k] as number)) > 1e-9 || Number.isNaN(value(k)) : value(k) !== s.settings[k])).map((k) => [k, value(k)])) : {};
  const changedStrats = (st.data?.strategies ?? []).filter((x) => { const d = sdraft[x.key]; return d && (d.enabled !== x.enabled || Object.entries(d.params).some(([k, t]) => Math.abs(Number(t) / (PARAM_HELP[k]?.[2] ? 100 : 1) - x.params[k]) > 1e-9)); });
  const dirty = Object.keys(changed).length + changedStrats.length;
  useEffect(() => { if (dirty) sessionStorage.setItem(DRAFT_KEY, JSON.stringify({ s: draft, x: sdraft })); else sessionStorage.removeItem(DRAFT_KEY); }, [draft, sdraft, dirty]);

  const check = (k: string) => {
    const n = value(k) as number, range = s?.ranges[k], unit = PCT_KEYS.has(k) ? 100 : 1;
    const msg = Number.isNaN(n) ? "Enter a number." : range && (n < range.min - 1e-9 || n > range.max + 1e-9) ? `Must be between ${trim(range.min * unit)} and ${trim(range.max * unit)}.` : "";
    setErrors((e) => ({ ...e, [k]: msg }));
    return !msg;
  };
  const discard = () => { setDraft(serverDraft()); setSdraft(serverStrats()); setErrors({}); sessionStorage.removeItem(DRAFT_KEY); };
  const resetDefaults = () => { if (s) { setDraft(Object.fromEntries(Object.entries(s.defaults).map(([k, x]) => [k, typeof x === "boolean" ? x : toText(k, x)]))); setErrors({}); } };
  const save = () => {
    if (!Object.keys(changed).filter((k) => k !== "extra_tickers" && k !== "blocked_tickers" && typeof value(k) === "number").every(check)) return;
    void run(async () => {
      if (Object.keys(changed).length) await api.post(`${P}/settings`, changed);
      for (const x of changedStrats) {
        const d = sdraft[x.key];
        await api.post(`${P}/strategies/${x.key}`, { enabled: d.enabled, params: Object.fromEntries(Object.entries(d.params).map(([k, t]) => [k, Number(t) / (PARAM_HELP[k]?.[2] ? 100 : 1)])) });
      }
      sessionStorage.removeItem(DRAFT_KEY); setDraft({}); setSdraft({}); announce("Settings saved"); setV((n) => n + 1); onDone();
    });
  };

  const field = (k: string): ReactNode => {
    const range = s?.ranges[k], pct = PCT_KEYS.has(k), unit = pct ? 100 : 1, def = s?.defaults[k];
    const [label, help] = SETTING_HELP[k] ?? [k.replace(/_/g, " "), ""];
    return (
      <Field key={k} label={`${label}${pct ? " (%)" : ""}`}
        hint={[help, typeof def === "number" ? `Default ${trim(def * unit)}${pct ? "%" : ""}.` : "", range ? `Allowed ${trim(range.min * unit)}–${trim(range.max * unit)}.` : ""].filter(Boolean).join(" ")}>
        <Input inputMode="decimal" value={String(draft[k] ?? "")} aria-invalid={Boolean(errors[k])} className={errors[k] ? "border-neg" : undefined}
          onChange={(e) => { setDraft({ ...draft, [k]: e.target.value }); if (errors[k]) setErrors({ ...errors, [k]: "" }); }} onBlur={() => check(k)} />
        {errors[k] && <span role="alert" className="mt-1 block text-[12px] text-neg">{errors[k]}</span>}
      </Field>
    );
  };
  const [risk, ...more] = GROUPS;
  return (
    <div className="space-y-4 pb-20">
      <ErrorBox message={error ?? r.error} />
      <Card title="Fixed safety rules" subtitle="Built in; these cannot be changed">
        <ul className="grid list-disc gap-x-8 gap-y-1 pl-5 text-[13px] text-muted sm:grid-cols-2">
          {s && Object.entries(s.fixed).map(([k, x]) => <li key={k}>{FIXED_TEXT[k]?.(x) ?? `${k.replace(/_/g, " ")}: ${String(x)}`}</li>)}
        </ul>
      </Card>
      {s && (
        <Card title={risk.title} subtitle="Every trade must pass these. Changes apply from the next cycle and are written to the activity log."
          action={<Button size="sm" variant="ghost" onClick={resetDefaults}>Reset all settings to defaults</Button>}>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{risk.keys.filter((k) => k in draft).map(field)}</div>
        </Card>
      )}
      {a?.agent.profile !== "aggressive" && <Card title="Strategies" subtitle="Turning a strategy off stops new entries from it; open positions keep their exits" footer={st.data?.weight_policy}>
        <div className="space-y-4">{(st.data?.strategies ?? []).map((x) => sdraft[x.key] && (
          <StrategyRow key={x.key} s={x} d={sdraft[x.key]} onChange={(d) => setSdraft({ ...sdraft, [x.key]: d })} />
        ))}</div>
      </Card>}
      {s && (
        <Card title="More settings" subtitle={a?.agent.profile === "aggressive" ? "Options, earnings plays, signal mix, execution costs and schedule. Defaults suit most uses." : "Execution costs, schedule, filters and AI review. Defaults suit most uses."}>
          <div className="divide-y divide-line-soft">
            {more.filter((g) => g.keys.some((k) => k in draft)).map((g) => (
              <details key={g.title} className="group py-2">
                <summary className="flex cursor-pointer list-none items-center gap-2 py-1.5 text-[13.5px] font-medium text-ink [&::-webkit-details-marker]:hidden">
                  <ChevronRight size={14} className="text-muted transition-transform group-open:rotate-90" /> {g.title}
                  {g.keys.some((k) => k in changed) && <Badge tone="warning">edited</Badge>}
                </summary>
                <div className="grid gap-4 pb-3 pt-2 sm:grid-cols-2 lg:grid-cols-4">{g.keys.filter((k) => k in draft).map(field)}</div>
                {g.note && <Note>{g.note}</Note>}
              </details>
            ))}
            <details className="group py-2">
              <summary className="flex cursor-pointer list-none items-center gap-2 py-1.5 text-[13.5px] font-medium text-ink [&::-webkit-details-marker]:hidden">
                <ChevronRight size={14} className="text-muted transition-transform group-open:rotate-90" /> Options and universe
                {[...Object.keys(BOOLS), "extra_tickers", "blocked_tickers"].some((k) => k in changed) && <Badge tone="warning">edited</Badge>}
              </summary>
              <div className="grid gap-x-8 md:grid-cols-2">
                {Object.entries(BOOLS).filter(([k]) => k in draft).map(([k, label]) => <Toggle key={k} label={label} checked={Boolean(draft[k])} onChange={(x) => setDraft({ ...draft, [k]: x })} />)}
              </div>
              <Field label="Extra tickers" hint="Comma-separated, added to the S&P 500 large caps, ETFs and watchlists" className="pb-3">
                <Input value={String(draft.extra_tickers ?? "")} onChange={(e) => setDraft({ ...draft, extra_tickers: e.target.value.toUpperCase() })} />
              </Field>
              {"blocked_tickers" in draft && <Field label="Blocked tickers" hint="Comma-separated; never traded" className="pb-3">
                <Input value={String(draft.blocked_tickers ?? "")} onChange={(e) => setDraft({ ...draft, blocked_tickers: e.target.value.toUpperCase() })} />
              </Field>}
            </details>
          </div>
        </Card>
      )}
      <ResetCard a={a} accounts={accounts.data?.accounts ?? []} onDone={() => { setV((x) => x + 1); onDone(); }} />
      {dirty > 0 && (
        <div role="region" aria-label="Unsaved changes" className="sticky bottom-4 z-20 flex flex-wrap items-center gap-3 rounded-xl border border-line bg-raised px-4 py-3 shadow-2xl">
          <span className="text-[13px] text-ink">{dirty} unsaved change{dirty === 1 ? "" : "s"}</span>
          {Object.values(errors).some(Boolean) && <span className="text-[12px] text-neg">Fix the highlighted fields first.</span>}
          <div className="ml-auto flex gap-2">
            <Button size="sm" variant="ghost" disabled={busy} onClick={discard}>Discard</Button>
            <Button size="sm" variant="primary" loading={busy} onClick={save}>Save changes</Button>
          </div>
        </div>
      )}
    </div>
  );
}

function StrategyRow({ s, d, onChange }: { s: Strategy; d: StratDraft[string]; onChange: (d: StratDraft[string]) => void }) {
  return (
    <div className="border-t border-line-soft pt-3 first:border-0 first:pt-0">
      <Toggle label={s.name} description={s.description} checked={d.enabled} onChange={(enabled) => onChange({ ...d, enabled })} />
      <div className="-mt-1 mb-2 flex flex-wrap gap-2">
        <Badge tone="muted">weight {num(s.weight)}</Badge>
        {!s.backtestable && <Badge tone="info">live only</Badge>}
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {Object.keys(s.default_params).map((k) => {
          const [label, help, pct] = PARAM_HELP[k] ?? [k.replace(/_/g, " "), ""];
          const def = s.default_params[k] * (pct ? 100 : 1);
          return (
            <Field key={k} label={label} hint={`${help} Default ${trim(def)}${pct ? "%" : ""}.`}>
              <Input inputMode="decimal" value={d.params[k] ?? ""} disabled={!d.enabled} onChange={(e) => onChange({ ...d, params: { ...d.params, [k]: e.target.value } })} />
            </Field>
          );
        })}
      </div>
    </div>
  );
}

function ResetCard({ a, accounts, onDone }: { a: Account | null; accounts: { id: number; status: string; starting_balance: number; cash: number; realized_pl: number; created_at: string; archived_at: string | null; trades: number }[]; onDone: () => void }) {
  const [text, setText] = useState("");
  const { busy, error, run } = useAction();
  const stopped = a?.agent.state === "STOPPED";
  return (
    <Card title="Reset paper account" subtitle={`Archives the current account with all its trades and decisions, then opens a new ${money(a?.starting_balance ?? 100000, 0)} account. Nothing is deleted.`}>
      <div className="flex flex-wrap items-end gap-2">
        <Field label='Type "RESET" to confirm' className="w-56"><Input value={text} onChange={(e) => setText(e.target.value)} aria-label="Reset confirmation" /></Field>
        <Button variant="danger" size="sm" loading={busy} disabled={text !== "RESET" || !stopped}
          onClick={() => void run(async () => { await api.post(`${P}/reset`, { confirm: text }); setText(""); onDone(); })}><RotateCcw size={12} /> Reset account</Button>
        {!stopped && <span className="text-[12px] text-muted">Stop the agent first.</span>}
      </div>
      <div className="mt-2"><ErrorBox message={error} /></div>
      {accounts.length > 0 && (
        <table className="mt-3 w-full text-[12px]">
          <thead><tr className="text-left text-[12px] text-muted">{["Account", "Status", "Opened", "Archived", "Cash", "Realized P/L", "Fills"].map((h) => <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}</tr></thead>
          <tbody>{accounts.map((x) => (
            <tr key={x.id} className="border-t border-line-soft"><td className="py-1 pr-3">#{x.id}</td><td className="pr-3">{x.status}</td><td className="pr-3">{when(x.created_at)}</td>
              <td className="pr-3">{when(x.archived_at)}</td><td className="num pr-3">{money(x.cash)}</td><td className={cn("num pr-3", tone(x.realized_pl))}>{money(x.realized_pl)}</td><td className="num">{x.trades}</td></tr>
          ))}</tbody>
        </table>
      )}
    </Card>
  );
}
