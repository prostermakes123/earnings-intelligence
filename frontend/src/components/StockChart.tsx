import { useEffect, useRef, useState } from "react";
import { Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Card, ErrorBox, compact, num } from "./fi";

interface Bar { date: string; close: number; adj_close: number; volume: number }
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

/** Robinhood-style price chart: colour follows the period's change, dashed baseline, hover crosshair drives the header. */
export function StockChart({ ticker }: { ticker: string }) {
  const [range, setRange] = useState("1d");
  const [hover, setHover] = useState<number | null>(null);
  const chart = useApi<ChartData>(`/markets/chart/${encodeURIComponent(ticker)}?range=${range}`);
  const boxRef = useRef<HTMLDivElement>(null);
  const intraday = range === "1h" || range === "1d";

  // Intraday views refresh each minute (matches the backend cache), only while this chart is on screen.
  useEffect(() => {
    if (!intraday) return;
    const id = window.setInterval(() => { if (boxRef.current?.offsetParent && document.visibilityState === "visible") chart.refetch(); }, 60_000);
    return () => window.clearInterval(id);
  }, [intraday, chart.refetch]); // eslint-disable-line react-hooks/exhaustive-deps

  const rows = chart.data?.prices ?? [];
  const usePrev = (range === "1d" || range === "1w") && chart.data?.previous_close != null;
  const base = usePrev ? chart.data!.previous_close! : rows[0]?.close;
  const point = rows[hover ?? rows.length - 1];
  const change = point && base ? point.close - base : null;
  const up = (rows.at(-1)?.close ?? 0) >= (base ?? 0);
  const color = up ? POS : NEG;
  const label = VIEWS.find((v) => v[1] === range)![2];
  const hi = rows.length ? Math.max(...rows.map((r) => r.close)) : null, lo = rows.length ? Math.min(...rows.map((r) => r.close)) : null;
  const vol = rows.reduce((s, r) => s + (r.volume || 0), 0);
  // 1W: one tick per trading day (first bar of each day) instead of repeated day labels.
  const ticks = range === "1w" ? rows.filter((r, i) => i === 0 || new Date(r.date).toDateString() !== new Date(rows[i - 1].date).toDateString()).map((r) => r.date) : undefined;
  const adjReturn = !chart.data?.intraday && rows.length > 1 ? rows.at(-1)!.adj_close / rows[0].adj_close - 1 : null;

  return (
    <Card title={`${ticker} price`} bodyClass="p-4 pt-0">
      <div ref={boxRef}>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div aria-live="off">
            <div className="num text-[26px] font-semibold leading-tight text-ink">{point ? num(point.close) : "—"}</div>
            <div className="num text-[13px]">
              {change != null && base ? (
                <span style={{ color: change >= 0 ? POS : NEG }}>{change >= 0 ? "+" : "−"}{num(Math.abs(change))} ({change >= 0 ? "+" : "−"}{Math.abs((change / base) * 100).toFixed(2)}%)</span>
              ) : null}
              <span className="ml-2 text-muted">{hover != null && point ? when(point.date, range, true) : label}{usePrev && hover == null ? " · vs previous close" : ""}</span>
            </div>
          </div>
          <div role="group" aria-label="Chart range" className="flex flex-wrap gap-0.5">
            {VIEWS.map(([btn, r]) => (
              <button key={r} type="button" aria-pressed={r === range} onClick={() => { setRange(r); setHover(null); }}
                className={cn("rounded-md px-2.5 py-1 text-[12px] font-semibold transition-colors", r === range ? "text-black" : "text-muted hover:bg-white/[0.06] hover:text-ink")}
                style={r === range ? { background: color } : undefined}>{btn}</button>
            ))}
          </div>
        </div>
        <div className="mt-3 h-[260px]">
          {chart.error ? <ErrorBox message={chart.error} /> : !chart.data ? <div className="skeleton h-full rounded" /> : rows.length < 2 ? (
            <p className="pt-20 text-center text-[13px] text-muted">No price data for this range yet.</p>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={rows} margin={{ top: 8, right: 4, left: 0, bottom: 0 }}
                onMouseMove={(s) => { const i = Number(s?.activeTooltipIndex); setHover(s?.activeTooltipIndex != null && Number.isInteger(i) ? i : null); }} onMouseLeave={() => setHover(null)}>
                <XAxis dataKey="date" tick={axis} axisLine={false} tickLine={false} minTickGap={56} ticks={ticks} tickFormatter={(v) => when(String(v), range)} />
                <YAxis orientation="right" tick={axis} axisLine={false} tickLine={false} width={56} domain={["auto", "auto"]} tickFormatter={(v) => num(Number(v))} />
                <Tooltip content={() => null} cursor={{ stroke: "#9BA0A6", strokeWidth: 1 }} isAnimationActive={false} />
                {base != null && <ReferenceLine y={base} stroke="#5A5F66" strokeDasharray="2 4" />}
                <Line dataKey="close" stroke={color} strokeWidth={2} dot={false} activeDot={{ r: 4, fill: color, stroke: "#000", strokeWidth: 2 }} isAnimationActive={false} />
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
        <p className="mt-2 text-[12px] text-faint">Yahoo Finance, may be delayed. {chart.data?.intraday ? "Regular trading hours only; intraday views refresh every minute." : "Daily closes."}</p>
      </div>
    </Card>
  );
}
