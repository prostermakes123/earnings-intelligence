import { useEffect, useRef, useState } from "react";
import { GitCompareArrows, X } from "lucide-react";
import { Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { searchSymbols, type SymbolHit } from "../lib/symbols";
import type { LiveTick } from "../lib/live";
import { cn } from "../lib/format";
import { Card, ErrorBox, compact, num } from "./fi";

interface Bar { date: string; close: number; adj_close: number; volume: number; session?: "pre" | "regular" | "post" }
interface ChartData { prices: Bar[]; intraday?: boolean; previous_close?: number | null }

// [button, API range, period label]. 1H/1D/1W are intraday bars (regular session); the rest are daily closes.
const VIEWS = [["1H", "1h", "Past hour"], ["1D", "1d", "Latest session"], ["1W", "1w", "Past week"], ["1M", "1mo", "Past month"],
  ["3M", "3mo", "Past 3 months"], ["YTD", "ytd", "Year to date"], ["1Y", "1y", "Past year"], ["5Y", "5y", "Past 5 years"]] as const;
const POS = "#00C805", NEG = "#FF5000";
const axis = { fill: "#9BA0A6", fontSize: 12, fontFamily: "IBM Plex Sans, sans-serif" };

function when(iso: string, range: string, long = false) {
  const d = new Date(iso.length === 10 ? `${iso}T12:00:00` : iso);
  if (range === "1h" || range === "1d") return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", ...(long ? { month: "short", day: "numeric" } : {}) });
  if (range === "1w") return d.toLocaleString(undefined, { month: "short", day: "numeric", ...(long ? { hour: "numeric", minute: "2-digit" } : {}) });
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", ...(long || range === "5y" ? { year: "numeric" } : {}) });
}

function Move({ from, to }: { from: number; to: number }) {
  const d = to - from, sign = d >= 0 ? "+" : "−";
  return <span style={{ color: d >= 0 ? POS : NEG }}>{sign}{num(Math.abs(d))} ({sign}{Math.abs((d / from) * 100).toFixed(2)}%)</span>;
}

const COMPARE_COLORS = ["#8FAFD6", "#F5B700", "#B79CFF"]; // info, warn, violet: never green/red, which mean up/down here
const MAX_COMPARE = 3;
const baseOf = (d: ChartData | undefined, range: string) =>
  (range === "1d" || range === "1w") && d?.previous_close != null ? d.previous_close : d?.prices[0]?.close;
const pctText = (v: number | null | undefined) => v == null ? "—" : `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)}%`;

/** Ticker picker for the compare overlay: debounced all-US symbol search, arrow keys + Enter. */
function ComparePicker({ exclude, onPick, onClose }: { exclude: string[]; onPick: (t: string) => void; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SymbolHit[]>([]);
  const [active, setActive] = useState(0);
  const dq = useDebounced(q.trim(), 250);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let alive = true;
    setActive(0);
    searchSymbols(dq).then((h) => alive && setHits(h.filter((x) => !exclude.includes(x.symbol)))).catch(() => alive && setHits([]));
    return () => { alive = false; };
  }, [dq]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const out = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) onClose(); };
    document.addEventListener("mousedown", out);
    return () => document.removeEventListener("mousedown", out);
  }, [onClose]);
  return (
    <div ref={ref} className="absolute left-0 top-9 z-20 w-72 rounded-lg border border-line bg-raised p-2 shadow-2xl">
      <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Compare with… e.g. NVDA" aria-label="Ticker to compare"
        role="combobox" aria-expanded={hits.length > 0} aria-controls="compare-results" autoComplete="off"
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setActive((i) => Math.min(i + 1, hits.length - 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
          else if (e.key === "Escape") onClose();
          else if (e.key === "Enter") { e.preventDefault(); const t = hits[active]?.symbol ?? (/^[A-Za-z][A-Za-z.\-]{0,9}$/.test(q.trim()) ? q.trim().toUpperCase() : null); if (t && !exclude.includes(t)) onPick(t); }
        }}
        className="h-8 w-full rounded-md border border-line bg-surface px-2.5 text-[12.5px] text-ink placeholder:text-faint focus-ring" />
      {hits.length > 0 && (
        <ul id="compare-results" role="listbox" aria-label="Matching securities" className="mt-1 max-h-60 overflow-y-auto">
          {hits.map((h, i) => (
            <li key={h.symbol} role="option" aria-selected={i === active} onMouseEnter={() => setActive(i)} onMouseDown={(e) => { e.preventDefault(); onPick(h.symbol); }}
              className={cn("flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-[12px]", i === active && "bg-white/[0.06]")}>
              <span className="num font-semibold text-ink">{h.symbol}</span><span className="truncate text-muted">{h.name}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Robinhood-style price chart: colour follows the period's change, dashed baseline, hover crosshair drives the header.
 *  With compared tickers it switches to % change from each stock's own baseline, overlaid on one axis. */
export function StockChart({ ticker, live }: { ticker: string; live?: LiveTick | null }) {
  const [range, setRange] = useState("1d");
  const [hover, setHover] = useState<number | null>(null);
  // Comparisons are remembered per company (localStorage), so reopening a tab restores them.
  const [compare, setCompare] = useState<string[]>(() => { try { return JSON.parse(localStorage.getItem(`fi.compare.${ticker}`) ?? "[]"); } catch { return []; } });
  useEffect(() => { localStorage.setItem(`fi.compare.${ticker}`, JSON.stringify(compare)); }, [ticker, compare]);
  const [picking, setPicking] = useState(false);
  const [others, setOthers] = useState<Record<string, ChartData | { error: string }>>({});
  const [tick, setTick] = useState(0);
  const chart = useApi<ChartData>(`/markets/chart/${encodeURIComponent(ticker)}?range=${range}`);
  const boxRef = useRef<HTMLDivElement>(null);
  const intraday = range === "1h" || range === "1d";

  // Intraday views refresh each minute (matches the backend cache), only while this chart is on screen.
  useEffect(() => {
    if (!intraday) return;
    const id = window.setInterval(() => { if (boxRef.current?.offsetParent && document.visibilityState === "visible") { chart.refetch(); setTick((t) => t + 1); } }, 60_000);
    return () => window.clearInterval(id);
  }, [intraday, chart.refetch]); // eslint-disable-line react-hooks/exhaustive-deps

  const compareKey = compare.join(",");
  useEffect(() => {
    let alive = true;
    for (const t of compare) {
      api.get<ChartData>(`/markets/chart/${encodeURIComponent(t)}?range=${range}`)
        .then((d) => alive && setOthers((o) => ({ ...o, [t]: d })))
        .catch((e: Error) => alive && setOthers((o) => ({ ...o, [t]: { error: e.message } })));
    }
    return () => { alive = false; };
  }, [compareKey, range, tick]); // eslint-disable-line react-hooks/exhaustive-deps

  // Live trades move the end of the line on intraday views. 1D includes extended hours so any trade fits;
  // 1H is regular-session only, so a trade is applied only if it is within 5 minutes of the last bar.
  const raw = chart.data?.prices ?? [];
  const tail = raw.at(-1);
  const applyLive = live && tail && (range === "1d" || (range === "1h" && live.time - Date.parse(tail.date) < 5 * 60_000)) && live.time > Date.parse(tail.date);
  const rows = applyLive ? [...raw.slice(0, -1), { ...tail!, close: live!.price }] : raw;
  const usePrev = (range === "1d" || range === "1w") && chart.data?.previous_close != null;
  const base = baseOf(chart.data ?? undefined, range);
  const point = rows[hover ?? rows.length - 1];
  const change = point && base ? point.close - base : null;
  const up = (rows.at(-1)?.close ?? 0) >= (base ?? 0);
  const color = up ? POS : NEG;
  // Market closed (latest bar > 30 min old): say which session the intraday views show instead of "Past hour".
  const lastAt = rows.at(-1) ? Date.parse(rows.at(-1)!.date) : null;
  const closed = lastAt != null && !live && Date.now() - lastAt > 30 * 60_000;
  const day = lastAt ? new Date(lastAt).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" }) : "";
  const label = closed && range === "1h" ? `Last trading hour, ${day}` : closed && range === "1d" ? `${day} session` : VIEWS.find((v) => v[1] === range)![2];
  const hi = rows.length ? Math.max(...rows.map((r) => r.close)) : null, lo = rows.length ? Math.min(...rows.map((r) => r.close)) : null;
  const vol = rows.reduce((s, r) => s + (r.volume || 0), 0);
  // 1W: one tick per trading day (first bar of each day) instead of repeated day labels.
  const ticks = range === "1w" ? rows.filter((r, i) => i === 0 || new Date(r.date).toDateString() !== new Date(rows[i - 1].date).toDateString()).map((r) => r.date) : undefined;
  // 1D extended hours: shade each pre-market / after-hours stretch; header splits regular-session vs extended move.
  const areas: { x1: string; x2: string }[] = [];
  rows.forEach((r, i) => {
    if (!r.session || r.session === "regular") return;
    if (i > 0 && rows[i - 1].session === r.session) areas[areas.length - 1].x2 = r.date; else areas.push({ x1: r.date, x2: r.date });
  });
  const SESSION = { pre: "Pre-market", post: "After hours" } as const;
  const last = rows.at(-1), lastRegular = [...rows].reverse().find((r) => !r.session || r.session === "regular");
  const extended = hover == null && last?.session && last.session !== "regular" && lastRegular && base ? last : null;
  const adjReturn = !chart.data?.intraday && rows.length > 1 ? rows.at(-1)!.adj_close / rows[0].adj_close - 1 : null;

  // Compare mode: one row per main-ticker bar; each series is % change from its own baseline (keys v0..vN, tickers can contain dots).
  const comparing = compare.length > 0;
  const series: { t: string; color: string; data?: ChartData; error?: string }[] = [{ t: ticker, color, data: chart.data ?? undefined }, ...compare.map((t, i) => {
    const d = others[t]; return { t, color: COMPARE_COLORS[i], data: d && "prices" in d ? d : undefined, error: d && "error" in d ? d.error : undefined };
  })];
  const merged: Record<string, string | number | null>[] = comparing ? rows.map((r) => {
    const row: Record<string, string | number | null> = { date: r.date };
    series.forEach((s, i) => {
      const b = baseOf(s.data, range), c = i === 0 ? r.close : s.data?.prices.find((p) => p.date === r.date)?.close;
      row[`v${i}`] = b && c != null ? (c / b - 1) * 100 : null;
    });
    return row;
  }) : (rows as unknown as Record<string, string | number | null>[]);
  const hoverRow = comparing ? merged[hover ?? merged.length - 1] : null;
  // Latest value per series even if its last bar's timestamp isn't in the main series.
  const lastPct = (i: number) => { const s = series[i], b = baseOf(s.data, range), c = s.data?.prices.at(-1)?.close; return b && c != null ? (c / b - 1) * 100 : null; };

  return (
    <Card bodyClass="p-4">
      <div ref={boxRef}>
        <div className="relative mb-2 flex flex-wrap items-center gap-2">
          <h2 className="font-display text-[15px] font-semibold text-ink">{ticker} price</h2>
          {compare.map((t, i) => (
            <span key={t} className="inline-flex items-center gap-1 rounded-full border py-0.5 pl-2 pr-1 text-[12px] text-ink" style={{ borderColor: COMPARE_COLORS[i] }}>
              <span className="h-2 w-2 rounded-full" style={{ background: COMPARE_COLORS[i] }} />
              <span className="num font-semibold">{t}</span>
              <button type="button" aria-label={`Stop comparing ${t}`} onClick={() => { setCompare((c) => c.filter((x) => x !== t)); setOthers(({ [t]: _, ...o }) => o); }}
                className="inline-flex h-5 w-5 items-center justify-center rounded-full text-faint hover:bg-white/[0.08] hover:text-ink"><X size={11} /></button>
            </span>
          ))}
          {compare.length < MAX_COMPARE && (
            <button type="button" onClick={() => setPicking((p) => !p)} aria-expanded={picking}
              className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1 text-[12px] font-medium text-muted transition-colors hover:border-faint hover:text-ink">
              <GitCompareArrows size={12} /> Compare
            </button>
          )}
          {picking && <ComparePicker exclude={[ticker, ...compare]} onClose={() => setPicking(false)}
            onPick={(t) => { setCompare((c) => [...c, t]); setPicking(false); setHover(null); }} />}
        </div>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div aria-live="off">
            <div className="num text-[26px] font-semibold leading-tight text-ink">{point ? num(point.close) : "—"}</div>
            <div className="num text-[13px]">
              {extended ? <Move from={base!} to={lastRegular!.close} /> : change != null && base ? <Move from={base} to={point!.close} /> : null}
              <span className="ml-2 text-muted">{hover != null && point ? `${when(point.date, range, true)}${point.session && point.session !== "regular" ? ` · ${SESSION[point.session]}` : ""}` : extended ? "Regular session" : label}{usePrev && hover == null ? " · vs previous close" : ""}</span>
            </div>
            {extended && <div className="num text-[13px]"><Move from={lastRegular!.close} to={extended.close} /><span className="ml-2 text-muted">{SESSION[extended.session as "pre" | "post"]}</span></div>}
          </div>
          <div role="group" aria-label="Chart range" className="flex flex-wrap gap-0.5">
            {VIEWS.map(([btn, r]) => (
              <button key={r} type="button" aria-pressed={r === range} onClick={() => { setRange(r); setHover(null); }}
                className={cn("rounded-md px-2.5 py-1 text-[12px] font-semibold transition-colors", r === range ? "text-black" : "text-muted hover:bg-white/[0.06] hover:text-ink")}
                style={r === range ? { background: color } : undefined}>{btn}</button>
            ))}
          </div>
        </div>
        {comparing && (
          <ul aria-label="Change over the period" className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[12.5px]">
            {series.map((s, i) => (
              <li key={s.t} className="flex items-center gap-1.5">
                <span className="h-0.5 w-3 rounded" style={{ background: s.color }} />
                <span className="num font-semibold text-ink">{s.t}</span>
                {s.error ? <span className="text-neg" title={s.error}>unavailable</span> : !s.data ? <span className="text-faint">loading…</span> : (() => {
                  const v = hover != null ? (hoverRow?.[`v${i}`] as number | null) : lastPct(i);
                  return <span className="num" style={{ color: v == null ? undefined : v >= 0 ? POS : NEG }}>{pctText(v)}</span>;
                })()}
              </li>
            ))}
          </ul>
        )}
        <div className="mt-3 h-[260px]">
          {chart.error ? <ErrorBox message={chart.error} /> : !chart.data ? <div className="skeleton h-full rounded" /> : rows.length < 2 ? (
            <p className="pt-20 text-center text-[13px] text-muted">No price data for this range yet.</p>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={merged} margin={{ top: 8, right: 4, left: 0, bottom: 0 }}
                onMouseMove={(s) => { const i = Number(s?.activeTooltipIndex); setHover(s?.activeTooltipIndex != null && Number.isInteger(i) ? i : null); }} onMouseLeave={() => setHover(null)}>
                <XAxis dataKey="date" tick={axis} axisLine={false} tickLine={false} minTickGap={56} ticks={ticks} tickFormatter={(v) => when(String(v), range)} />
                <YAxis orientation="right" tick={axis} axisLine={false} tickLine={false} width={56} domain={["auto", "auto"]}
                  tickFormatter={(v) => comparing ? `${Number.isInteger(Number(v)) ? Number(v) : Number(v).toFixed(1)}%` : num(Number(v))} />
                {areas.map((a) => <ReferenceArea key={a.x1} x1={a.x1} x2={a.x2} fill="#FFFFFF" fillOpacity={0.035} stroke="none" ifOverflow="hidden" />)}
                <Tooltip content={() => null} cursor={{ stroke: "#9BA0A6", strokeWidth: 1 }} isAnimationActive={false} />
                {comparing ? <ReferenceLine y={0} stroke="#5A5F66" strokeDasharray="2 4" /> : base != null && <ReferenceLine y={base} stroke="#5A5F66" strokeDasharray="2 4" />}
                {comparing ? series.map((s, i) => (
                  <Line key={s.t} dataKey={`v${i}`} name={s.t} stroke={s.color} strokeWidth={i === 0 ? 2 : 1.6} dot={false} connectNulls
                    activeDot={{ r: 3.5, fill: s.color, stroke: "#000", strokeWidth: 2 }} isAnimationActive={false} />
                )) : (
                  <Line dataKey="close" stroke={color} strokeWidth={2} dot={false} activeDot={{ r: 4, fill: color, stroke: "#000", strokeWidth: 2 }} isAnimationActive={false} />
                )}
              </LineChart>
            </ResponsiveContainer>
          )}
        </div>
        {rows.length > 1 && (
          <dl className="mt-3 grid grid-cols-2 gap-3 border-t border-line-soft pt-3 text-[12px] sm:grid-cols-4">
            <div><dt className="text-muted">{usePrev ? "Previous close" : "Period open"}</dt><dd className="num text-[13px] text-ink">{num(base)}</dd></div>
            <div><dt className="text-muted">Period high</dt><dd className="num text-[13px] text-ink">{num(hi)}</dd></div>
            <div><dt className="text-muted">Period low</dt><dd className="num text-[13px] text-ink">{num(lo)}</dd></div>
            <div><dt className="text-muted">{adjReturn != null ? "Total return (with dividends)" : "Volume"}</dt>
              <dd className="num text-[13px] text-ink">{adjReturn != null ? `${adjReturn >= 0 ? "+" : ""}${(adjReturn * 100).toFixed(1)}%` : compact(vol)}</dd></div>
          </dl>
        )}
        <p className="mt-2 text-[12px] text-faint">Yahoo Finance, may be delayed. {range === "1d" ? "Shaded areas are pre-market and after-hours trading; refreshes every minute." : chart.data?.intraday ? "Regular trading hours only; refreshes every minute." : "Daily closes."}
          {closed && " Market closed: showing the latest session. Overnight (24-hour market) trading isn't included, so brokers that offer it can show a different price right now."}
          {comparing && ` Compare lines show % change from each stock's own ${usePrev ? "previous close" : "start of the period"}; stats below are for ${ticker}.`}</p>
      </div>
    </Card>
  );
}
