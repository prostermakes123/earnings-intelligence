import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, ArrowUpRight, FileText, Layers, LineChart } from "lucide-react";
import { useApi } from "../lib/hooks";
import type { CompanyRow, DriftAlert, RecentCall } from "../lib/types";
import { cn, fmtDate, fmtScore, scoreColor } from "../lib/format";
import {
  Badge,
  DirectionBadge,
  EmptyState,
  ErrorState,
  PageHeader,
  SectionHeader,
  Select,
  StatCard,
} from "../components/ui";
import { SentimentTrendPanel } from "../components/SentimentTrendPanel";
import { TrendChart } from "../components/charts";

interface TranscriptTrend {
  mode: string;
  ticker: string;
  period: string;
  timeline: { ordinal: number; section: string; speaker: string; role: string; score: number; label: string }[];
  segments: { ordinal: number; score: number; label: string; section: string; speaker: string }[];
}

interface TopicRow {
  topic: string;
  score: number;
  segments: number;
  companies: number;
}

function TranscriptTimelinePanel() {
  const list = useApi<{ transcripts: RecentCall[] }>("/transcripts?limit=50");
  const [selected, setSelected] = useState<number | null>(null);

  useEffect(() => {
    if (selected === null && list.data?.transcripts.length) {
      setSelected(list.data.transcripts[0].transcript_id);
    }
  }, [list.data, selected]);

  const trend = useApi<TranscriptTrend>(selected ? `/sentiment/trends?mode=transcript&transcript_id=${selected}` : null);
  const transcript = list.data?.transcripts.find((row) => row.transcript_id === selected);

  const chartData = useMemo(
    () =>
      (trend.data?.timeline ?? []).map((point) => ({
        label: String(point.ordinal),
        Score: point.score,
        section: point.section,
      })),
    [trend.data],
  );

  const sectionAverages = useMemo(() => {
    const groups = new Map<string, { total: number; count: number }>();
    (trend.data?.segments ?? []).forEach((segment) => {
      const row = groups.get(segment.section) ?? { total: 0, count: 0 };
      row.total += segment.score;
      row.count += 1;
      groups.set(segment.section, row);
    });
    return [...groups.entries()].map(([section, row]) => ({ section, score: row.total / row.count, count: row.count }));
  }, [trend.data]);

  return (
    <div className="panel overflow-hidden">
      <SectionHeader
        title="Individual transcript timeline"
        subtitle="Follow tone through a single call, segment by segment"
        icon={<FileText size={14} />}
        action={
          <Select
            value={selected ?? ""}
            onChange={(event) => setSelected(Number(event.target.value))}
            className="h-8 w-[240px] py-0 text-[12px]"
            aria-label="Select transcript"
          >
            {(list.data?.transcripts ?? []).map((row) => (
              <option key={row.transcript_id} value={row.transcript_id}>
                {row.ticker} · {row.period} · {fmtDate(row.earnings_date, { month: "short", year: "2-digit" })}
              </option>
            ))}
          </Select>
        }
      />
      {list.loading ? (
        <div className="p-4">
          <div className="skeleton h-52 rounded-lg" />
        </div>
      ) : list.error ? (
        <ErrorState message={list.error} onRetry={list.refetch} />
      ) : !list.data?.transcripts.length ? (
        <EmptyState title="No transcripts available" message="Analyze a transcript to inspect its internal sentiment timeline." />
      ) : trend.loading ? (
        <div className="p-4">
          <div className="skeleton h-52 rounded-lg" />
        </div>
      ) : trend.error ? (
        <ErrorState message={trend.error} onRetry={trend.refetch} />
      ) : trend.data ? (
        <>
          <div className="flex flex-wrap items-center gap-3 border-b border-line-soft px-4 py-2.5 text-[11.5px] text-muted">
            <span className="num rounded border border-line bg-white/[0.04] px-1.5 py-0.5 font-semibold text-ink">{trend.data.ticker}</span>
            <span>{trend.data.period}</span>
            <span className="text-faint">·</span>
            <span>{trend.data.timeline.length} segments</span>
            {transcript?.is_demo && <Badge tone="neutral">DEMO</Badge>}
            <Link to={`/results/${selected}`} className="ml-auto inline-flex items-center gap-1 text-[11.5px] text-accent hover:underline">
              Full analysis <ArrowUpRight size={12} />
            </Link>
          </div>
          <div className="px-3 pb-2 pt-4">
            <TrendChart
              data={chartData}
              series={[{ key: "Score", name: "Segment score", color: "#42DCA0" }]}
              height={220}
              formatter={(value: number) => fmtScore(value)}
            />
          </div>
          <div className="grid gap-x-6 gap-y-1.5 border-t border-line-soft px-4 py-3 sm:grid-cols-2 xl:grid-cols-3">
            {sectionAverages.map((row) => (
              <div key={row.section} className="flex items-center justify-between gap-3 border-b border-line-soft py-1.5 last:border-0">
                <span className="text-[11.5px] text-muted">{row.section}</span>
                <span className="flex items-center gap-2">
                  <span className="text-[10px] text-faint">{row.count} seg</span>
                  <span className={cn("num text-[11.5px] font-medium", scoreColor(row.score))}>{fmtScore(row.score)}</span>
                </span>
              </div>
            ))}
          </div>
        </>
      ) : null}
    </div>
  );
}

