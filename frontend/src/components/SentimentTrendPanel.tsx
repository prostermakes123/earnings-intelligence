import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight, Check, LineChart as LineChartIcon } from "lucide-react";
import { useApi } from "../lib/hooks";
import type { CompanyRow } from "../lib/types";
import { cn, fmtScore, SERIES_COLORS } from "../lib/format";
import { TrendChart } from "./charts";
import { EmptyState, ErrorState, Input, LoadingBlock, Select, Tabs } from "./ui";

interface TrendPoint {
  date: string;
  period: string;
  score: number;
  label: string;
  confidence: number;
  transcript_id: number;
}

interface TrendSeries {
  ticker: string;
  company_name: string;
  points: TrendPoint[];
}

interface TrendResponse {
  mode: "company" | "average";
  series: TrendSeries[];
  average: { period: string; date: string; score: number; n: number }[];
}

function shortPeriod(period: string): string {
  const match = /^(Q[1-4])\s+(\d{4})$/.exec(period);
  return match ? `${match[1]} '${match[2].slice(2)}` : period;
}

export function SentimentTrendPanel({
  companies,
  defaultTickers,
  height = 280,
  compact = false,
  title = "Sentiment trend",
  forcedMode,
  hideModeToggle = false,
}: {
  companies: CompanyRow[];
  defaultTickers?: string[];
  height?: number;
  compact?: boolean;
  title?: string;
  forcedMode?: "company" | "average";
  hideModeToggle?: boolean;
}) {
  const [mode, setMode] = useState<"company" | "average">(forcedMode ?? "company");
  const [selected, setSelected] = useState<string[]>(
    defaultTickers && defaultTickers.length ? defaultTickers : companies.slice(0, 4).map((row) => row.ticker),
  );
  const [range, setRange] = useState("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");

  useEffect(() => {
    if (forcedMode) setMode(forcedMode);
  }, [forcedMode]);

  const tickerParam = mode === "company" ? selected.join(",") : "";
  const { data, error, loading, refetch } = useApi<TrendResponse>(
    `/sentiment/trends?mode=${mode}${tickerParam ? `&tickers=${tickerParam}` : ""}`,
  );

  const rows = useMemo(() => {
    if (!data) return [];
    if (mode === "average") {
      return data.average.map((point) => ({
        label: shortPeriod(point.period),
        date: point.date,
        period: point.period,
        Average: point.score,
        n: point.n,
      }));
    }
    const map = new Map<string, Record<string, any>>();
    data.series.forEach((series) => {
      series.points.forEach((point) => {
        const existing = map.get(point.period) ?? {
          label: shortPeriod(point.period),
          date: point.date,
          period: point.period,
        };
        existing[series.ticker] = point.score;
        map.set(point.period, existing);
      });
    });
    return [...map.values()].sort((a, b) => String(a.date).localeCompare(String(b.date)));
  }, [data, mode]);

  const ranged = useMemo(() => {
    const filtered = rows.filter((row) => {
      if (from && String(row.date) < from) return false;
      if (to && String(row.date) > to) return false;
      return true;
    });
    if (range === "all") return filtered;
    const count = Number(range);
    return filtered.slice(Math.max(0, filtered.length - count));
  }, [rows, range, from, to]);

  const series = useMemo(() => {
    if (mode === "average") {
      return [{ key: "Average", name: "Average tracked", color: "#42DCA0" }];
    }
    const available = data?.series.map((item) => item.ticker) ?? selected;
    return available.map((ticker, index) => ({
      key: ticker,
      name: ticker,
      color: SERIES_COLORS[index % SERIES_COLORS.length],
    }));
  }, [data, mode, selected]);

  function toggleTicker(ticker: string) {
    setSelected((current) => {
      if (current.includes(ticker)) {
        return current.length === 1 ? current : current.filter((item) => item !== ticker);
      }
      return [...current, ticker].slice(-8);
    });
  }

  return (
    <div className="panel overflow-hidden">
      <div className="flex flex-col gap-3 border-b border-line-soft px-4 py-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex items-center gap-2">
          <LineChartIcon size={14} className="text-faint" />
          <div>
            <h2 className="text-[13px] font-semibold text-ink">{title}</h2>
            <p className="mt-0.5 text-[11px] text-muted">
              {mode === "average" ? "Equal-weighted mean of latest calls per period" : "Score by earnings period · −1.00 to +1.00"}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!hideModeToggle && (
            <Tabs
              tabs={[
                { value: "company", label: "Company" },
                { value: "average", label: "Average" },
              ]}
              value={mode}
              onChange={(value) => setMode(value)}
            />
          )}
          <Select
            value={range}
            onChange={(event) => setRange(event.target.value)}
            className="h-8 w-[112px] py-0 text-[12px]"
            aria-label="Chart range"
          >
            <option value="all">All periods</option>
            <option value="4">Last 4</option>
            <option value="8">Last 8</option>
            <option value="12">Last 12</option>
          </Select>
          {!compact && (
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
          )}
          <Link
            to="/sentiment"
            className="inline-flex h-8 items-center gap-1 rounded-lg border border-line px-2.5 text-[11.5px] text-muted hover:text-ink"
          >
            Full view <ArrowUpRight size={12} />
          </Link>
        </div>
      </div>

      {mode === "company" && (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-line-soft px-4 py-2">
          {companies.map((company) => {
            const active = selected.includes(company.ticker);
            return (
              <button
                key={company.ticker}
                onClick={() => toggleTicker(company.ticker)}
                className={cn(
                  "inline-flex items-center gap-1 rounded-md border px-1.5 py-1 text-[10.5px] font-medium transition-colors",
                  active
                    ? "border-accent/35 bg-accent/10 text-ink"
                    : "border-line bg-white/[0.02] text-muted hover:text-ink",
                )}
              >
                {active ? <Check size={10} className="text-accent" /> : <span className="h-2.5 w-2.5" />}
                {company.ticker}
              </button>
            );
          })}
          <span className="ml-auto text-[10px] text-faint">Select up to 8</span>
        </div>
      )}

      {loading ? (
        <LoadingBlock rows={5} className="h-[280px]" />
      ) : error ? (
        <ErrorState message={error} onRetry={refetch} />
      ) : ranged.length === 0 ? (
        <EmptyState
          title="No analyzed history yet"
          message="Analyze at least one earnings transcript to populate the sentiment trend."
          action={
            <Link to="/analyzer" className="text-[12px] font-medium text-accent hover:underline">
              Open Transcript Analyzer
            </Link>
          }
        />
      ) : (
        <div className={cn("px-3 pb-2 pt-4", compact && "pb-0")}>
          <TrendChart
            data={ranged}
            series={series}
            height={height}
            formatter={(value: number) => fmtScore(value)}
          />
        </div>
      )}
      <div className="flex items-center justify-between border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
        <span>{ranged.length} periods shown · click through to company pages for evidence</span>
        <span>Positive above zero · negative below zero</span>
      </div>
    </div>
  );
}

export function useCompanyOptions() {
  return useApi<{ companies: CompanyRow[] }>("/companies");
}
