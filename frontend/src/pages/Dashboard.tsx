import { Link } from "react-router-dom";
import {
  Activity,
  ArrowUpRight,
  Building2,
  CalendarClock,
  FileText,
  Gauge,
  RefreshCw,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { useApi } from "../lib/hooks";
import type { DashboardData } from "../lib/types";
import { cn, fmtDate, fmtScore, scoreColor } from "../lib/format";
import {
  Badge,
  Button,
  DirectionBadge,
  EmptyState,
  ErrorState,
  LinkArrow,
  PageHeader,
  SectionHeader,
  StatCard,
} from "../components/ui";
import { SentimentTable } from "../components/SentimentTable";
import { SentimentTrendPanel } from "../components/SentimentTrendPanel";
import { Sparkline } from "../components/charts";

function MetricSkeleton() {
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      {Array.from({ length: 6 }).map((_, index) => (
        <div key={index} className="panel p-4">
          <div className="skeleton h-2.5 w-20 rounded" />
          <div className="skeleton mt-4 h-7 w-16 rounded" />
          <div className="skeleton mt-3 h-2 w-24 rounded" />
        </div>
      ))}
    </div>
  );
}

export default function Dashboard() {
  const { data, error, loading, refetch } = useApi<DashboardData>("/dashboard");

  if (loading) {
    return (
      <div className="space-y-5">
        <div>
          <div className="skeleton h-2.5 w-24 rounded" />
          <div className="skeleton mt-3 h-8 w-72 rounded" />
        </div>
        <MetricSkeleton />
        <div className="grid gap-4 xl:grid-cols-3">
          <div className="panel h-[360px] xl:col-span-2" />
          <div className="panel h-[360px]" />
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="panel">
        <ErrorState message={error ?? "Dashboard data is unavailable."} onRetry={refetch} />
      </div>
    );
  }

  const { metrics, companies, drift_alerts, recent_calls } = data;
  const average = metrics.average_sentiment;
  const defaultTickers = ["NVDA", "MSFT", "NKE", "TSLA"].filter((ticker) =>
    companies.some((row) => row.ticker === ticker),
  );

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Market overview"
        title="Earnings call intelligence"
        description="Track what management is actually saying: sentiment, tone changes, and the topics driving them across analyzed earnings calls."
        actions={
          <>
            <Button size="md" variant="secondary" onClick={refetch}>
              <RefreshCw size={13} />
              Refresh
            </Button>
            <Link
              to="/analyzer"
              className="inline-flex h-9 items-center gap-2 rounded-lg border border-accent/40 bg-accent px-4 text-[13px] font-semibold text-[#04120c] hover:bg-accent/90"
            >
              <FileText size={14} />
              Analyze transcript
            </Link>
          </>
        }
      />

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11px] text-faint">
        <span className="flex items-center gap-1.5">
          <CalendarClock size={12} />
          Latest call {fmtDate(metrics.latest_earnings_date)}
        </span>
        <span>·</span>
        <span>
          {metrics.demo_calls} of {metrics.calls_analyzed} transcripts are synthetic demo fixtures
        </span>
        <span>·</span>
        <span>Drift threshold ±{metrics.drift_threshold.toFixed(2)}</span>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <StatCard
          label="Companies tracked"
          value={metrics.companies_tracked}
          sub={`${metrics.rated_companies} with analyzed calls`}
          icon={<Building2 size={14} />}
        />
        <StatCard
          label="Calls analyzed"
          value={metrics.calls_analyzed}
          sub={`${metrics.demo_calls} demo · ${metrics.calls_analyzed - metrics.demo_calls} user supplied`}
          icon={<FileText size={14} />}
        />
        <StatCard
          label="Average sentiment"
          value={fmtScore(average)}
          tone={average === null ? "default" : average > 0.05 ? "positive" : average < -0.05 ? "negative" : "default"}
          sub="Mean of latest call per company"
          icon={<Gauge size={14} />}
        />
        <StatCard
          label="Positive share"
          value={metrics.positive_pct === null ? "—" : `${metrics.positive_pct.toFixed(0)}%`}
          tone="positive"
          sub={`${companies.filter((row) => row.label === "positive").length} of ${metrics.rated_companies} rated companies`}
          icon={<ThumbsUp size={14} />}
        />
        <StatCard
          label="Negative share"
          value={metrics.negative_pct === null ? "—" : `${metrics.negative_pct.toFixed(0)}%`}
          tone="negative"
          sub={`${companies.filter((row) => row.label === "negative").length} of ${metrics.rated_companies} rated companies`}
          icon={<ThumbsDown size={14} />}
        />
        <StatCard
          label="Sentiment changes"
          value={metrics.sentiment_changes}
          tone={metrics.sentiment_changes > 0 ? "accent" : "default"}
          sub={`Quarter-over-quarter moves ≥ ${metrics.drift_threshold.toFixed(2)}`}
          icon={<Activity size={14} />}
        />
      </div>

      {companies.length === 0 ? (
        <div className="panel">
          <EmptyState
            title="No companies are tracked yet"
            message="Analyze your first earnings transcript to create a company, a sentiment result, and a dashboard row."
            action={
              <Link to="/analyzer" className="text-[12px] font-medium text-accent hover:underline">
                Open Transcript Analyzer
              </Link>
            }
          />
        </div>
      ) : (
        <>
          <div className="grid gap-4 xl:grid-cols-3">
            <div className="xl:col-span-2">
              <SentimentTrendPanel companies={companies} defaultTickers={defaultTickers} height={268} />
            </div>

            <div className="panel flex flex-col overflow-hidden">
              <SectionHeader
                title="Drift watch"
                subtitle={`Largest tone shifts at ±${metrics.drift_threshold.toFixed(2)}`}
                icon={<Activity size={14} />}
                action={
                  <Link to="/drift" className="text-[11px] font-medium text-accent hover:text-accent/80">
                    All drift
                  </Link>
                }
              />
              <div className="flex-1 divide-y divide-line-soft">
                {drift_alerts.length === 0 ? (
                  <EmptyState
                    title="No significant drift detected"
                    message="No company has crossed the configured sentiment-change threshold yet."
                  />
                ) : (
                  drift_alerts.slice(0, 4).map((alert) => (
                    <Link
                      key={alert.ticker}
                      to={`/results/${alert.latest_transcript_id}`}
                      className="block px-4 py-3 transition-colors hover:bg-white/[0.025]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="num rounded border border-line bg-white/[0.04] px-1.5 py-0.5 text-[10.5px] font-semibold text-ink">
                            {alert.ticker}
                          </span>
                          <DirectionBadge label={alert.direction === "improving" ? "positive" : "negative"} />
                        </div>
                        <div className="flex items-center gap-2">
                          <Sparkline values={alert.scores.map((point) => point.score)} width={64} height={22} positive={alert.direction === "improving"} />
                          <span className={cn("num text-[12px] font-semibold", scoreColor(alert.latest_score))}>
                            {fmtScore(alert.latest_score)}
                          </span>
                        </div>
                      </div>
                      <p className="mt-1.5 line-clamp-2 text-[11.5px] leading-snug text-muted">{alert.message}</p>
                      <div className="mt-1 flex items-center gap-2 text-[10px] text-faint">
                        <span>{alert.latest_period}</span>
                        <span>·</span>
                        <span>Δ {fmtScore(alert.total_delta)} over {alert.calls_analyzed} calls</span>
                      </div>
                    </Link>
                  ))
                )}
              </div>
              <div className="border-t border-line-soft px-4 py-2.5">
                <Link to="/sentiment" className="flex items-center justify-between text-[11.5px] text-muted hover:text-ink">
                  <span>Compare companies and periods</span>
                  <LinkArrow>Sentiment research</LinkArrow>
                </Link>
              </div>
            </div>
          </div>

          <SentimentTable rows={companies} />

          <div className="grid gap-4 lg:grid-cols-5">
            <div className="panel overflow-hidden lg:col-span-3">
              <SectionHeader
                title="Recent analyzed calls"
                subtitle="Newest earnings transcripts in the database"
                icon={<FileText size={14} />}
                action={
                  <Link to="/companies" className="text-[11px] font-medium text-accent hover:text-accent/80">
                    Browse companies
                  </Link>
                }
              />
              <div className="divide-y divide-line-soft">
                {recent_calls.map((call) => (
                  <Link
                    key={call.transcript_id}
                    to={`/results/${call.transcript_id}`}
                    className="flex items-center justify-between gap-3 px-4 py-2.5 transition-colors hover:bg-white/[0.025]"
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <span className="num w-14 shrink-0 rounded border border-line bg-white/[0.04] px-1.5 py-0.5 text-center text-[10.5px] font-semibold text-ink">
                        {call.ticker}
                      </span>
                      <div className="min-w-0">
                        <div className="truncate text-[12px] text-ink">
                          {call.company} · {call.period}
                        </div>
                        <div className="text-[10.5px] text-faint">
                          {fmtDate(call.earnings_date)}
                          {call.is_demo && " · synthetic demo transcript"}
                        </div>
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-3">
                      <DirectionBadge label={call.label} showDot={false} />
                      <span className={cn("num w-12 text-right text-[12.5px] font-semibold", scoreColor(call.score))}>
                        {fmtScore(call.score)}
                      </span>
                      <ArrowUpRight size={13} className="text-faint" />
                    </div>
                  </Link>
                ))}
                {recent_calls.length === 0 && (
                  <EmptyState title="No analyzed transcripts" message="Upload or paste a transcript to get started." />
                )}
              </div>
            </div>

            <div className="panel overflow-hidden lg:col-span-2">
              <SectionHeader title="Coverage & method" subtitle="How these numbers are produced" icon={<Gauge size={14} />} />
              <div className="space-y-3 px-4 py-3.5 text-[11.5px] leading-relaxed text-muted">
                <div className="flex items-center justify-between gap-3">
                  <span>Sentiment engine</span>
                  <Badge tone="accent">finance lexicon v1</Badge>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <span>Benchmark</span>
                  <span className="num text-ink">{String(data.settings?.benchmark ?? "SPY")}</span>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <span>Event windows</span>
                  <span className="num text-ink">
                    {(Array.isArray(data.settings?.event_windows) ? (data.settings.event_windows as number[]) : [1, 3, 5, 10, 20]).join(" / ")}d
                  </span>
                </div>
                <p className="border-t border-line-soft pt-3">
                  Dashboard metrics are computed from stored sentiment results — never hardcoded. Each score is a
                  weighted aggregate of speaker segments, with a per-segment weight cap so one sentence cannot dominate.
                </p>
                <p>
                  Transcripts labelled <span className="text-neu">DEMO</span> are synthetic fixtures written for this
                  build. Stock prices come from the configured market provider. Nothing here is investment advice.
                </p>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
