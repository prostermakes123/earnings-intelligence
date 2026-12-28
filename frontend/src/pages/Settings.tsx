import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Database, KeyRound, RefreshCw, RotateCcw, Save, Server, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { ModelPerformance } from "../lib/types";
import { cn, fmtDateTime } from "../lib/format";
import { confirmDialog } from "../components/Confirm";
import {
  Badge,
  Button,
  ErrorState,
  Field,
  Input,
  PageHeader,
  SectionHeader,
  Select,
  Toggle,
} from "../components/ui";

interface SettingsPayload {
  settings: {
    drift_threshold: number;
    event_windows: number[];
    transaction_cost_bps: number;
    min_backtest_samples: number;
    notify_on_new_analysis: boolean;
    notify_on_drift: boolean;
    notify_on_guidance_change: boolean;
    default_model: string;
    earnings_cap_floor_billion: number;
    upcoming_cap_floor_billion: number;
  };
  meta: {
    market_provider: string;
    benchmark: string;
    demo_calls: number;
    transcripts: number;
    earnings_calls: number;
    companies: number;
    last_price_date: string | null;
    engines: ModelPerformance["engines"];
  };
}

export default function Settings() {
  const { data, error, loading, refetch } = useApi<SettingsPayload>("/settings");
  const [form, setForm] = useState<SettingsPayload["settings"] | null>(null);
  const [windows, setWindows] = useState("1, 3, 5, 10, 20");
  const [saving, setSaving] = useState(false);
  const [action, setAction] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (data && !form) {
      setForm(data.settings);
      setWindows(data.settings.event_windows.join(", "));
    }
  }, [data, form]);

  function update<K extends keyof SettingsPayload["settings"]>(key: K, value: SettingsPayload["settings"][K]) {
    setForm((current) => (current ? { ...current, [key]: value } : current));
  }

  async function save() {
    if (!form) return;
    setSaving(true);
    setMessage(null);
    setProblem(null);
    try {
      const parsedWindows = windows
        .split(",")
        .map((value) => Number(value.trim()))
        .filter((value) => Number.isFinite(value));
      const payload = { ...form, event_windows: parsedWindows };
      await api.put("/settings", payload);
      setMessage("Settings saved. New analyses and backtests use these values.");
      refetch();
    } catch (err) {
      setProblem(err instanceof Error ? err.message : "Could not save settings.");
    } finally {
      setSaving(false);
    }
  }

  async function runAction(name: string, path: string) {
    setAction(name);
    setMessage(null);
    setProblem(null);
    try {
      const payload = await api.post<Record<string, unknown>>(path);
      const meta = payload.meta as SettingsPayload["meta"] | undefined;
      setMessage(
        name === "refresh"
          ? "Market data refreshed and event studies recomputed."
          : name === "clear"
            ? "Demo transcripts and notifications removed."
            : "Demo transcripts regenerated from synthetic fixtures.",
      );
      if (meta) {
        setMessage((current) => `${current} ${meta.transcripts} transcripts, ${meta.companies} companies remain.`);
      }
      refetch();
    } catch (err) {
      setProblem(err instanceof Error ? err.message : "Action failed.");
    } finally {
      setAction(null);
    }
  }

  if (loading || !form) {
    return (
      <div className="space-y-4">
        <div className="skeleton h-20 rounded-xl" />
        <div className="skeleton h-80 rounded-xl" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="panel">
        <ErrorState message={error ?? "Settings unavailable."} onRetry={refetch} />
      </div>
    );
  }

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Configuration"
        title="Settings"
        description="Tune drift significance, event-study defaults, notification rules, and the default analysis engine. Operational actions run against the live database."
        actions={
          <Button variant="primary" onClick={save} loading={saving}>
            <Save size={13} /> Save settings
          </Button>
        }
      />

      {message && (
        <div className="flex items-center gap-2 rounded-lg border border-pos/25 bg-pos/[0.06] px-3 py-2 text-[12px] text-pos">
          <CheckCircle2 size={13} /> {message}
        </div>
      )}
      {problem && (
        <div className="flex items-center gap-2 rounded-lg border border-neg/25 bg-neg/[0.06] px-3 py-2 text-[12px] text-neg">
          <AlertTriangle size={13} /> {problem}
        </div>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <div className="space-y-4">
          <div className="panel overflow-hidden">
            <SectionHeader title="Sentiment & drift" subtitle="What counts as a meaningful tone change" />
            <div className="grid gap-4 p-4 sm:grid-cols-2">
              <Field label="Drift threshold" hint="0.01–1.00. Alerts fire at or above this change.">
                <Input
                  type="number"
                  min={0.01}
                  max={1}
                  step={0.01}
                  value={form.drift_threshold}
                  onChange={(event) => update("drift_threshold", Number(event.target.value))}
                />
              </Field>
              <Field label="Default engine" hint="FinBERT requires optional dependencies.">
                <Select value={form.default_model} onChange={(event) => update("default_model", event.target.value)}>
                  <option value="lexicon">Finance lexicon v1</option>
                  <option value="finbert" disabled={!data.meta.engines.find((engine) => engine.id === "finbert")?.available}>
                    FinBERT {data.meta.engines.find((engine) => engine.id === "finbert")?.available ? "" : "(not installed)"}
                  </option>
                </Select>
              </Field>
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Earnings coverage" subtitle="Which companies the earnings dashboard tracks" />
            <div className="grid gap-4 p-4 sm:grid-cols-2">
              <Field label="Reported earnings: minimum market cap ($B)" hint="Companies that reported in the last 7 days with a market cap above this">
                <Input type="number" min={1} max={10000} step={1} value={form.earnings_cap_floor_billion}
                  onChange={(event) => update("earnings_cap_floor_billion", Number(event.target.value))} />
              </Field>
              <Field label="Future earnings: minimum market cap ($B)" hint="Upcoming reports tracked in Future Earnings">
                <Input type="number" min={1} max={10000} step={1} value={form.upcoming_cap_floor_billion}
                  onChange={(event) => update("upcoming_cap_floor_billion", Number(event.target.value))} />
              </Field>
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Event study & backtesting" subtitle="Defaults applied to new runs" />
            <div className="grid gap-4 p-4 sm:grid-cols-3">
              <Field label="Event windows" hint="Comma separated trading-day windows">
                <Input value={windows} onChange={(event) => setWindows(event.target.value)} placeholder="1, 3, 5, 10, 20" />
              </Field>
              <Field label="Round-trip cost (bps)" hint="Applied per event in backtests">
                <Input
                  type="number"
                  min={0}
                  max={200}
                  step={0.5}
                  value={form.transaction_cost_bps}
                  onChange={(event) => update("transaction_cost_bps", Number(event.target.value))}
                />
              </Field>
              <Field label="Minimum samples" hint="Groups below this are flagged exploratory">
                <Input
                  type="number"
                  min={2}
                  max={100}
                  value={form.min_backtest_samples}
                  onChange={(event) => update("min_backtest_samples", Number(event.target.value))}
                />
              </Field>
            </div>
            <div className="border-t border-line-soft px-4 py-2.5 text-[12px] text-faint">
              Changing windows requires a recompute on the Event Study page or a price refresh here.
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Notifications" subtitle="Which events create review-queue items" />
            <div className="divide-y divide-line-soft px-4">
              <Toggle
                checked={form.notify_on_new_analysis}
                onChange={(value) => update("notify_on_new_analysis", value)}
                label="New analysis completed"
                description="Create a notification whenever a transcript is analyzed."
              />
              <Toggle
                checked={form.notify_on_drift}
                onChange={(value) => update("notify_on_drift", value)}
                label="Significant sentiment change"
                description="Alert when a call moves by at least the drift threshold versus the prior call."
              />
              <Toggle
                checked={form.notify_on_guidance_change}
                onChange={(value) => update("notify_on_guidance_change", value)}
                label="Guidance language change"
                description="Alert when forward-guidance tone is materially positive or negative."
              />
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Data operations" subtitle="These act on the live SQLite/PostgreSQL database" icon={<Database size={14} />} />
            <div className="divide-y divide-line-soft">
              <div className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <div className="text-[12px] text-ink">Refresh market data</div>
                  <div className="text-[12px] text-muted">
                    Fetch the last two years of daily closes for tracked tickers and the benchmark, then recompute event studies.
                  </div>
                </div>
                <Button size="sm" variant="secondary" onClick={() => runAction("refresh", "/settings/refresh-prices")} loading={action === "refresh"}>
                  <RefreshCw size={12} /> Refresh
                </Button>
              </div>
              <div className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <div className="text-[12px] text-ink">Regenerate demo transcripts</div>
                  <div className="text-[12px] text-muted">
                    Recreate synthetic fixtures for any missing quarters. Existing user transcripts are untouched.
                  </div>
                </div>
                <Button size="sm" variant="secondary" onClick={() => runAction("reseed", "/settings/reseed-demo")} loading={action === "reseed"}>
                  <RotateCcw size={12} /> Reseed
                </Button>
              </div>
              <div className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <div className="text-[12px] text-ink">Clear demo data</div>
                  <div className="text-[12px] text-muted">
                    Delete every transcript whose source is <code className="text-muted">demo_fixture</code>, plus all notifications.
                  </div>
                </div>
                <Button
                  size="sm"
                  variant="danger"
                  onClick={() => void confirmDialog({ title: "Clear demo data?", message: "Deletes all synthetic demo transcripts and notifications. This can't be undone.", confirmLabel: "Clear demo data", danger: true })
                    .then((ok) => { if (ok) void runAction("clear", "/settings/clear-demo"); })}
                  loading={action === "clear"}
                >
                  <Trash2 size={12} /> Clear demo
                </Button>
              </div>
            </div>
          </div>
        </div>

        <div className="space-y-4">
          <div className="panel overflow-hidden">
            <SectionHeader title="Database status" subtitle="Live counts from the configured store" icon={<Server size={14} />} />
            <div className="divide-y divide-line-soft px-4">
              {[
                ["Companies tracked", data.meta.companies],
                ["Earnings calls", data.meta.earnings_calls],
                ["Transcripts", data.meta.transcripts],
                ["Demo fixtures", data.meta.demo_calls],
                ["Market provider", data.meta.market_provider],
                ["Benchmark", data.meta.benchmark],
                ["Last price session", data.meta.last_price_date ?? "—"],
              ].map(([label, value]) => (
                <div key={String(label)} className="flex items-center justify-between py-2.5 text-[12px]">
                  <span className="text-muted">{label}</span>
                  <span className="num text-ink">{String(value)}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Engine status" subtitle="Detected from the Python environment" />
            <div className="divide-y divide-line-soft">
              {data.meta.engines.map((engine) => (
                <div key={engine.id} className="flex items-start justify-between gap-2 px-4 py-2.5">
                  <div>
                    <div className="text-[12px] text-ink">{engine.name}</div>
                    <div className="text-[12px] text-faint">{engine.kind}</div>
                  </div>
                  <Badge tone={engine.available ? "positive" : "muted"} dot>
                    {engine.available ? "ready" : "missing"}
                  </Badge>
                </div>
              ))}
            </div>
          </div>

          <div className="panel border-neu/20 bg-neu/[0.03] p-4">
            <div className="flex items-center gap-2 text-[12px] font-medium text-neu">
              <AlertTriangle size={14} /> Demo data disclosure
            </div>
            <p className="mt-1.5 text-[12px] leading-relaxed text-muted">
              {data.meta.demo_calls} transcript{data.meta.demo_calls === 1 ? "" : "s"} are synthetic fixtures written
              for this build. Executive names and figures in them are fictional. They are labelled{" "}
              <span className="text-neu">DEMO</span> throughout the app. Stock prices, by contrast, are fetched from
              the configured market provider. Sentiment is research output, not investment advice.
            </p>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Deployment configuration" subtitle="Environment variables" icon={<KeyRound size={14} />} />
            <div className="space-y-2 px-4 py-3 text-[12px] leading-relaxed text-muted">
              {[
                ["DATABASE_URL", "SQLite by default; set a PostgreSQL URL to switch."],
                ["MARKET_PROVIDER", "yahoo (no key) | finnhub (needs FINNHUB_API_KEY) | none."],
                ["BENCHMARK_SYMBOL", "Default SPY. Must exist in the companies table."],
                ["ECI_API_TOKEN", "Optional bearer token for every /api route except /api/health."],
                ["ECI_SEED", "1 to seed demo data on first start, 0 to disable."],
                ["FINNHUB_API_KEY", "Server-side only. Never exposed to the browser."],
              ].map(([name, note]) => (
                <div key={name} className="border-b border-line-soft pb-2 last:border-0 last:pb-0">
                  <code className="text-[12px] text-ink">{name}</code>
                  <div className="mt-0.5">{note}</div>
                </div>
              ))}
              <p className="pt-1 text-faint">See .env.example and README.md for full run and deployment instructions.</p>
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Storage metadata" subtitle="Audit timestamps" />
            <div className="px-4 py-3 text-[12px] leading-relaxed text-muted">
              <div className="flex items-center justify-between">
                <span>Last settings read</span>
                <span className="num text-ink">{fmtDateTime(new Date().toISOString())}</span>
              </div>
              <div className="mt-1.5 flex items-center justify-between">
                <span>Session</span>
                <span className={cn("num", "text-ink")}>single local user</span>
              </div>
              <p className="mt-2 text-faint">
                Analyses store a created-at timestamp. Deleting a transcript cascades to its segments, sentiment result,
                findings, and event studies.
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
