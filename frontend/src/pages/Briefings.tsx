import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Sparkles } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Button, PageHeader } from "../components/ui";
import { Card, Change, ErrorBox, Note, Unavailable, money, num, useAction } from "../components/fi";

type Quote = { symbol: string; label?: string; name?: string; price?: number | null; change_pct?: number | null; error?: string };
type Link_ = { headline: string; source: string; url: string; published_at: string; ticker?: string };
type Cmp = { status: string; actual?: number | null; estimate?: number | null };
type Indicator = { series_id: string; label: string; unit: string; date: string; value: number; previous_value: number | null };
interface Briefing { id: number; briefing_date: string; trigger: string; created_at: string; generated_at: string; errors: string[];
  ai_summary?: { summary: string; highlights: string[]; watch_today: string[]; model: string; label: string };
  sections: {
    market: Quote[] | null; headlines: Link_[] | null; watchlist: Quote[] | null; developments: Link_[] | null;
    earnings: { recent: { ticker: string; company: string; earnings_date: string; expectations?: { eps?: Cmp; revenue?: Cmp } }[];
      upcoming_megacap: { ticker: string; company: string; earnings_date: string }[]; upcoming_watchlist: { symbol: string; date: string; hour: string }[] } | null;
    macro: { recent_releases: Indicator[]; rates: Indicator[] } | null;
    portfolio: { portfolios: number; total_value: number; day_change: number | null; total_return_pct: number | null } | null;
    upcoming: { economic_releases: { date: string; release: string }[]; economic_calendar_note: string | null } | null;
  } }

const Section = ({ title, children, empty }: { title: string; children: ReactNode; empty: boolean }) => (
  <Card title={title}>{empty ? <Unavailable>Nothing to report.</Unavailable> : children}</Card>
);
const Links = ({ rows }: { rows: Link_[] }) => (
  <ul className="space-y-1.5">{rows.map((a) => (
    <li key={a.url + a.headline} className="text-[12px]">{a.ticker && <b className="mr-1 text-ink">{a.ticker}</b>}
      <a href={a.url} target="_blank" rel="noreferrer" className="text-ink hover:text-accent">{a.headline}</a>
      <span className="text-faint"> · {a.source} · {new Date(a.published_at).toLocaleString()}</span></li>
  ))}</ul>
);