export default function SentimentTrends() {
  const companies = useApi<{ companies: CompanyRow[] }>("/companies");
  const drift = useApi<{ threshold: number; drift: DriftAlert[] }>("/sentiment/drift");
  const topics = useApi<{ topics: TopicRow[] }>("/sentiment/topics");

  const rows = companies.data?.companies ?? [];
  const rated = rows.filter((row) => row.score !== null);
  const average = rated.length ? rated.reduce((sum, row) => sum + (row.score ?? 0), 0) / rated.length : null;
  const improving = (drift.data?.drift ?? []).filter((row) => row.direction === "improving" && row.threshold_met).length;
  const deteriorating = (drift.data?.drift ?? []).filter((row) => row.direction === "deteriorating" && row.threshold_met).length;

  const driftMap = useMemo(
    () => new Map((drift.data?.drift ?? []).map((row) => [row.ticker, row])),
    [drift.data],
  );

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Cross-sectional research"
        title="Sentiment trends"
        description="Compare company tone across earnings periods, inspect average market sentiment, and drill into a single call's internal timeline. Every point links back to stored transcript evidence."
        actions={
          <Link to="/drift" className="inline-flex h-9 items-center gap-2 rounded-lg border border-line px-3 text-[12px] text-muted hover:text-ink">
            <Activity size={13} /> Drift detection
          </Link>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Companies rated" value={rated.length} sub={`${rows.length} tracked`} icon={<Layers size={14} />} />
        <StatCard
          label="Mean latest score"
          value={fmtScore(average)}
          tone={average === null ? "default" : average > 0 ? "positive" : average < 0 ? "negative" : "default"}
          sub="Equal weighted"
          icon={<LineChart size={14} />}
        />
        <StatCard label="Improving signals" value={improving} tone="positive" sub="Above drift threshold" />
        <StatCard label="Deteriorating signals" value={deteriorating} tone="negative" sub="Above drift threshold" />
      </div>

      {companies.loading ? (
        <div className="panel p-4">
          <div className="skeleton h-72 rounded-lg" />
        </div>
      ) : companies.error ? (
        <div className="panel">
          <ErrorState message={companies.error} onRetry={companies.refetch} />
        </div>
      ) : rows.length === 0 ? (
        <div className="panel">
          <EmptyState title="No tracked companies" message="Analyze a transcript to begin building sentiment history." />
        </div>
      ) : (
        <>
          <SentimentTrendPanel companies={rows} title="Company vs average sentiment" height={300} />

          <TranscriptTimelinePanel />

          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
            <div className="panel overflow-hidden">
              <SectionHeader title="Latest score comparison" subtitle="Click a ticker for history, topics, and price context" />
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-left">
                  <thead className="border-b border-line bg-base/30">
                    <tr className="text-[10px] uppercase tracking-[0.1em] text-muted">
                      <th className="px-4 py-2.5 font-medium">Company</th>
                      <th className="px-3 py-2.5 text-right font-medium">Score</th>
                      <th className="px-3 py-2.5 font-medium">Direction</th>
                      <th className="px-3 py-2.5 text-right font-medium">Δ prior</th>
                      <th className="px-3 py-2.5 text-right font-medium">Confidence</th>
                      <th className="px-4 py-2.5 font-medium">Drift</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...rated]
                      .sort((a, b) => (b.score ?? 0) - (a.score ?? 0))
                      .map((row) => {
                        const driftRow = driftMap.get(row.ticker);
                        return (
                          <tr key={row.ticker} className="border-b border-line-soft last:border-0 hover:bg-white/[0.025]">
                            <td className="px-4 py-2.5">
                              <Link to={`/companies/${row.ticker}`} className="flex items-center gap-2">
                                <span className="num rounded border border-line bg-white/[0.04] px-1.5 py-0.5 text-[10.5px] font-semibold text-ink">
                                  {row.ticker}
                                </span>
                                <span className="truncate text-[12px] text-muted">{row.company}</span>
                              </Link>
                            </td>
                            <td className={cn("num px-3 py-2.5 text-right text-[12.5px] font-semibold", scoreColor(row.score))}>{fmtScore(row.score)}</td>
                            <td className="px-3 py-2.5">
                              <DirectionBadge label={row.label} />
                            </td>
                            <td className="px-3 py-2.5 text-right">
                              <span className={cn("num text-[11.5px]", scoreColor(row.delta))}>{fmtScore(row.delta)}</span>
                            </td>
                            <td className="num px-3 py-2.5 text-right text-[11.5px] text-muted">
                              {row.confidence === null ? "—" : `${Math.round(row.confidence * 100)}%`}
                            </td>
                            <td className="px-4 py-2.5">
                              {driftRow ? (
                                <Badge tone={driftRow.direction === "improving" ? "positive" : driftRow.direction === "deteriorating" ? "negative" : "muted"} dot>
                                  {driftRow.direction}
                                </Badge>
                              ) : (
                                <span className="text-[11px] text-faint">insufficient data</span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="panel overflow-hidden">
              <SectionHeader title="Topic attention" subtitle="Latest call per company, weighted by segment count" />
              {topics.loading ? (
                <div className="space-y-2 p-4">
                  {Array.from({ length: 6 }).map((_, index) => (
                    <div key={index} className="skeleton h-7 rounded" />
                  ))}
                </div>
              ) : topics.error ? (
                <ErrorState message={topics.error} onRetry={topics.refetch} />
              ) : (topics.data?.topics ?? []).length === 0 ? (
                <EmptyState title="No topic data" message="Topic extraction appears once a transcript has been analyzed." />
              ) : (
                <div className="space-y-2.5 px-4 py-3.5">
                  {(topics.data?.topics ?? []).slice(0, 10).map((topic) => (
                    <div key={topic.topic}>
                      <div className="mb-1 flex items-center justify-between gap-2 text-[11.5px]">
                        <span className="text-ink">{topic.topic}</span>
                        <span className="flex items-center gap-2">
                          <span className="text-[10px] text-faint">{topic.companies} cos</span>
                          <span className={cn("num font-medium", scoreColor(topic.score))}>{fmtScore(topic.score)}</span>
                        </span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.05]">
                        <div
                          className="h-full rounded-full"
                          style={{ width: `${Math.min(100, Math.abs(topic.score) * 100)}%`, background: topic.score >= 0 ? "#39D98A" : "#FF5C67" }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}
              <div className="border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
                Attention = segments mentioning the topic. Score = weighted tone of those segments.
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
