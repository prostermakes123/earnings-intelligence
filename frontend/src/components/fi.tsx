import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { AlertTriangle, ArrowDown, ArrowUp, Columns3, Search } from "lucide-react";
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { cn } from "../lib/format";
import { ChartTooltip } from "./charts";

// ---------------------------------------------------------------- formatting
// Conventions: "frac" values are decimals (0.05 = 5%); "pts" values are already percentages (5 = 5%).

const dash = "—";
const bad = (v: unknown): v is null | undefined => v === null || v === undefined || (typeof v === "number" && !Number.isFinite(v));

export function money(v: number | null | undefined, digits = 2, currency = "USD"): string {
  if (bad(v)) return dash;
  return v.toLocaleString(undefined, { style: "currency", currency, minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function compact(v: number | null | undefined, prefix = ""): string {
  if (bad(v)) return dash;
  const a = Math.abs(v);
  const [d, s] = a >= 1e12 ? [1e12, "T"] : a >= 1e9 ? [1e9, "B"] : a >= 1e6 ? [1e6, "M"] : a >= 1e3 ? [1e3, "K"] : [1, ""];
  return `${v < 0 ? "-" : ""}${prefix}${(a / d).toFixed(a >= 1e3 ? 2 : 0)}${s}`;
}

export function frac(v: number | null | undefined, digits = 2, signed = false): string {
  if (bad(v)) return dash;
  return `${signed && v > 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`;
}

export function pts(v: number | null | undefined, digits = 1, signed = false): string {
  if (bad(v)) return dash;
  return `${signed && v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
}

export function num(v: number | null | undefined, digits = 2): string {
  if (bad(v)) return dash;
  return v.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function tone(v: number | null | undefined): string {
  if (bad(v) || v === 0) return "text-muted";
  return v > 0 ? "text-pos" : "text-neg";
}

export function Change({ value, kind = "frac", digits = 2 }: { value: number | null | undefined; kind?: "frac" | "pts"; digits?: number }) {
  return <span className={cn("num", tone(value))}>{kind === "frac" ? frac(value, digits, true) : pts(value, digits, true)}</span>;
}

// ---------------------------------------------------------------- layout pieces

export function Card({ title, subtitle, action, children, className, footer, bodyClass }: {
  title?: ReactNode; subtitle?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; footer?: ReactNode; bodyClass?: string;
}) {
  return (
    <section className={cn("panel overflow-hidden", className)}>
      {(title || action) && (
        <header className="flex items-start justify-between gap-3 px-4 pb-1 pt-3.5">
          <div className="min-w-0">
            {title && <h2 className="font-display text-[15px] font-semibold text-ink">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-[12px] text-muted">{subtitle}</p>}
          </div>
          {action && <div className="flex shrink-0 items-center gap-2">{action}</div>}
        </header>
      )}
      <div className={cn("p-4", bodyClass)}>{children}</div>
      {footer && <footer className="border-t border-line-soft px-4 py-2 text-[12px] leading-relaxed text-faint">{footer}</footer>}
    </section>
  );
}

export function Unavailable({ children }: { children: ReactNode }) {
  return <p className="py-4 text-center text-[13px] text-muted">{children}</p>;
}

export function ErrorBox({ message }: { message: string | null | undefined }) {
  if (!message) return null;
  return (
    <div role="alert" className="flex items-start gap-2 rounded-md border border-neg/30 bg-neg/[0.06] px-3 py-2 text-[12px] text-neg">
      <AlertTriangle size={13} className="mt-0.5 shrink-0" /> <span>{message}</span>
    </div>
  );
}

export function Note({ children }: { children: ReactNode }) {
  return <p className="max-w-[80ch] text-[12px] leading-relaxed text-faint">{children}</p>;
}

export function Metric({ label, value, sub, valueClass }: { label: string; value: ReactNode; sub?: ReactNode; valueClass?: string }) {
  return (
    <div className="min-w-0">
      <div className="label truncate">{label}</div>
      <div className={cn("figure mt-0.5 text-[21px] leading-tight text-ink", valueClass)}>{value}</div>
      {sub && <div className="mt-0.5 text-[12px] text-muted">{sub}</div>}
    </div>
  );
}

/** Runs an async action with loading/error state. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, setError, run };
}

/** State persisted in localStorage (personal UI preferences only). */
export function useStored<T>(key: string, initial: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(key);
      return raw ? (JSON.parse(raw) as T) : initial;
    } catch {
      return initial;
    }
  });
  useEffect(() => {
    localStorage.setItem(key, JSON.stringify(value));
  }, [key, value]);
  return [value, setValue] as const;
}

// ---------------------------------------------------------------- data table

export interface Column<T> {
  key: string;
  label: string;
  render?: (row: T) => ReactNode;
  value?: (row: T) => number | string | null | undefined;
  align?: "left" | "right";
  hidden?: boolean;
}

export function DataTable<T>({ rows, columns, rowKey, storageKey, searchText, initialSort, empty = "No rows", maxHeight, onRowClick, toolbar }: {
  rows: T[]; columns: Column<T>[]; rowKey: (row: T) => string | number; storageKey?: string; searchText?: (row: T) => string;
  initialSort?: { key: string; dir: "asc" | "desc" }; empty?: string; maxHeight?: number; onRowClick?: (row: T) => void; toolbar?: ReactNode;
}) {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState(initialSort ?? null);
  const [hidden, setHidden] = useStored<string[]>(`fi.cols.${storageKey ?? "default"}`, columns.filter((c) => c.hidden).map((c) => c.key));
  const [chooser, setChooser] = useState(false);
  const visible = columns.filter((c) => !hidden.includes(c.key));
  const shown = useMemo(() => {
    let out = rows;
    if (query && searchText) out = out.filter((r) => searchText(r).toLowerCase().includes(query.toLowerCase()));
    if (sort) {
      const col = columns.find((c) => c.key === sort.key);
      const get = col?.value ?? ((r: T) => (r as Record<string, unknown>)[sort.key] as number | string | null);
      out = [...out].sort((a, b) => {
        const x = get(a), y = get(b);
        if (x === null || x === undefined) return 1;
        if (y === null || y === undefined) return -1;
        const cmp = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
        return sort.dir === "asc" ? cmp : -cmp;
      });
    }
    return out;
  }, [rows, query, sort, columns, searchText]);

  return (
    <div>
      {(searchText || storageKey || toolbar) && (
        <div className="flex flex-wrap items-center gap-2 border-b border-line-soft px-3 py-2">
          {searchText && (
            <label className="flex items-center gap-1.5 rounded-md border border-line bg-base/50 px-2 py-1 text-[12px]">
              <Search size={12} className="text-faint" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search" aria-label="Search table"
                className="w-40 bg-transparent text-ink placeholder:text-faint focus:outline-none" />
            </label>
          )}
          {toolbar}
          <span aria-live="polite" className="ml-auto text-[12px] text-faint">{shown.length} rows</span>
          {storageKey && (
            <div className="relative">
              <button type="button" onClick={() => setChooser((v) => !v)} className="flex items-center gap-1 rounded-md border border-line px-2 py-1 text-[12px] text-muted hover:text-ink">
                <Columns3 size={12} /> Columns
              </button>
              {chooser && (
                <div className="absolute right-0 z-20 mt-1 max-h-72 w-52 overflow-y-auto rounded-md border border-line bg-surface p-2 shadow-xl">
                  {columns.map((c) => (
                    <label key={c.key} className="flex items-center gap-2 py-0.5 text-[12px] text-muted">
                      <input type="checkbox" checked={!hidden.includes(c.key)}
                        onChange={() => setHidden(hidden.includes(c.key) ? hidden.filter((k) => k !== c.key) : [...hidden, c.key])} />
                      {c.label}
                    </label>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
      <div className="overflow-auto" style={maxHeight ? { maxHeight } : undefined}>
        <table className="w-full text-left text-[13px]">
          <thead className="sticky top-0 z-10 bg-surface">
            <tr className="border-b border-line text-[12px] text-muted">
              {visible.map((c) => (
                <th key={c.key} aria-sort={sort?.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : undefined} className={cn("whitespace-nowrap px-3 py-2 font-medium", c.align === "right" && "text-right")}>
                  <button type="button" className="inline-flex items-center gap-1 hover:text-ink"
                    onClick={() => setSort((s) => (s?.key === c.key ? { key: c.key, dir: s.dir === "asc" ? "desc" : "asc" } : { key: c.key, dir: "desc" }))}>
                    {c.label}
                    {sort?.key === c.key && (sort.dir === "asc" ? <ArrowUp size={10} /> : <ArrowDown size={10} />)}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <tr key={rowKey(row)} onClick={onRowClick ? () => onRowClick(row) : undefined}
                tabIndex={onRowClick ? 0 : undefined}
                onKeyDown={onRowClick ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onRowClick(row); } } : undefined}
                className={cn("border-b border-line-soft last:border-0 row-hover", onRowClick && "cursor-pointer focus-visible:bg-white/[0.04]")}>
                {visible.map((c) => (
                  <td key={c.key} className={cn("whitespace-nowrap px-3 py-1.5", c.align === "right" && "num text-right")}>
                    {c.render ? c.render(row) : String((row as Record<string, unknown>)[c.key] ?? dash)}
                  </td>
                ))}
              </tr>
            ))}
            {shown.length === 0 && (
              <tr><td colSpan={visible.length} className="px-3 py-6 text-center text-muted">{empty}</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- charts

// First series is the house green; the rest stay clear of the loss colour.
export const PALETTE = ["#00C805", "#8FAFD6", "#F5B700", "#A493D6", "#6FBFA8", "#D58BB0", "#9BA0A6", "#5BE35E"];
// ISO dates on axes read as "Dec 3" (or "Dec 2025" across years); anything else is left as is.
const shortDate = (v: unknown) => {
  const s = String(v);
  if (!/^\d{4}-\d{2}-\d{2}/.test(s)) return s;
  const d = new Date(s.length === 10 ? `${s}T12:00:00` : s);
  return d.toLocaleDateString(undefined, d.getFullYear() === new Date().getFullYear() ? { month: "short", day: "numeric" } : { month: "short", year: "numeric" });
};
const axis = { fill: "#9BA0A6", fontSize: 11.5, fontFamily: "IBM Plex Sans, sans-serif" };

export function LineChartSimple({ data, xKey = "date", series, height = 260, yFormat = (v: number) => String(v), zero = false, legend = true }: {
  data: Record<string, unknown>[]; xKey?: string; series: { key: string; name: string; color?: string; dashed?: boolean; width?: number }[];
  height?: number; yFormat?: (v: number) => string; zero?: boolean; legend?: boolean;
}) {
  if (!data.length) return <Unavailable>No data to chart.</Unavailable>;
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 6, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid stroke="#1A1C1F" strokeDasharray="3 4" vertical={false} />
          <XAxis dataKey={xKey} tick={axis} axisLine={false} tickLine={false} minTickGap={40} tickFormatter={shortDate} />
          <YAxis tick={axis} axisLine={false} tickLine={false} width={64} domain={["auto", "auto"]} tickFormatter={(v) => yFormat(Number(v))} />
          <Tooltip content={<ChartTooltip formatter={(v: number) => yFormat(Number(v))} />} />
          {zero && <ReferenceLine y={0} stroke="#3A3E43" strokeDasharray="2 3" />}
          {legend && series.length > 1 && <Legend wrapperStyle={{ fontSize: 12, color: "#9BA0A6" }} />}
          {series.map((s, i) => (
            <Line key={s.key} dataKey={s.key} name={s.name} stroke={s.color ?? PALETTE[i % PALETTE.length]} dot={false} strokeWidth={s.width ?? 1.7}
              strokeDasharray={s.dashed ? "4 4" : undefined} isAnimationActive={false} connectNulls />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function Bar({ value, max, color = "#00C805" }: { value: number; max: number; color?: string }) {
  const width = max > 0 ? Math.max(0, Math.min(100, (Math.abs(value) / max) * 100)) : 0;
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.05]">
      <div className="h-full rounded-full" style={{ width: `${width}%`, background: color }} />
    </div>
  );
}

// ---------------------------------------------------------------- AI provenance

export const KIND_LABEL: Record<string, { label: string; cls: string }> = {
  verified_data: { label: "Verified data", cls: "border-accent/40 text-accent" },
  third_party_reporting: { label: "Third-party reporting", cls: "border-info/40 text-info" },
  ai_interpretation: { label: "AI interpretation", cls: "border-warn/40 text-warn" },
  hypothetical: { label: "Hypothetical", cls: "border-dashed border-line text-muted" },
};

export function KindBadge({ kind }: { kind: string }) {
  const k = KIND_LABEL[kind] ?? { label: kind, cls: "border-line text-muted" };
  return <span className={cn("rounded-sm border px-1.5 py-0.5 text-[12px] font-medium", k.cls)}>{k.label}</span>;
}

export interface ResearchSource { id: string; kind: string; title: string; url: string | null; provider: string; as_of: string | null }
export interface ResearchAnswer {
  title: string; summary: string; model: string; generated_at: string; tickers: string[];
  sections: { heading: string; kind: string; content: string; source_ids: string[]; validation_note?: string }[];
  limitations: string[]; follow_up_questions: string[]; sources: ResearchSource[];
}

export function ResearchAnswerView({ answer, onFollowUp }: { answer: ResearchAnswer; onFollowUp?: (q: string) => void }) {
  return (
    <div className="space-y-3">
      <div>
        <h3 className="text-[15px] font-semibold text-ink">{answer.title}</h3>
        <p className="mt-1 text-[13px] leading-relaxed text-muted">{answer.summary}</p>
      </div>
      {answer.sections.map((s, i) => (
        <div key={i} className="rounded-md border border-line-soft bg-base/40 p-3">
          <div className="mb-1.5 flex flex-wrap items-center gap-2">
            <KindBadge kind={s.kind} />
            <span className="text-[12.5px] font-semibold text-ink">{s.heading}</span>
            {s.source_ids.map((id) => <a key={id} href={`#src-${id}`} className="num text-[12px] text-accent hover:underline">[{id}]</a>)}
          </div>
          <div className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-ink/90">{s.content}</div>
          {s.validation_note && <div className="mt-1 text-[12px] text-warn">{s.validation_note}</div>}
        </div>
      ))}
      {answer.limitations.length > 0 && (
        <div className="text-[12px] text-muted"><span className="font-medium text-ink">Limitations: </span>{answer.limitations.join(" ")}</div>
      )}
      <details className="rounded-md border border-line-soft p-2 text-[12px]" open>
        <summary className="cursor-pointer text-muted">Sources ({answer.sources.length})</summary>
        <ul className="mt-1.5 space-y-1">
          {answer.sources.map((s) => (
            <li key={s.id} id={`src-${s.id}`} className="flex flex-wrap items-center gap-1.5">
              <span className="num text-faint">[{s.id}]</span>
              <KindBadge kind={s.kind} />
              {s.url ? <a href={s.url} target="_blank" rel="noreferrer" className="text-accent hover:underline">{s.title}</a> : <span className="text-ink">{s.title}</span>}
              <span className="text-faint">· {s.provider}{s.as_of ? ` · ${s.as_of.slice(0, 10)}` : ""}</span>
            </li>
          ))}
        </ul>
      </details>
      {onFollowUp && answer.follow_up_questions.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {answer.follow_up_questions.map((q) => (
            <button key={q} type="button" onClick={() => onFollowUp(q)} className="rounded-full border border-line px-2.5 py-1 text-[12px] text-muted hover:border-accent/50 hover:text-ink">{q}</button>
          ))}
        </div>
      )}
      <Note>Generated by {answer.model} at {new Date(answer.generated_at).toLocaleString()}. Figures should be checked against the linked sources.</Note>
    </div>
  );
}