export default function Briefings() {
  const list = useApi<{ briefings: { id: number; briefing_date: string; trigger: string; created_at: string }[]; schedule: { enabled: boolean; hour_utc: number } }>("/briefings");
  const [id, setId] = useState<number | null>(null);
  const [b, setB] = useState<Briefing | null>(null);
  const { busy, error, run } = useAction();
  const load = useAction();
  useEffect(() => { if (id == null && list.data?.briefings[0]) setId(list.data.briefings[0].id); }, [list.data, id]);
  useEffect(() => { if (id != null) void load.run(async () => setB(await api.get<Briefing>(`/briefings/${id}`))); }, [id, load.run]);
  const s = b?.sections;
  const schedule = list.data?.schedule;
  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="System" title="Daily Briefings" description="A snapshot of markets, your watchlist and portfolio, earnings, news and macro data, with an optional AI summary."
        actions={<Button variant="primary" size="sm" loading={busy} onClick={() => void run(async () => { const x = await api.post<Briefing>("/briefings/generate"); setB(x); setId(x.id); list.refetch(); })}>
          <Sparkles size={13} /> Generate now</Button>} />
      {schedule && <p className="text-[12px] text-muted">{schedule.enabled ? `Generated automatically once a day after ${String(schedule.hour_utc).padStart(2, "0")}:00 UTC while the backend is running.` : "Scheduled briefings are disabled (ECI_AUTOMATION=0)."}</p>}
      <ErrorBox message={error ?? load.error ?? list.error} />
      {busy && <Note>Collecting market data, news, earnings and macro indicators. This takes 20–60 seconds.</Note>}
      <div className="grid gap-4 xl:grid-cols-[200px_minmax(0,1fr)]">
        <Card title="History" bodyClass="p-2">
          <div className="max-h-[70vh] space-y-0.5 overflow-y-auto">{list.data?.briefings.length ? list.data.briefings.map((x) => (
            <button key={x.id} type="button" onClick={() => setId(x.id)} className={cn("block w-full rounded-md px-2 py-1.5 text-left text-[12px]", x.id === id ? "bg-accent/10 text-ink" : "text-muted hover:bg-white/[0.04]")}>
              {x.briefing_date}<span className="ml-1 text-[10.5px] text-faint">{new Date(x.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · {x.trigger}</span></button>
          )) : <p className="p-2 text-[11.5px] text-faint">No briefings yet.</p>}</div>
        </Card>
        {!b || !s ? (load.busy ? <div className="skeleton h-96 rounded-lg" /> : <Unavailable>Generate a briefing to see today's summary.</Unavailable>) : (
          <div className="space-y-4">
            {b.ai_summary && (
              <Card title="Summary" subtitle={`${b.ai_summary.label} · ${b.ai_summary.model}`}>
                <p className="text-[13px] leading-relaxed text-ink">{b.ai_summary.summary}</p>
                {(b.ai_summary.highlights?.length ?? 0) > 0 && <ul className="mt-2 list-disc pl-4 text-[12px] text-muted">{b.ai_summary.highlights.map((h, i) => <li key={i}>{h}</li>)}</ul>}
                {(b.ai_summary.watch_today?.length ?? 0) > 0 && <p className="mt-2 text-[12px] text-muted"><b className="text-ink">Watch today: </b>{b.ai_summary.watch_today.join(" · ")}</p>}
              </Card>
            )}
            <div className="grid gap-4 xl:grid-cols-2">
              <Section title="Markets" empty={!s.market?.length}>
                <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[12px]">{s.market?.map((q) => (
                  <div key={q.symbol} className="flex justify-between"><span className="text-muted">{q.label ?? q.symbol}</span>
                    {q.error ? <span className="text-faint">n/a</span> : <span className="num">{num(q.price, 2)} <Change value={q.change_pct} /></span>}</div>))}</div>
              </Section>
              <Section title="Portfolio" empty={!s.portfolio?.portfolios}>
                {s.portfolio && <div className="space-y-1 text-[12px]"><div className="flex justify-between"><span className="text-muted">Total value</span><span className="num text-ink">{money(s.portfolio.total_value)}</span></div>
                  <div className="flex justify-between"><span className="text-muted">Day change</span><span className="num">{money(s.portfolio.day_change)}</span></div>
                  <div className="flex justify-between"><span className="text-muted">Total return</span><Change value={s.portfolio.total_return_pct} /></div>
                  <Link to="/portfolio" className="text-[11px] text-accent">Open portfolio</Link></div>}
              </Section>
              <Section title="Watchlist movers" empty={!s.watchlist?.length}>
                <div className="space-y-1 text-[12px]">{s.watchlist?.slice(0, 10).map((q) => (
                  <div key={q.symbol} className="flex justify-between"><span><b className="text-ink">{q.symbol}</b> <span className="text-muted">{q.name}</span></span><span className="num">{money(q.price)} <Change value={q.change_pct} /></span></div>))}</div>
              </Section>
              <Section title="Earnings" empty={!s.earnings || (!s.earnings.recent.length && !s.earnings.upcoming_megacap.length && !s.earnings.upcoming_watchlist.length)}>
                {s.earnings && <div className="space-y-2 text-[12px]">
                  {s.earnings.recent.length > 0 && <div><div className="label mb-0.5">Reported in the last week</div>{s.earnings.recent.map((e) => (
                    <div key={e.ticker + e.earnings_date}><b className="text-ink">{e.ticker}</b> <span className="text-muted">{e.earnings_date} · EPS {e.expectations?.eps?.status ?? "—"} · revenue {e.expectations?.revenue?.status ?? "—"}</span></div>))}</div>}
                  {s.earnings.upcoming_megacap.length > 0 && <div><div className="label mb-0.5">Upcoming mega-caps</div>{s.earnings.upcoming_megacap.map((e) => (
                    <div key={e.ticker + e.earnings_date}><b className="text-ink">{e.ticker}</b> <span className="text-muted">{e.earnings_date}</span></div>))}</div>}
                  {s.earnings.upcoming_watchlist.length > 0 && <div><div className="label mb-0.5">Watchlist reporting this week</div>{s.earnings.upcoming_watchlist.map((e) => (
                    <div key={e.symbol + e.date}><b className="text-ink">{e.symbol}</b> <span className="text-muted">{e.date} {e.hour}</span></div>))}</div>}
                </div>}
              </Section>
              <Section title="Macro" empty={!s.macro}>
                {s.macro && <div className="space-y-1 text-[12px]">{[...s.macro.recent_releases, ...s.macro.rates].map((i) => (
                  <div key={i.series_id} className="flex justify-between gap-2"><span className="text-muted">{i.label} <span className="text-faint">({i.date})</span></span>
                    <span className="num text-ink">{num(i.value, 2)} {i.unit}</span></div>))}</div>}
              </Section>
              <Section title="Upcoming economic releases" empty={!s.upcoming || (!s.upcoming.economic_releases.length && !s.upcoming.economic_calendar_note)}>
                {s.upcoming?.economic_calendar_note ? <p className="text-[12px] text-faint">{s.upcoming.economic_calendar_note}</p> : (
                  <div className="space-y-0.5 text-[12px]">{s.upcoming?.economic_releases.map((r) => <div key={r.date + r.release} className="flex justify-between"><span className="text-ink">{r.release}</span><span className="num text-faint">{r.date}</span></div>)}</div>)}
              </Section>
            </div>
            <Section title="Top headlines (last 24 hours)" empty={!s.headlines?.length}><Links rows={s.headlines ?? []} /></Section>
            <Section title="Watchlist company news" empty={!s.developments?.length}><Links rows={s.developments ?? []} /></Section>
            {b.errors.length > 0 && <Note>Parts unavailable: {b.errors.join("; ")}</Note>}
            <Note>Generated {new Date(b.generated_at ?? b.created_at).toLocaleString()} ({b.trigger}). Market data may be delayed.</Note>
          </div>
        )}
      </div>
    </div>
  );
}
