import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowDown, ArrowUp, ArrowUpDown, Filter, Search } from "lucide-react";
import type { CompanyRow } from "../lib/types";
import { cn, fmtDate, fmtScore, scoreColor } from "../lib/format";
import { Badge, Confidence, Delta, DirectionBadge, EmptyState, Input, Select } from "./ui";

type SortKey = "score" | "delta" | "date" | "confidence" | "ticker";
type SortDir = "asc" | "desc";

const PRESETS: { value: string; label: string; key: SortKey; dir: SortDir }[] = [
  { value: "score_desc", label: "Highest sentiment", key: "score", dir: "desc" },
  { value: "score_asc", label: "Lowest sentiment", key: "score", dir: "asc" },
  { value: "delta_desc", label: "Biggest improvement", key: "delta", dir: "desc" },
  { value: "delta_asc", label: "Biggest deterioration", key: "delta", dir: "asc" },
  { value: "date_desc", label: "Most recent calls", key: "date", dir: "desc" },
  { value: "confidence_desc", label: "Highest confidence", key: "confidence", dir: "desc" },
  { value: "ticker_asc", label: "Ticker A–Z", key: "ticker", dir: "asc" },
];

function compare(a: CompanyRow, b: CompanyRow, key: SortKey): number {
  if (key === "ticker") return a.ticker.localeCompare(b.ticker);
  if (key === "date") return (a.earnings_date ?? "").localeCompare(b.earnings_date ?? "");
  const left = a[key];
  const right = b[key];
  if (left === null || left === undefined) return right === null || right === undefined ? 0 : -1;
  if (right === null || right === undefined) return 1;
  return Number(left) - Number(right);
}

