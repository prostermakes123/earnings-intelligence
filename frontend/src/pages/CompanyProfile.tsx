import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowUpRight,
  Building2,
  GitCompareArrows,
  LineChart,
  Plus,
  Quote,
  Star,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { CompanyProfile as Profile, WatchlistEntry } from "../lib/types";
import { cn, fmtDate, fmtScore, scoreColor, SERIES_COLORS } from "../lib/format";
import {
  Badge,
  Button,
  Confidence,
  Delta,
  DirectionBadge,
  EmptyState,
  ErrorState,
  KeyValue,
  SectionHeader,
  Select,
} from "../components/ui";
import { PriceChart, TrendChart } from "../components/charts";

interface CompareResponse {
  ticker: string;
  company_name: string;
  left: {
    transcript_id: number;
    period: string;
    earnings_date: string;
    score: number;
    label: string;
    confidence: number;
    management_score: number | null;
    topics: { topic: string; score: number; count: number; label: string; evidence: string }[];
    findings: { description: string; evidence: string; sentiment_score: number }[];
    outlook: { narrative: string; management_label: string; drivers: string[]; risks: string[] };
  };
  right: CompareResponse["left"];
  topic_changes: { topic: string; left_score: number | null; right_score: number | null; delta: number | null; note: string }[];
  score_delta: number;
}

function TopicBar({ score }: { score: number }) {
  const width = Math.min(100, Math.abs(score) * 100);
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.05]">
      <div
        className="h-full rounded-full"
        style={{ width: `${width}%`, background: score >= 0 ? "#39D98A" : "#FF5C67" }}
      />
    </div>
  );
}

