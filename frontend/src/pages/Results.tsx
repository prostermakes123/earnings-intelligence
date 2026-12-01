import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowUpRight,
  Building2,
  Clock,
  FileText,
  Filter,
  Quote,
  ShieldAlert,
  Sparkles,
  Target,
  Trash2,
} from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { ResultPayload, Segment } from "../lib/types";
import { cn, fmtDate, fmtDateTime, fmtScore, scoreColor, strengthText } from "../lib/format";
import {
  Badge,
  Button,
  Confidence,
  DirectionBadge,
  EmptyState,
  ErrorState,
  LinkArrow,
  SectionHeader,
  Tabs,
} from "../components/ui";
import { DistributionChart, TrendChart } from "../components/charts";

function ScoreBlock({
  label,
  value,
  sub,
  tone,
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: string;
}) {
  return (
    <div className="panel p-3.5">
      <div className="label">{label}</div>
      <div className={cn("num mt-2 text-[22px] font-semibold leading-none", tone ?? "text-ink")}>{value}</div>
      {sub && <div className="mt-1.5 text-[10.5px] text-muted">{sub}</div>}
    </div>
  );
}

export default function Results() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { data, error, loading, refetch } = useApi<ResultPayload>(`/transcripts/${id}`);
  const [activeOrdinal, setActiveOrdinal] = useState<number | null>(null);
  const [segmentFilter, setSegmentFilter] = useState<"all" | "management" | "analyst" | "positive" | "negative">("all");
  const [findingFilter, setFindingFilter] = useState<"all" | "positive" | "negative">("all");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    if (activeOrdinal === null) return;
    const element = document.getElementById(`segment-${activeOrdinal}`);
    if (element) element.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [activeOrdinal]);

  const timeline = useMemo(
    () =>
      (data?.segments ?? []).map((segment) => ({
        label: `${segment.ordinal}`,
        ordinal: segment.ordinal,
        Score: segment.score,
        section: segment.section,
        speaker: segment.speaker,
      })),
    [data],
  );

  const sectionSummary = useMemo(() => {
    const groups = new Map<string, { total: number; count: number; positive: number; negative: number }>();
    (data?.segments ?? []).forEach((segment) => {
      const row = groups.get(segment.section) ?? { total: 0, count: 0, positive: 0, negative: 0 };
      row.total += segment.score;
      row.count += 1;
      if (segment.score > 0.1) row.positive += 1;
      if (segment.score < -0.1) row.negative += 1;
      groups.set(segment.section, row);
    });
    return [...groups.entries()].map(([section, row]) => ({
      section,
      score: row.total / row.count,
      count: row.count,
      positive: row.positive,
      negative: row.negative,
    }));
  }, [data]);

  const segments = useMemo(() => {
    if (!data) return [];
    return data.segments.filter((segment) => {
      if (segmentFilter === "management") return ["CEO", "CFO", "Executive"].includes(segment.role);
      if (segmentFilter === "analyst") return segment.role === "Analyst";
      if (segmentFilter === "positive") return segment.score >= 0.2;
      if (segmentFilter === "negative") return segment.score <= -0.2;
      return true;
    });
  }, [data, segmentFilter]);

  const findings = useMemo(() => {
    if (!data) return [];
    if (findingFilter === "positive") return data.findings.filter((finding) => finding.sentiment_score > 0);
    if (findingFilter === "negative") return data.findings.filter((finding) => finding.sentiment_score < 0);
    return data.findings;
  }, [data, findingFilter]);

  async function remove() {
    if (!data) return;
    setDeleting(true);
    try {
      await api.del(`/transcripts/${data.transcript_id}`);
      navigate(`/companies/${data.company.ticker}`);
    } finally {
      setDeleting(false);
    }
  }

  if (loading) {
    return (
      <div className="space-y-4">
        <div className="skeleton h-32 rounded-xl" />
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
          {Array.from({ length: 7 }).map((_, index) => (
            <div key={index} className="skeleton h-24 rounded-xl" />
          ))}
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="skeleton h-64 rounded-xl" />
          <div className="skeleton h-64 rounded-xl" />
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="panel">
        <ErrorState message={error ?? "Transcript analysis not found."} onRetry={refetch} />
        <div className="border-t border-line-soft px-4 py-3 text-center">
          <Link to="/companies" className="text-[12px] text-accent hover:underline">
            Back to companies
          </Link>
        </div>
      </div>
    );
  }

  const { result, outlook, topics } = data;
  const positiveSegments = data.segments.filter((segment) => segment.score >= 0.35).slice(0, 3);
  const negativeSegments = data.segments.filter((segment) => segment.score <= -0.35).slice(0, 3);

  return (
    <div className="space-y-5 animate-fade-up">
      <div className="flex items-center gap-2 text-[11.5px] text-muted">
        <button onClick={() => navigate(-1)} className="inline-flex items-center gap-1 hover:text-ink">
          <ArrowLeft size={13} /> Back
        </button>
        <span className="text-faint">/</span>
        <Link to={`/companies/${data.company.ticker}`} className="hover:text-ink">
          {data.company.ticker}
        </Link>
        <span className="text-faint">/</span>
        <span className="text-ink">{data.call.period} analysis</span>
      </div>

      <div className="panel relative overflow-hidden p-5">
        <div className="pointer-events-none absolute -right-20 -top-24 h-64 w-64 rounded-full bg-accent/[0.05] blur-3xl" />
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="num rounded-md border border-line bg-white/[0.04] px-2 py-0.5 text-[12px] font-semibold text-ink">
                {data.company.ticker}
              </span>
              <h1 className="text-[23px] font-semibold tracking-tight text-ink">{data.company.company_name}</h1>
              {data.is_demo && <Badge tone="neutral">DEMO TRANSCRIPT</Badge>}
              {!data.is_demo && <Badge tone="accent">{data.source_type}</Badge>}
            </div>
            <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted">
              <span className="flex items-center gap-1.5">
                <FileText size={12} /> {data.call.period}
              </span>
              <span>·</span>
              <span className="flex items-center gap-1.5">
                <Clock size={12} /> Earnings {fmtDate(data.call.earnings_date)}
              </span>
              <span>·</span>
              <span className="flex items-center gap-1.5">
                <Building2 size={12} /> {data.company.industry}
              </span>
              <span>·</span>
              <span className="num">{result.model_name}</span>
            </p>
            <p className="mt-2 max-w-3xl text-[12px] leading-relaxed text-muted">
              {strengthText(result.overall_score)} management language across {data.segments.length} segments.
              {result.created_at && ` Analyzed ${fmtDateTime(result.created_at)}.`}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Link
              to={`/companies/${data.company.ticker}`}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-[12px] text-muted hover:text-ink"
            >
              Company profile <ArrowUpRight size={12} />
            </Link>
            <Link
              to={`/analyzer?ticker=${data.company.ticker}`}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-[12px] text-muted hover:text-ink"
            >
              <Sparkles size={12} /> New analysis
            </Link>
            {confirmDelete ? (
              <div className="flex items-center gap-1.5">
                <Button size="sm" variant="danger" onClick={remove} loading={deleting}>
                  Confirm delete
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(false)}>
                  Cancel
                </Button>
              </div>
            ) : (
              <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(true)} title="Delete this analysis">
                <Trash2 size={13} />
              </Button>
            )}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
        <ScoreBlock label="Overall sentiment" value={fmtScore(result.overall_score)} sub={result.strength} tone={scoreColor(result.overall_score)} />
        <ScoreBlock
          label="Direction"
          value={result.sentiment_label.charAt(0).toUpperCase() + result.sentiment_label.slice(1)}
          sub="Weighted classification"
          tone={scoreColor(result.overall_score)}
        />
        <ScoreBlock label="Model confidence" value={`${Math.round(result.confidence * 100)}%`} sub="Segment aggregation" />
        <ScoreBlock label="Positive segments" value={String(result.positive_count)} sub={`${Math.round((100 * result.positive_count) / data.segments.length)}% of segments`} tone="text-pos" />
        <ScoreBlock label="Neutral segments" value={String(result.neutral_count)} sub={`${Math.round((100 * result.neutral_count) / data.segments.length)}% of segments`} tone="text-neu" />
        <ScoreBlock label="Negative segments" value={String(result.negative_count)} sub={`${Math.round((100 * result.negative_count) / data.segments.length)}% of segments`} tone="text-neg" />
        <ScoreBlock label="Important findings" value={String(data.findings.length)} sub={`${result.forward_looking_pct.toFixed(0)}% forward-looking`} tone="text-accent" />
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.45fr)]">
        <div className="panel overflow-hidden">
          <SectionHeader title="Sentiment distribution" subtitle="Segment-level classifications" />
          <div className="px-3 pb-2 pt-4">
            <DistributionChart positive={result.positive_count} neutral={result.neutral_count} negative={result.negative_count} height={212} />
          </div>
          <div className="flex items-center justify-between border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
            <span>{data.segments.length} analyzed segments</span>
            <span>Operator remarks excluded from findings</span>
          </div>
        </div>

        <div className="panel overflow-hidden">
          <SectionHeader
            title="Sentiment timeline"
            subtitle="Score by segment ordinal through the call"
            action={<Badge tone="muted">{data.timeline.length} points</Badge>}
          />
          <div className="px-3 pb-2 pt-4">
            <TrendChart
              data={timeline}
              series={[{ key: "Score", name: "Segment score", color: "#42DCA0" }]}
              height={212}
              formatter={(value: number) => fmtScore(value)}
            />
          </div>
          <div className="flex items-center justify-between border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
            <span>Early prepared remarks → Q&A → closing</span>
            <span>Hover for segment score</span>
          </div>
        </div>
      </div>

      <div className="panel overflow-hidden">
        <SectionHeader
          title="Section breakdown"
          subtitle="How tone shifts between prepared remarks, guidance, questions and answers"
        />
        <div className="grid gap-x-6 gap-y-2 px-4 py-3 md:grid-cols-2 xl:grid-cols-3">
          {sectionSummary.map((row) => (
            <div key={row.section} className="flex items-center justify-between gap-3 border-b border-line-soft py-2 last:border-0">
              <div>
                <div className="text-[12px] text-ink">{row.section}</div>
                <div className="text-[10px] text-faint">
                  {row.count} segments · {row.positive} pos / {row.negative} neg
                </div>
              </div>
              <span className={cn("num text-[12.5px] font-semibold", scoreColor(row.score))}>{fmtScore(row.score)}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="panel overflow-hidden">
          <SectionHeader title="Positive highlights" subtitle="Highest-scoring statements with evidence" />
          <div className="divide-y divide-line-soft">
            {positiveSegments.length === 0 && <EmptyState title="No strong positive statements" message="No segment scored ≥ +0.35." />}
            {positiveSegments.map((segment) => (
              <button
                key={segment.ordinal}
                onClick={() => setActiveOrdinal(segment.ordinal)}
                className="block w-full px-4 py-3 text-left hover:bg-white/[0.025]"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10.5px] text-faint">
                    {segment.speaker} · {segment.section}
                  </span>
                  <span className="num text-[11.5px] font-semibold text-pos">{fmtScore(segment.score)}</span>
                </div>
                <p className="mt-1 line-clamp-3 text-[11.5px] leading-relaxed text-ink/90">“{segment.text}”</p>
              </button>
            ))}
          </div>
        </div>
        <div className="panel overflow-hidden">
          <SectionHeader title="Negative highlights" subtitle="Highest-risk statements with evidence" />
          <div className="divide-y divide-line-soft">
            {negativeSegments.length === 0 && <EmptyState title="No strong negative statements" message="No segment scored ≤ −0.35." />}
            {negativeSegments.map((segment) => (
              <button
                key={segment.ordinal}
                onClick={() => setActiveOrdinal(segment.ordinal)}
                className="block w-full px-4 py-3 text-left hover:bg-white/[0.025]"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10.5px] text-faint">
                    {segment.speaker} · {segment.section}
                  </span>
                  <span className="num text-[11.5px] font-semibold text-neg">{fmtScore(segment.score)}</span>
                </div>
                <p className="mt-1 line-clamp-3 text-[11.5px] leading-relaxed text-ink/90">“{segment.text}”</p>
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="panel overflow-hidden">
        <SectionHeader
          title="Key findings"
          subtitle="Ranked by importance × sentiment magnitude · click to jump to the source segment"
          icon={<Target size={14} />}
          action={
            <Tabs
              tabs={[
                { value: "all", label: "All", count: data.findings.length },
                { value: "positive", label: "Positive", count: data.findings.filter((finding) => finding.sentiment_score > 0).length },
                { value: "negative", label: "Negative", count: data.findings.filter((finding) => finding.sentiment_score < 0).length },
              ]}
              value={findingFilter}
              onChange={(value) => setFindingFilter(value)}
            />
          }
        />
        {findings.length === 0 ? (
          <EmptyState title="No material findings" message="The transcript did not contain statements above the materiality threshold." />
        ) : (
          <div className="divide-y divide-line-soft">
            {findings.map((finding, index) => (
              <button
                key={`${finding.ordinal}-${index}`}
                onClick={() => setActiveOrdinal(finding.ordinal)}
                className="block w-full px-4 py-3.5 text-left transition-colors hover:bg-white/[0.025]"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="num text-[10px] text-faint">#{index + 1}</span>
                  <Badge tone={finding.sentiment_score > 0 ? "positive" : finding.sentiment_score < 0 ? "negative" : "neutral"}>
                    {finding.event_type.replaceAll("_", " ")}
                  </Badge>
                  <Badge tone="muted">{finding.topic}</Badge>
                  <span className="num ml-auto text-[11.5px] font-semibold" style={{ color: finding.sentiment_score > 0 ? "#39D98A" : "#FF5C67" }}>
                    {fmtScore(finding.sentiment_score)}
                  </span>
                </div>
                <p className="mt-1.5 text-[12.5px] font-medium text-ink">{finding.description}</p>
                <div className="mt-2 rounded-lg border border-line bg-base/40 p-2.5">
                  <Quote size={11} className="mb-1 text-faint" />
                  <p className="text-[11.5px] italic leading-relaxed text-muted">{finding.evidence}</p>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10.5px] text-faint">
                  <span>{finding.speaker}</span>
                  <span>·</span>
                  <span>{finding.role}</span>
                  <span>·</span>
                  <span>{finding.section}</span>
                  <span>·</span>
                  <span>confidence {(finding.confidence * 100).toFixed(0)}%</span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-muted">
                  <span className="text-ink/80">Why it matters: </span>
                  {finding.why_it_matters}
                </p>
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <div className="panel overflow-hidden">
          <SectionHeader
            title="Management outlook"
            subtitle="Grounded in detected guidance, demand, margin and risk statements"
            icon={<ShieldAlert size={14} />}
            action={<Badge tone="accent">{outlook.management_label}</Badge>}
          />
          <div className="space-y-3 p-4">
            <div className="grid grid-cols-3 gap-3">
              <div>
                <div className="label">Management score</div>
                <div className={cn("num mt-1 text-[19px] font-semibold", scoreColor(outlook.management_score))}>{fmtScore(outlook.management_score)}</div>
              </div>
              <div>
                <div className="label">Confidence</div>
                <div className="num mt-1 text-[19px] font-semibold text-ink">{Math.round(outlook.confidence * 100)}%</div>
              </div>
              <div>
                <div className="label">Forward-looking</div>
                <div className="num mt-1 text-[19px] font-semibold text-ink">{outlook.forward_looking_pct.toFixed(0)}%</div>
              </div>
            </div>
            <p className="rounded-lg border border-line bg-base/40 p-3 text-[12px] leading-relaxed text-ink/90">{outlook.narrative}</p>
            <div className="grid gap-2 sm:grid-cols-2">
              <div>
                <div className="label mb-1.5">Constructive</div>
                <div className="flex flex-wrap gap-1.5">
                  {outlook.drivers.length === 0 && <span className="text-[11px] text-faint">None detected</span>}
                  {outlook.drivers.map((driver) => (
                    <Badge key={driver} tone="positive">
                      {driver}
                    </Badge>
                  ))}
                </div>
              </div>
              <div>
                <div className="label mb-1.5">Cautious</div>
                <div className="flex flex-wrap gap-1.5">
                  {outlook.risks.length === 0 && <span className="text-[11px] text-faint">None detected</span>}
                  {outlook.risks.map((risk) => (
                    <Badge key={risk} tone="negative">
                      {risk}
                    </Badge>
                  ))}
                </div>
              </div>
            </div>
            <div className="space-y-2 border-t border-line-soft pt-3">
              {outlook.sections.map((section) => (
                <div key={section.topic}>
                  <div className="flex items-center justify-between text-[11.5px]">
                    <span className="text-muted">
                      {section.topic} <span className="text-faint">· {section.count} segments</span>
                    </span>
                    <span className={cn("num font-medium", scoreColor(section.score))}>{fmtScore(section.score)}</span>
                  </div>
                  <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.05]">
                    <div
                      className="h-full rounded-full"
                      style={{ width: `${Math.min(100, Math.abs(section.score) * 100)}%`, background: section.score >= 0 ? "#39D98A" : "#FF5C67" }}
                    />
                  </div>
                  <p className="mt-1 line-clamp-1 text-[10.5px] italic text-faint">“{section.evidence}”</p>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="panel overflow-hidden">
          <SectionHeader title="Financial topics" subtitle="Detected themes, weighted by segment count" />
          <div className="divide-y divide-line-soft">
            {topics.map((topic) => (
              <div key={topic.topic} className="px-4 py-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12px] text-ink">{topic.topic}</span>
                  <span className="flex items-center gap-2">
                    <span className="text-[10px] text-faint">{topic.count} seg</span>
                    <span className={cn("num text-[11.5px] font-medium", scoreColor(topic.score))}>{fmtScore(topic.score)}</span>
                  </span>
                </div>
                <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-white/[0.05]">
                  <div
                    className="h-full rounded-full"
                    style={{ width: `${Math.min(100, Math.abs(topic.score) * 100)}%`, background: topic.score >= 0 ? "#39D98A" : "#FF5C67" }}
                  />
                </div>
                <p className="mt-1 line-clamp-1 text-[10.5px] text-faint">{topic.evidence}</p>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="panel overflow-hidden">
        <SectionHeader
          title="Transcript evidence"
          subtitle="Full analyzed text · click a finding above to jump to its segment"
          icon={<FileText size={14} />}
          action={
            <div className="flex items-center gap-2">
              <Filter size={12} className="text-faint" />
              <Tabs
                tabs={[
                  { value: "all", label: "All" },
                  { value: "management", label: "Mgmt" },
                  { value: "analyst", label: "Analyst" },
                  { value: "positive", label: "Pos" },
                  { value: "negative", label: "Neg" },
                ]}
                value={segmentFilter}
                onChange={(value) => setSegmentFilter(value)}
              />
            </div>
          }
        />
        {segments.length === 0 ? (
          <EmptyState title="No segments match this filter" message="Choose a different speaker or sentiment filter." />
        ) : (
          <div className="max-h-[640px] space-y-0 overflow-y-auto">
            {segments.map((segment) => (
              <SegmentRow
                key={segment.ordinal}
                segment={segment}
                active={activeOrdinal === segment.ordinal}
                onSelect={() => setActiveOrdinal(segment.ordinal)}
              />
            ))}
          </div>
        )}
        <div className="flex items-center justify-between border-t border-line-soft px-4 py-2 text-[10.5px] text-faint">
          <span>{segments.length} of {data.segments.length} segments shown</span>
          <span>Segment text is stored verbatim; scores are model output</span>
        </div>
      </div>

      <div className="panel border-neu/20 bg-neu/[0.03] p-4">
        <div className="flex items-start gap-2.5">
          <AlertTriangle size={15} className="mt-0.5 shrink-0 text-neu" />
          <div className="text-[11.5px] leading-relaxed text-muted">
            <span className="font-medium text-neu">Research use only.</span> Sentiment scores describe language, not
            expected returns. Findings quote the transcript verbatim; the model can misread sarcasm, hedging, or
            complex conditional statements. {data.is_demo && "This transcript is a synthetic demo fixture, not a real earnings call. "}
            Verify against the original filing before making any decision.
          </div>
        </div>
      </div>

      <div className="flex items-center justify-between">
        <Link to={`/companies/${data.company.ticker}`} className="inline-flex items-center gap-1.5 text-[12px] text-muted hover:text-ink">
          <ArrowLeft size={13} /> All {data.company.ticker} analyses
        </Link>
        <Link to={`/companies/${data.company.ticker}`} className="text-[12px] text-accent hover:underline">
          <LinkArrow>Open company profile</LinkArrow>
        </Link>
      </div>
    </div>
  );
}

function SegmentRow({ segment, active, onSelect }: { segment: Segment; active: boolean; onSelect: () => void }) {
  const tone =
    segment.score >= 0.2 ? "border-l-pos/70" : segment.score <= -0.2 ? "border-l-neg/70" : "border-l-line";
  return (
    <div
      id={`segment-${segment.ordinal}`}
      onClick={onSelect}
      className={cn(
        "cursor-pointer border-b border-l-2 border-b-line-soft px-4 py-3 transition-colors",
        tone,
        active ? "bg-accent/[0.05]" : "hover:bg-white/[0.02]",
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="num text-[10px] text-faint">#{segment.ordinal}</span>
        <span className="text-[11.5px] font-medium text-ink">{segment.speaker}</span>
        <Badge tone="muted">{segment.role}</Badge>
        <span className="text-[10px] text-faint">{segment.section}</span>
        {segment.forward_looking && <Badge tone="info">forward-looking</Badge>}
        <span className={cn("num ml-auto text-[11.5px] font-semibold", scoreColor(segment.score))}>{fmtScore(segment.score)}</span>
      </div>
      <p className="mt-1.5 text-[12px] leading-relaxed text-ink/85">{segment.text}</p>
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        <Confidence value={segment.confidence} />
        {segment.topics.map((topic) => (
          <span key={topic} className="rounded border border-line bg-white/[0.02] px-1.5 py-0.5 text-[9.5px] text-muted">
            {topic}
          </span>
        ))}
      </div>
    </div>
  );
}
