import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, ArrowUpRight, Info, Quote, SlidersHorizontal, TrendingDown, TrendingUp } from "lucide-react";
import { useApi } from "../lib/hooks";
import type { DriftAlert } from "../lib/types";
import { cn, fmtDate, fmtScore, scoreColor } from "../lib/format";
import { Badge, DirectionBadge, EmptyState, ErrorState, PageHeader, SectionHeader, StatCard, Tabs } from "../components/ui";
import { Sparkline } from "../components/charts";

interface DriftResponse {
  threshold: number;
  drift: DriftAlert[];
  alerts: DriftAlert[];
}

export default function Drift() {
  const [threshold, setThreshold] = useState<number | null>(null);
  const [filter, setFilter] = useState<"all" | "improving" | "deteriorating" | "alerts">("alerts");
  const path = threshold === null ? "/sentiment/drift" : `/sentiment/drift?threshold=${threshold}`;
  const { data, error, loading, refetch } = useApi<DriftResponse>(path);

  const rows = data?.drift ?? [];
  const value = threshold ?? data?.threshold ?? 0.15;

  const visible = useMemo(() => {
    if (filter === "alerts") return rows.filter((row) => row.threshold_met);
    if (filter === "improving") return rows.filter((row) => row.direction === "improving");
    if (filter === "deteriorating") return rows.filter((row) => row.direction === "deteriorating");
    return rows;
  }, [rows, filter]);

  const improving = rows.filter((row) => row.direction === "improving" && row.threshold_met).length;
  const deteriorating = rows.filter((row) => row.direction === "deteriorating" && row.threshold_met).length;

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Tone change detection"
        title="Sentiment drift"
        description="Drift compares a company's communication across consecutive earnings calls. Alerts fire only when a sustained trend or a sudden shift clears the configured threshold."
        actions={
          <Link to="/sentiment" className="inline-flex h-9 items-center gap-2 rounded-lg border border-line px-3 text-[12px] text-muted hover:text-ink">
            <Activity size={13} /> Compare trends
          </Link>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Companies assessed" value={rows.length} sub="At least two analyzed calls" />
        <StatCard label="Improving alerts" value={improving} tone="positive" sub={`≥ ${value.toFixed(2)} threshold`} icon={<TrendingUp size={14} />} />
        <StatCard label="Deteriorating alerts" value={deteriorating} tone="negative" sub={`≥ ${value.toFixed(2)} threshold`} icon={<TrendingDown size={14} />} />
        <StatCard label="Stable / below threshold" value={rows.length - improving - deteriorating} sub="No actionable drift" />
      </div>

      <div className="panel overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-line-soft px-4 py-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-center gap-2">
            <SlidersHorizontal size={14} className="text-faint" />
            <div>
              <div className="text-[12px] font-medium text-ink">Significance threshold</div>
              <div className="text-[10.5px] text-muted">Sudden moves ≥ threshold, or slope ≥ threshold / 2</div>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="range"
              min={0.05}
              max={0.6}
              step={0.01}
              value={value}
              onChange={(event) => setThreshold(Number(event.target.value))}
              className="h-1 w-40 cursor-pointer appearance-none rounded-full bg-line accent-[#42DCA0]"
              aria-label="Drift threshold"
            />
            <span className="num w-12 rounded border border-line bg-base/50 px-2 py-1 text-center text-[12px] text-ink">
              ±{value.toFixed(2)}
            </span>
            <Tabs
              tabs={[
                { value: "alerts", label: "Alerts", count: rows.filter((row) => row.threshold_met).length },
                { value: "deteriorating", label: "Negative" },
                { value: "improving", label: "Positive" },
                { value: "all", label: "All", count: rows.length },
              ]}
              value={filter}
              onChange={(next) => setFilter(next)}
            />
          </div>
        </div>

        {loading ? (
          <div className="space-y-3 p-4">
            {Array.from({ length: 3 }).map((_, index) => (
              <div key={index} className="skeleton h-28 rounded-lg" />
            ))}
          </div>
        ) : error ? (
          <ErrorState message={error} onRetry={refetch} />
        ) : visible.length === 0 ? (
          <EmptyState
            title={filter === "alerts" ? "No drift alerts at this threshold" : "No companies in this view"}
            message={
              filter === "alerts"
                ? "Lower the threshold to surface smaller tone changes, or switch to All to inspect every company."
                : "Adjust the threshold or filter to see drift assessments."
            }
          />
        ) : (
          <div className="divide-y divide-line-soft">
            {visible.map((row) => (
              <div key={row.ticker} className="px-4 py-4">
                <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Link to={`/companies/${row.ticker}`} className="num rounded border border-line bg-white/[0.04] px-1.5 py-0.5 text-[11px] font-semibold text-ink hover:border-accent/40">
                        {row.ticker}
                      </Link>
                      <span className="text-[12.5px] text-ink">{row.company}</span>
                      <Badge tone="muted">{row.industry}</Badge>
                      <Badge tone={row.direction === "improving" ? "positive" : row.direction === "deteriorating" ? "negative" : "muted"} dot>
                        {row.direction}
                      </Badge>
                      {row.threshold_met ? <Badge tone="warning">alert</Badge> : <Badge tone="muted">below threshold</Badge>}
                      {row.sudden_change && <Badge tone="info">sudden shift</Badge>}
                    </div>
                    <p className="mt-2 text-[12px] leading-relaxed text-ink/90">{row.message}</p>
                    {row.evidence && (
                      <blockquote className="mt-2 rounded-lg border border-line bg-base/40 p-2.5 text-[11.5px] italic leading-relaxed text-muted">
                        <Quote size={11} className="mb-1 text-faint" />
                        {row.evidence}
                      </blockquote>
                    )}
                    {row.topic_changes && row.topic_changes.length > 0 && (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <span className="text-[10px] uppercase tracking-wider text-faint">Topic moves:</span>
                        {row.topic_changes.map((change) => (
                          <span
                            key={change.topic}
                            className={cn(
                              "inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px]",
                              change.delta > 0 ? "border-pos/25 bg-pos/[0.06] text-pos" : "border-neg/25 bg-neg/[0.06] text-neg",
                            )}
                          >
                            {change.topic}
                            <span className="num font-semibold">{fmtScore(change.delta)}</span>
                          </span>
                        ))}
                      </div>
                    )}
                    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10.5px] text-faint">
                      <span>{row.calls_analyzed} calls analyzed</span>
                      <span>·</span>
                      <span>Latest {row.latest_period} ({fmtDate(row.latest_date)})</span>
                      <span>·</span>
                      <span>Consecutive moves {row.consecutive}</span>
                      <span>·</span>
                      <span>Largest change {fmtScore(row.largest_change)}</span>
                      <Link to={`/results/${row.latest_transcript_id}`} className="ml-auto inline-flex items-center gap-1 text-accent hover:underline">
                        Open evidence <ArrowUpRight size={11} />
                      </Link>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-start gap-4">
                    <div className="w-[190px]">
                      <div className="mb-1 flex items-center justify-between">
                        <span className="text-[10px] text-faint">History</span>
                        <span className={cn("num text-[12px] font-semibold", scoreColor(row.latest_score))}>{fmtScore(row.latest_score)}</span>
                      </div>
                      <Sparkline values={row.scores.map((point) => point.score)} width={190} height={36} positive={row.direction === "improving"} />
                      <div className="mt-1.5 flex justify-between">
                        {row.scores.map((point) => (
                          <span key={point.period} className="num text-[9px] text-faint" title={`${point.period}: ${fmtScore(point.score)}`}>
                            {fmtScore(point.score)}
                          </span>
                        ))}
                      </div>
                    </div>
                    <div className="hidden text-right sm:block">
                      <div className="label">Slope</div>
                      <div className={cn("num mt-1 text-[16px] font-semibold", scoreColor(row.slope))}>{fmtScore(row.slope, 3)}</div>
                      <div className="label mt-2">Total Δ</div>
                      <div className={cn("num mt-1 text-[13px]", scoreColor(row.total_delta))}>{fmtScore(row.total_delta)}</div>
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="panel overflow-hidden">
          <SectionHeader title="How drift is calculated" icon={<Info size={14} />} />
          <div className="space-y-2.5 px-4 py-3.5 text-[11.5px] leading-relaxed text-muted">
            <p>
              Each analyzed call contributes one overall score. Drift fits a least-squares slope across those scores and
              measures consecutive directional moves. A company is flagged when a single change exceeds the threshold,
              or when the slope is at least half the threshold and the direction is sustained.
            </p>
            <p>
              Topic moves compare the two most recent calls' extracted topic scores. Only topics present in both calls
              are compared, and differences under 0.05 are suppressed as noise.
            </p>
            <p className="text-faint">
              With fewer than two analyzed calls, no drift assessment is produced. Fewer than four calls limits
              confidence in a “sustained” characterization.
            </p>
          </div>
        </div>
        <div className="panel overflow-hidden">
          <SectionHeader title="Drift leaderboard" subtitle="Ranked by absolute slope" />
          <div className="divide-y divide-line-soft">
            {[...rows].sort((a, b) => Math.abs(b.slope) - Math.abs(a.slope)).slice(0, 6).map((row) => (
              <Link key={row.ticker} to={`/companies/${row.ticker}`} className="flex items-center justify-between gap-3 px-4 py-2.5 hover:bg-white/[0.025]">
                <span className="flex items-center gap-2">
                  <span className="num rounded border border-line bg-white/[0.04] px-1.5 py-0.5 text-[10.5px] font-semibold text-ink">{row.ticker}</span>
                  <span className="text-[11.5px] text-muted">{row.company}</span>
                </span>
                <span className="flex items-center gap-3">
                  <DirectionBadge label={row.direction === "improving" ? "positive" : row.direction === "deteriorating" ? "negative" : "neutral"} showDot={false} />
                  <span className={cn("num w-14 text-right text-[11.5px]", scoreColor(row.slope))}>{fmtScore(row.slope, 3)}</span>
                </span>
              </Link>
            ))}
            {rows.length === 0 && <EmptyState title="No assessments" message="Analyze at least two calls for a company." />}
          </div>
        </div>
      </div>
    </div>
  );
}