export default function CompanyProfile() {
  const { ticker = "" } = useParams();
  const { data, error, loading, refetch } = useApi<Profile>(`/companies/${ticker}`);
  const watchlist = useApi<{ watchlist: WatchlistEntry[] }>("/watchlist");
  const [busy, setBusy] = useState(false);
  const [left, setLeft] = useState<number | null>(null);
  const [right, setRight] = useState<number | null>(null);
  const [compare, setCompare] = useState<CompareResponse | null>(null);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);

  const history = data?.history ?? [];
  const inWatchlist = Boolean(watchlist.data?.watchlist.some((entry) => entry.ticker === ticker));

  useEffect(() => {
    if (history.length >= 2) {
      setLeft((current) => current ?? history[history.length - 2].transcript_id);
      setRight((current) => current ?? history[history.length - 1].transcript_id);
    } else if (history.length === 1) {
      setLeft(history[0].transcript_id);
      setRight(history[0].transcript_id);
    }
  }, [history]);

  useEffect(() => {
    setCompare(null);
    setCompareError(null);
    if (!left || !right || left === right || history.length < 2) return;
    let alive = true;
    setCompareLoading(true);
    api
      .get<CompareResponse>(`/companies/${ticker}/compare?left=${left}&right=${right}`)
      .then((payload) => {
        if (alive) setCompare(payload);
      })
      .catch((err: Error) => {
        if (alive) setCompareError(err.message);
      })
      .finally(() => {
        if (alive) setCompareLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [left, right, ticker, history.length]);

  const trendData = useMemo(
    () =>
      history.map((row) => ({
        label: row.period.replace(/ (\d{4})$/, " '$1").replace("'20", "'"),
        date: row.earnings_date,
        Score: row.score,
        Management: row.management_score,
      })),
    [history],
  );

  async function toggleWatchlist() {
    if (!data) return;
    setBusy(true);
    try {
      if (inWatchlist) await api.del(`/watchlist/${data.company_id}`);
      else await api.post("/watchlist", { ticker: data.ticker });
      watchlist.refetch();
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="space-y-4">
        <div className="skeleton h-24 rounded-xl" />
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <div key={index} className="skeleton h-24 rounded-xl" />
          ))}
        </div>
        <div className="skeleton h-72 rounded-xl" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="panel">
        <ErrorState message={error ?? `Company ${ticker} is not tracked.`} onRetry={refetch} />
        <div className="border-t border-line-soft px-4 py-3 text-center">
          <Link to="/companies" className="text-[12px] text-accent hover:underline">
            Back to company explorer
          </Link>
        </div>
      </div>
    );
  }

  const { stats, topics, prices, latest, drift } = data;
  const positiveFindings = (latest?.findings ?? []).filter((finding) => finding.sentiment_score > 0.05);
  const negativeFindings = (latest?.findings ?? []).filter((finding) => finding.sentiment_score < -0.05);

  return (
    <div className="space-y-5 animate-fade-up">
      <div className="panel relative overflow-hidden p-5">
        <div className="pointer-events-none absolute -right-24 -top-24 h-64 w-64 rounded-full bg-accent/[0.05] blur-3xl" />
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="flex items-start gap-4">
            <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl border border-line bg-base/70">
              <span className="num text-[17px] font-bold tracking-tight text-ink">{data.ticker.slice(0, 5)}</span>
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-[24px] font-semibold tracking-tight text-ink">{data.company_name}</h1>
                <Badge tone="muted">{data.exchange || "—"}</Badge>
                {drift && (
                  <Badge tone={drift.direction === "improving" ? "positive" : drift.direction === "deteriorating" ? "negative" : "muted"} dot>
                    {drift.direction}
                  </Badge>
                )}
              </div>
              <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted">
                <span className="flex items-center gap-1.5">
                  <Building2 size={12} /> {data.industry}
                </span>
                <span>·</span>
                <span>{stats.calls_analyzed} analyzed calls</span>
                <span>·</span>
                <span>Latest {fmtDate(stats.latest_date)}</span>
                <span>·</span>
                <span className="num">{stats.price_points} price sessions</span>
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant={inWatchlist ? "secondary" : "secondary"} onClick={toggleWatchlist} loading={busy}>
              <Star size={13} className={inWatchlist ? "fill-neu text-neu" : ""} />
              {inWatchlist ? "In watchlist" : "Add to watchlist"}
            </Button>
            <Link
              to={`/analyzer?ticker=${data.ticker}`}
              className="inline-flex h-9 items-center gap-2 rounded-lg border border-accent/40 bg-accent px-4 text-[13px] font-semibold text-[#04120c] hover:bg-accent/90"
            >
              <Plus size={14} />
              New transcript
            </Link>
          </div>
        </div>

        <div className="mt-5 grid grid-cols-2 gap-3 border-t border-line-soft pt-4 sm:grid-cols-3 lg:grid-cols-5">
          <div>
            <div className="label">Latest score</div>
            <div className={cn("num mt-1 text-[22px] font-semibold", scoreColor(stats.latest_score))}>{fmtScore(stats.latest_score)}</div>
            <div className="mt-1 flex items-center gap-1.5">
              <DirectionBadge label={stats.latest_label ?? "unrated"} />
              <Delta value={stats.delta} />
            </div>
          </div>
          <div>
            <div className="label">Average score</div>
            <div className={cn("num mt-1 text-[22px] font-semibold", scoreColor(stats.average_score))}>{fmtScore(stats.average_score)}</div>
            <div className="mt-1 text-[10.5px] text-faint">Across all analyzed calls</div>
          </div>
          <div>
            <div className="label">Drift slope</div>
            <div className={cn("num mt-1 text-[22px] font-semibold", scoreColor(stats.drift_slope))}>{fmtScore(stats.drift_slope, 3)}</div>
            <div className="mt-1 text-[10.5px] text-faint">Per call, least squares</div>
          </div>
          <div>
            <div className="label">Management</div>
            <div className={cn("num mt-1 text-[22px] font-semibold", scoreColor(latest?.management_score))}>{fmtScore(latest?.management_score)}</div>
            <div className="mt-1 text-[10.5px] text-faint">Latest prepared remarks & answers</div>
          </div>
          <div>
            <div className="label">Confidence</div>
            <div className="num mt-1 text-[22px] font-semibold text-ink">
              {latest ? `${Math.round(latest.confidence * 100)}%` : "—"}
            </div>
            <div className="mt-1 text-[10.5px] text-faint">Latest call, lexicon engine</div>
          </div>
        </div>
      </div>

      {history.length === 0 ? (
        <div className="panel">
          <EmptyState
            title="No analyzed earnings calls"
            message="This company exists but has no stored transcript analysis yet. Upload a transcript to build its history."
            action={
              <Link to={`/analyzer?ticker=${data.ticker}`} className="text-[12px] font-medium text-accent hover:underline">
                Analyze the first transcript
              </Link>
            }
          />
        </div>
      ) : (
        <>
          <div className="grid gap-4 xl:grid-cols-3">
            <div className="panel overflow-hidden xl:col-span-2">
              <SectionHeader
                title="Sentiment history"
                subtitle="Overall score vs management-only score by earnings period"
                icon={<LineChart size={14} />}
                action={<Badge tone="muted">{history.length} calls</Badge>}
              />
              <div className="px-3 pb-2 pt-4">
                <TrendChart
                  data={trendData}
                  series={[
                    { key: "Score", name: "Overall", color: "#42DCA0" },
                    { key: "Management", name: "Management", color: SERIES_COLORS[1] },
                  ]}
                  height={240}
                />
              </div>
            </div>

            <div className="panel overflow-hidden">
              <SectionHeader
                title="Drift assessment"
                subtitle="Against the configured significance threshold"
                icon={drift?.direction === "improving" ? <TrendingUp size={14} /> : <TrendingDown size={14} />}
              />
              {drift ? (
                <div className="space-y-3 px-4 py-3.5">
                  <div className="flex items-center justify-between">
                    <Badge tone={drift.direction === "improving" ? "positive" : drift.direction === "deteriorating" ? "negative" : "muted"} dot>
                      {drift.direction}
                    </Badge>
                    <span className={cn("num text-[12px]", scoreColor(drift.total_delta))}>{fmtScore(drift.total_delta)} total</span>
                  </div>
                  <p className="text-[12px] leading-relaxed text-ink/90">{drift.message}</p>
                  {drift.evidence && (
                    <blockquote className="rounded-lg border border-line bg-base/40 p-2.5 text-[11.5px] italic leading-relaxed text-muted">
                      <Quote size={11} className="mb-1 text-faint" />
                      {drift.evidence}
                    </blockquote>
                  )}
                  <div className="space-y-0">
                    <KeyValue label="Calls analyzed" value={drift.calls_analyzed} />
                    <KeyValue label="Consecutive moves" value={drift.consecutive} />
                    <KeyValue label="Largest single change" value={fmtScore(drift.largest_change)} />
                    <KeyValue label="Threshold met" value={drift.threshold_met ? "Yes" : "No"} />
                  </div>
                  <Link to={`/results/${drift.latest_transcript_id}`} className="inline-flex items-center gap-1 text-[11.5px] font-medium text-accent hover:underline">
                    Open latest evidence <ArrowUpRight size={12} />
                  </Link>
                </div>
              ) : (
                <EmptyState title="Insufficient history" message="Drift detection needs at least two analyzed calls." />
              )}
            </div>
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <div className="panel overflow-hidden">
              <SectionHeader title="Financial topics" subtitle="Average score and change across analyzed calls" />
              <div className="space-y-2.5 px-4 py-3.5">
                {topics.length === 0 && <p className="py-4 text-center text-[12px] text-muted">No topics extracted.</p>}
                {topics.map((topic) => (
                  <div key={topic.topic}>
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <span className="text-[12px] text-ink">{topic.topic}</span>
                      <span className="flex items-center gap-2">
                        <span className="text-[10px] text-faint">{topic.calls} calls</span>
                        <Delta value={topic.delta} />
                        <span className={cn("num w-11 text-right text-[11.5px] font-medium", scoreColor(topic.average_score))}>
                          {fmtScore(topic.average_score)}
                        </span>
                      </span>
                    </div>
                    <TopicBar score={topic.average_score} />
                  </div>
                ))}
              </div>
            </div>

            <div className="panel overflow-hidden">
              <SectionHeader title="Price performance" subtitle="Daily closes from the configured market provider" />
              {prices.length > 1 ? (
                <>
                  <div className="px-3 pb-2 pt-4">
                    <PriceChart prices={prices} height={226} />
                  </div>
                  <div className="flex items-center justify-between border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
                    <span>{prices.length} sessions</span>
                    <span>
                      {prices[0]?.date} → {prices[prices.length - 1]?.date}
                    </span>
                  </div>
                </>
              ) : (
                <EmptyState
                  title="No price history"
                  message="Refresh market data in Settings to populate daily closes for this ticker."
                />
              )}
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader
              title="Earnings history"
              subtitle="Open any stored analysis, or use two calls in the comparison panel"
              action={<Badge tone="muted">{history.length} periods</Badge>}
            />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-left">
                <thead className="border-b border-line bg-base/30">
                  <tr className="text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2.5 font-medium">Period</th>
                    <th className="px-4 py-2.5 font-medium">Earnings date</th>
                    <th className="px-4 py-2.5 text-right font-medium">Score</th>
                    <th className="px-4 py-2.5 font-medium">Direction</th>
                    <th className="px-4 py-2.5 font-medium">Confidence</th>
                    <th className="px-4 py-2.5 font-medium">Source</th>
                    <th className="px-4 py-2.5 text-right font-medium">Analysis</th>
                  </tr>
                </thead>
                <tbody>
                  {[...history].reverse().map((row) => (
                    <tr key={row.call_id} className="border-b border-line-soft last:border-0 hover:bg-white/[0.025]">
                      <td className="px-4 py-2.5 text-[12.5px] text-ink">{row.period}</td>
                      <td className="num px-4 py-2.5 text-[12px] text-muted">{fmtDate(row.earnings_date)}</td>
                      <td className={cn("num px-4 py-2.5 text-right text-[12.5px] font-semibold", scoreColor(row.score))}>{fmtScore(row.score)}</td>
                      <td className="px-4 py-2.5">
                        <DirectionBadge label={row.label} />
                      </td>
                      <td className="px-4 py-2.5">
                        <Confidence value={row.confidence} />
                      </td>
                      <td className="px-4 py-2.5">
                        {row.source_type === "demo_fixture" ? <Badge tone="neutral">DEMO</Badge> : <Badge tone="muted">{row.source_type}</Badge>}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <Link to={`/results/${row.transcript_id}`} className="inline-flex items-center gap-1 text-[11.5px] font-medium text-accent hover:underline">
                          Open <ArrowUpRight size={12} />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader
              title="Quarter comparison"
              subtitle="Compare topic-level language between two analyzed calls"
              icon={<GitCompareArrows size={14} />}
            />
            <div className="flex flex-col gap-2 border-b border-line-soft px-4 py-3 sm:flex-row sm:items-end">
              <label className="block flex-1">
                <span className="label mb-1.5 block">Earlier call</span>
                <Select
                  value={left ?? ""}
                  onChange={(event) => setLeft(Number(event.target.value))}
                  className="h-9"
                >
                  {history.map((row) => (
                    <option key={row.transcript_id} value={row.transcript_id}>
                      {row.period} · {fmtDate(row.earnings_date, { month: "short", day: "numeric", year: "numeric" })}
                    </option>
                  ))}
                </Select>
              </label>
              <span className="hidden pb-2.5 text-faint sm:block">→</span>
              <label className="block flex-1">
                <span className="label mb-1.5 block">Later call</span>
                <Select
                  value={right ?? ""}
                  onChange={(event) => setRight(Number(event.target.value))}
                  className="h-9"
                >
                  {history.map((row) => (
                    <option key={row.transcript_id} value={row.transcript_id}>
                      {row.period} · {fmtDate(row.earnings_date, { month: "short", day: "numeric", year: "numeric" })}
                    </option>
                  ))}
                </Select>
              </label>
            </div>

            {history.length < 2 ? (
              <EmptyState title="Need two analyzed calls" message="Comparison becomes available once this company has two analyzed transcripts." />
            ) : left === right ? (
              <EmptyState title="Pick two different calls" message="Select an earlier and a later earnings call to compare." />
            ) : compareLoading ? (
              <div className="p-4">
                <div className="skeleton h-24 rounded-lg" />
              </div>
            ) : compareError ? (
              <ErrorState message={compareError} />
            ) : compare ? (
              <div className="grid gap-0 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
                <div className="border-b border-line-soft p-4 lg:border-b-0 lg:border-r">
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="text-[11px] text-muted">
                        {compare.left.period} → {compare.right.period}
                      </div>
                      <div className="mt-1 flex items-baseline gap-2">
                        <span className={cn("num text-[26px] font-semibold", scoreColor(compare.right.score))}>
                          {fmtScore(compare.right.score)}
                        </span>
                        <Delta value={compare.score_delta} />
                      </div>
                    </div>
                    <DirectionBadge label={compare.right.label} />
                  </div>
                  <div className="mt-3 space-y-0">
                    <KeyValue label="Earlier confidence" value={`${Math.round(compare.left.confidence * 100)}%`} />
                    <KeyValue label="Later confidence" value={`${Math.round(compare.right.confidence * 100)}%`} />
                    <KeyValue label="Earlier management" value={fmtScore(compare.left.management_score)} />
                    <KeyValue label="Later management" value={fmtScore(compare.right.management_score)} />
                  </div>
                  <p className="mt-3 text-[11.5px] leading-relaxed text-muted">{compare.right.outlook.narrative}</p>
                  <div className="mt-3 flex gap-2">
                    <Link to={`/results/${compare.left.transcript_id}`} className="text-[11px] text-accent hover:underline">
                      Earlier analysis
                    </Link>
                    <Link to={`/results/${compare.right.transcript_id}`} className="text-[11px] text-accent hover:underline">
                      Later analysis
                    </Link>
                  </div>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[420px] text-left">
                    <thead className="border-b border-line bg-base/30">
                      <tr className="text-[10px] uppercase tracking-[0.1em] text-muted">
                        <th className="px-4 py-2 font-medium">Topic</th>
                        <th className="px-3 py-2 text-right font-medium">Earlier</th>
                        <th className="px-3 py-2 text-right font-medium">Later</th>
                        <th className="px-3 py-2 text-right font-medium">Δ</th>
                        <th className="px-4 py-2 font-medium">Signal</th>
                      </tr>
                    </thead>
                    <tbody>
                      {compare.topic_changes.map((row) => (
                        <tr key={row.topic} className="border-b border-line-soft last:border-0">
                          <td className="px-4 py-2 text-[12px] text-ink">{row.topic}</td>
                          <td className={cn("num px-3 py-2 text-right text-[11.5px]", scoreColor(row.left_score))}>{fmtScore(row.left_score)}</td>
                          <td className={cn("num px-3 py-2 text-right text-[11.5px]", scoreColor(row.right_score))}>{fmtScore(row.right_score)}</td>
                          <td className="px-3 py-2 text-right">
                            <Delta value={row.delta} />
                          </td>
                          <td className="px-4 py-2 text-[11px] text-muted">{row.note}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}
          </div>

          {latest && (positiveFindings.length > 0 || negativeFindings.length > 0) && (
            <div className="grid gap-4 lg:grid-cols-2">
              <div className="panel overflow-hidden">
                <SectionHeader title="Positive highlights" subtitle={`From ${latest.period} · click through for transcript evidence`} />
                <div className="divide-y divide-line-soft">
                  {positiveFindings.slice(0, 3).map((finding) => (
                    <Link key={finding.ordinal} to={`/results/${latest.transcript_id}`} className="block px-4 py-3 hover:bg-white/[0.025]">
                      <div className="flex items-center justify-between gap-2">
                        <Badge tone="positive">{finding.topic}</Badge>
                        <span className="num text-[11px] text-pos">{fmtScore(finding.sentiment_score)}</span>
                      </div>
                      <p className="mt-1.5 text-[12px] text-ink">{finding.description}</p>
                      <p className="mt-1 line-clamp-2 text-[11px] italic leading-relaxed text-muted">“{finding.evidence}”</p>
                    </Link>
                  ))}
                  {positiveFindings.length === 0 && <EmptyState title="No positive highlights" message="No segment cleared the positive evidence threshold." />}
                </div>
              </div>
              <div className="panel overflow-hidden">
                <SectionHeader title="Negative highlights" subtitle={`From ${latest.period} · click through for transcript evidence`} />
                <div className="divide-y divide-line-soft">
                  {negativeFindings.slice(0, 3).map((finding) => (
                    <Link key={finding.ordinal} to={`/results/${latest.transcript_id}`} className="block px-4 py-3 hover:bg-white/[0.025]">
                      <div className="flex items-center justify-between gap-2">
                        <Badge tone="negative">{finding.topic}</Badge>
                        <span className="num text-[11px] text-neg">{fmtScore(finding.sentiment_score)}</span>
                      </div>
                      <p className="mt-1.5 text-[12px] text-ink">{finding.description}</p>
                      <p className="mt-1 line-clamp-2 text-[11px] italic leading-relaxed text-muted">“{finding.evidence}”</p>
                    </Link>
                  ))}
                  {negativeFindings.length === 0 && <EmptyState title="No negative highlights" message="No segment cleared the negative evidence threshold." />}
                </div>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
