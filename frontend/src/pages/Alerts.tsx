import { useState } from "react";
import { Link } from "react-router-dom";
import { Plus, RefreshCw, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { Button, Input, PageHeader, Select } from "../components/ui";
import { Card, ErrorBox, Note, Unavailable, useAction } from "../components/fi";

interface Rule { id: number; rule_type: string; description: string; ticker: string | null; threshold: number | null; params: Record<string, string | number>;
  active: boolean; email: boolean; last_triggered_at: string | null }
interface Alerts { rules: Rule[]; types: Record<string, string>; email_configured: boolean; check_interval_minutes: number;
  automation: { enabled: boolean; last_alert_check: string | null; last_error: string | null } }

const NEEDS_TICKER = new Set(["price_above", "price_below", "daily_move", "earnings_upcoming", "earnings_surprise", "news", "pe_above", "pe_below"]);
const THRESHOLD: Record<string, string> = { price_above: "Price ($)", price_below: "Price ($)", daily_move: "Move (%)", watchlist_move: "Move (%)",
  earnings_upcoming: "Days ahead", earnings_surprise: "Surprise (%)", pe_above: "P/E", pe_below: "P/E", portfolio_move: "Move (%)" };

export default function Alerts() {
  const [v, setV] = useState(0);
  const data = useApi<Alerts>(`/alerts?v=${v}`);
  const watchlists = useApi<{ watchlists: { id: number; name: string }[] }>("/watchlists");
  const portfolios = useApi<{ portfolios: { id: number; name: string }[] }>("/portfolios");
  const { busy, error, run } = useAction();
  const [result, setResult] = useState<{ fired: { message: string }[]; errors: string[] } | null>(null);
  const [f, setF] = useState({ rule_type: "price_above", ticker: "", threshold: "", watchlist_id: "", portfolio_id: "", series_id: "CPIAUCSL", email: false });
  const d = data.data;
  const t = f.rule_type;
  const submit = () => void run(async () => {
    const params: Record<string, string | number> = {};
    if (t === "watchlist_move" && f.watchlist_id) params.watchlist_id = Number(f.watchlist_id);
    if (t === "portfolio_move" && f.portfolio_id) params.portfolio_id = Number(f.portfolio_id);
    if (t === "economic_release") params.series_id = f.series_id.trim().toUpperCase();
    await api.post("/alerts", { rule_type: t, ticker: NEEDS_TICKER.has(t) ? f.ticker : null, threshold: THRESHOLD[t] ? Number(f.threshold) : null, params, email: f.email, active: true });
    setF({ ...f, ticker: "", threshold: "" });
    setV((x) => x + 1);
  });
  const toggle = (r: Rule, patch: Partial<Rule>) => void run(async () => {
    await api.put(`/alerts/${r.id}`, { rule_type: r.rule_type, ticker: r.ticker, threshold: r.threshold, params: r.params, email: r.email, active: r.active, ...patch });
    setV((x) => x + 1);
  });
  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="System" title="Alerts" description="Rules are checked in the background while the backend runs. Triggered alerts appear in Notifications, and by email if SMTP is configured."
        actions={<Button size="sm" loading={busy} onClick={() => void run(async () => { setResult(await api.post("/alerts/check")); setV((x) => x + 1); })}><RefreshCw size={12} /> Check now</Button>} />
      <ErrorBox message={error ?? data.error} />
      {d && (
        <p className="text-[12px] text-muted">Background checks {d.automation.enabled ? `every ${d.check_interval_minutes} minutes` : "are disabled (ECI_AUTOMATION=0)"}
          {d.automation.last_alert_check ? ` · last check ${new Date(d.automation.last_alert_check).toLocaleString()}` : ""} · email {d.email_configured ? "configured" : "not configured (set SMTP_HOST and ALERT_EMAIL_TO in backend/.env)"} · <Link to="/notifications" className="text-accent">Notifications</Link></p>
      )}
      {result && <Card title={`Check complete: ${result.fired.length} alert${result.fired.length === 1 ? "" : "s"} fired`}>
        {result.fired.map((x, i) => <p key={i} className="text-[12px] text-ink">{x.message}</p>)}
        {result.errors.map((x) => <p key={x} className="text-[11.5px] text-neg">{x}</p>)}
        {!result.fired.length && !result.errors.length && <p className="text-[12px] text-muted">No rules triggered.</p>}
      </Card>}
      <Card title="New alert">
        <form className="grid gap-2 md:grid-cols-3 xl:grid-cols-6" onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <Select value={t} onChange={(e) => setF({ ...f, rule_type: e.target.value })} aria-label="Alert type" className="md:col-span-2">
            {Object.entries(d?.types ?? {}).map(([k, label]) => <option key={k} value={k}>{label.replace(/ \(params\.[^)]*\)/, "")}</option>)}</Select>
          {NEEDS_TICKER.has(t) && <Input placeholder="Ticker" value={f.ticker} onChange={(e) => setF({ ...f, ticker: e.target.value.toUpperCase() })} required aria-label="Ticker" />}
          {THRESHOLD[t] && <Input inputMode="decimal" placeholder={THRESHOLD[t]} value={f.threshold} onChange={(e) => setF({ ...f, threshold: e.target.value })} required aria-label={THRESHOLD[t]} />}
          {t === "watchlist_move" && <Select value={f.watchlist_id} onChange={(e) => setF({ ...f, watchlist_id: e.target.value })} aria-label="Watchlist">
            <option value="">All watchlists</option>{watchlists.data?.watchlists.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</Select>}
          {t === "portfolio_move" && <Select value={f.portfolio_id} onChange={(e) => setF({ ...f, portfolio_id: e.target.value })} aria-label="Portfolio">
            <option value="">All portfolios</option>{portfolios.data?.portfolios.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select>}
          {t === "economic_release" && <Input placeholder="FRED series, e.g. CPIAUCSL" value={f.series_id} onChange={(e) => setF({ ...f, series_id: e.target.value })} required aria-label="FRED series id" />}
          <label className="flex items-center gap-2 text-[12px] text-muted" title={d?.email_configured ? "" : "Email is not configured"}>
            <input type="checkbox" checked={f.email} disabled={!d?.email_configured} onChange={(e) => setF({ ...f, email: e.target.checked })} /> Also email</label>
          <Button variant="primary" type="submit" loading={busy}><Plus size={12} /> Create</Button>
        </form>
      </Card>
      <Card title="Alert rules" bodyClass="p-0" footer="A rule that fires is quiet for 20 hours before it can fire again. Price moves use the change since the previous close.">
        {d?.rules.length ? d.rules.map((r) => (
          <div key={r.id} className="flex flex-wrap items-center gap-3 border-b border-line-soft px-4 py-2.5 text-[12px] last:border-0">
            <label className="flex items-center gap-1 text-[11px] text-muted"><input type="checkbox" checked={r.active} onChange={(e) => toggle(r, { active: e.target.checked })} /> Active</label>
            <div className="min-w-0 flex-1">
              <div className="text-ink">{r.ticker && <b className="mr-1">{r.ticker}</b>}{r.description.replace(/ \(params\.[^)]*\)/, "")}{r.threshold != null && <span className="num text-accent"> · {r.threshold}</span>}
                {Object.entries(r.params).map(([k, x]) => <span key={k} className="text-faint"> · {k.replace("_", " ")} {String(x)}</span>)}</div>
              <div className="text-[10.5px] text-faint">{r.last_triggered_at ? `Last triggered ${new Date(r.last_triggered_at).toLocaleString()}` : "Not triggered yet"}{r.email ? " · email on" : ""}</div>
            </div>
            <button type="button" aria-label="Delete alert" className="text-faint hover:text-neg" onClick={() => { if (confirm("Delete this alert?")) void run(async () => { await api.del(`/alerts/${r.id}`); setV((x) => x + 1); }); }}><Trash2 size={13} /></button>
          </div>
        )) : <div className="p-4"><Unavailable>No alert rules yet.</Unavailable></div>}
      </Card>
      <Note>Alerts depend on provider data (Yahoo quotes, Finnhub earnings and news, FRED). If a provider is unavailable, the check reports an error instead of firing.</Note>
    </div>
  );
}