export function SentimentTable({
  rows,
  title = "Earnings sentiment",
  subtitle = "Latest analyzed call per company",
  initialPreset = "score_desc",
  compact = false,
}: {
  rows: CompanyRow[];
  title?: string;
  subtitle?: string;
  initialPreset?: string;
  compact?: boolean;
}) {
  const navigate = useNavigate();
  const [preset, setPreset] = useState(initialPreset);
  const [sort, setSort] = useState<{ key: SortKey; dir: SortDir }>(() => {
    const found = PRESETS.find((item) => item.value === initialPreset) ?? PRESETS[0];
    return { key: found.key, dir: found.dir };
  });
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const filtered = rows.filter((row) => {
      if (needle && !row.ticker.toLowerCase().includes(needle) && !row.company.toLowerCase().includes(needle)) {
        return false;
      }
      if (category !== "all") {
        if (category === "unrated" && row.score !== null) return false;
        if (category !== "unrated" && row.label !== category) return false;
      }
      if (from && (!row.earnings_date || row.earnings_date < from)) return false;
      if (to && (!row.earnings_date || row.earnings_date > to)) return false;
      return true;
    });
    return filtered.sort((a, b) => {
      const value = compare(a, b, sort.key);
      return sort.dir === "asc" ? value : -value;
    });
  }, [rows, query, category, from, to, sort]);

  function toggleSort(key: SortKey) {
    setSort((current) =>
      current.key === key
        ? { key, dir: current.dir === "asc" ? "desc" : "asc" }
        : { key, dir: key === "ticker" || key === "date" ? "desc" : "desc" },
    );
    setPreset("custom");
  }

  function header(key: SortKey, label: string, align: "left" | "right" = "left") {
    const active = sort.key === key;
    const Icon = !active ? ArrowUpDown : sort.dir === "asc" ? ArrowUp : ArrowDown;
    return (
      <th className={cn("whitespace-nowrap px-3 py-2.5 font-medium", align === "right" ? "text-right" : "text-left")}>
        <button
          onClick={() => toggleSort(key)}
          className={cn(
            "inline-flex items-center gap-1 text-[10px] uppercase tracking-[0.1em] transition-colors hover:text-ink",
            active ? "text-ink" : "text-muted",
            align === "right" && "flex-row-reverse",
          )}
        >
          {label}
          <Icon size={11} className={active ? "text-accent" : "text-faint"} />
        </button>
      </th>
    );
  }

  return (
    <div className="panel overflow-hidden">
      <div className="flex flex-col gap-3 border-b border-line-soft px-4 py-3 xl:flex-row xl:items-center xl:justify-between">
        <div>
          <h2 className="text-[13px] font-semibold text-ink">{title}</h2>
          <p className="mt-0.5 text-[11.5px] text-muted">
            {subtitle} · {visible.length} of {rows.length} companies
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search size={13} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-faint" />
            <Input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Filter ticker…"
              className="h-8 w-[150px] py-0 pl-7 text-[12px]"
              style={{ paddingLeft: 28 }}
            />
          </div>
          <Select
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            className="h-8 w-[118px] py-0 text-[12px]"
            aria-label="Filter sentiment category"
          >
            <option value="all">All sentiment</option>
            <option value="positive">Positive</option>
            <option value="neutral">Neutral</option>
            <option value="negative">Negative</option>
            <option value="unrated">Unrated</option>
          </Select>
          <div className="flex items-center gap-1">
            <Input
              type="date"
              value={from}
              onChange={(event) => setFrom(event.target.value)}
              className="h-8 w-[124px] py-0 text-[11.5px]"
              aria-label="From date"
            />
            <span className="text-[11px] text-faint">→</span>
            <Input
              type="date"
              value={to}
              onChange={(event) => setTo(event.target.value)}
              className="h-8 w-[124px] py-0 text-[11.5px]"
              aria-label="To date"
            />
          </div>
          <div className="flex items-center gap-1.5">
            <Filter size={12} className="text-faint" />
            <Select
              value={preset}
              onChange={(event) => {
                const next = PRESETS.find((item) => item.value === event.target.value);
                setPreset(event.target.value);
                if (next) setSort({ key: next.key, dir: next.dir });
              }}
              className="h-8 w-[170px] py-0 text-[12px]"
              aria-label="Sort order"
            >
              {preset === "custom" && <option value="custom">Custom sort</option>}
              {PRESETS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </Select>
          </div>
        </div>
      </div>

      {visible.length === 0 ? (
        <EmptyState
          title="No companies match these filters"
          message="Clear the ticker, sentiment, or date filters to see all tracked companies."
        />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1000px] border-collapse text-left">
            <thead className="border-b border-line bg-base/30">
              <tr>
                {header("ticker", "Ticker")}
                <th className="px-3 py-2.5 text-[10px] font-medium uppercase tracking-[0.1em] text-muted">Company</th>
                {header("date", "Earnings date")}
                {header("score", "Sentiment", "right")}
                <th className="px-3 py-2.5 text-[10px] font-medium uppercase tracking-[0.1em] text-muted">Direction</th>
                {header("confidence", "Confidence")}
                {header("delta", "Change", "right")}
                <th className="px-3 py-2.5 text-[10px] font-medium uppercase tracking-[0.1em] text-muted">Key finding</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((row) => {
                const clickable = Boolean(row.transcript_id);
                return (
                  <tr
                    key={row.ticker}
                    onClick={() => {
                      if (row.transcript_id) navigate(`/results/${row.transcript_id}`);
                      else navigate(`/companies/${row.ticker}`);
                    }}
                    className={cn(
                      "border-b border-line-soft last:border-0",
                      clickable && "cursor-pointer hover:bg-white/[0.025]",
                    )}
                  >
                    <td className="px-3 py-2.5">
                      <div className="flex items-center gap-1.5">
                        <span className="num rounded border border-line bg-white/[0.04] px-1.5 py-0.5 text-[11px] font-semibold text-ink">
                          {row.ticker}
                        </span>
                        {row.is_demo && (
                          <span className="rounded border border-neu/25 bg-neu/10 px-1 py-0.5 text-[8.5px] font-semibold uppercase tracking-wider text-neu">
                            Demo
                          </span>
                        )}
                      </div>
                    </td>
                    <td className={cn("max-w-[230px] px-3 py-2.5", compact && "max-w-[170px]")}>
                      <div className="truncate text-[12.5px] text-ink">{row.company}</div>
                      <div className="truncate text-[10.5px] text-faint">{row.industry}</div>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5">
                      <div className="num text-[12px] text-ink">{fmtDate(row.earnings_date, { month: "short", day: "numeric", year: "numeric" })}</div>
                      <div className="text-[10.5px] text-faint">{row.period ?? "—"}</div>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-right">
                      <span className={cn("num text-[13px] font-semibold", scoreColor(row.score))}>{fmtScore(row.score)}</span>
                    </td>
                    <td className="px-3 py-2.5">
                      <DirectionBadge label={row.score === null ? "unrated" : row.label} />
                    </td>
                    <td className="px-3 py-2.5">
                      <Confidence value={row.confidence} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-right">
                      <Delta value={row.delta} />
                    </td>
                    <td className="max-w-[320px] px-3 py-2.5">
                      <span className="line-clamp-2 text-[11.5px] leading-snug text-muted" title={row.key_finding}>
                        {row.key_finding}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex items-center justify-between border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
        <span>
          Score range −1.00 to +1.00 · change vs prior analyzed call · click a row for evidence
        </span>
        <Badge tone="muted">{rows.filter((row) => row.is_demo).length} demo-labelled</Badge>
      </div>
    </div>
  );
}
