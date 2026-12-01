import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Building2, FileText, Plus, Search } from "lucide-react";
import { useApi } from "../lib/hooks";
import type { CompanyRow } from "../lib/types";
import { cn, fmtDate, fmtScore, scoreColor } from "../lib/format";
import { Badge, Button, EmptyState, ErrorState, Input, PageHeader, Select, StatCard } from "../components/ui";
import { SentimentTable } from "../components/SentimentTable";

interface CompaniesResponse {
  companies: CompanyRow[];
  count: number;
}

export default function Companies() {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const industry = params.get("industry") ?? "all";
  const { data, error, loading, refetch } = useApi<CompaniesResponse>("/companies");

  const rows = data?.companies ?? [];
  const industries = useMemo(
    () => [...new Set(rows.map((row) => row.industry).filter(Boolean))].sort(),
    [rows],
  );

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return rows.filter((row) => {
      if (industry !== "all" && row.industry !== industry) return false;
      if (needle && !row.ticker.toLowerCase().includes(needle) && !row.company.toLowerCase().includes(needle)) {
        return false;
      }
      return true;
    });
  }, [rows, query, industry]);

  function update(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }

  const rated = rows.filter((row) => row.score !== null);
  const average = rated.length ? rated.reduce((sum, row) => sum + (row.score ?? 0), 0) / rated.length : null;
  const latest = rows
    .map((row) => row.earnings_date)
    .filter((value): value is string => Boolean(value))
    .sort()
    .at(-1);

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Universe"
        title="Company explorer"
        description="Every company with an analyzed earnings call. Open a profile for sentiment history, topic detail, price context, and quarter-by-quarter comparison."
        actions={
          <Link
            to="/analyzer"
            className="inline-flex h-9 items-center gap-2 rounded-lg border border-accent/40 bg-accent px-4 text-[13px] font-semibold text-[#04120c] hover:bg-accent/90"
          >
            <Plus size={14} />
            Add via transcript
          </Link>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Tracked companies" value={rows.length} sub={`${industries.length} industries`} icon={<Building2 size={14} />} />
        <StatCard
          label="Rated companies"
          value={rated.length}
          sub={`${rows.length - rated.length} without an analyzed call`}
          icon={<FileText size={14} />}
        />
        <StatCard
          label="Mean latest score"
          value={fmtScore(average)}
          tone={average === null ? "default" : average > 0 ? "positive" : average < 0 ? "negative" : "default"}
          sub="Latest call per company"
        />
        <StatCard label="Latest earnings date" value={fmtDate(latest, { month: "short", day: "numeric" })} sub={latest ? latest.slice(0, 4) : "No calls"} />
      </div>

      <div className="panel flex flex-col gap-3 p-3.5 md:flex-row md:items-center md:justify-between">
        <div className="flex flex-1 flex-col gap-2 sm:flex-row sm:items-center">
          <div className="relative w-full sm:max-w-xs">
            <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-faint" />
            <Input
              value={query}
              onChange={(event) => update("q", event.target.value)}
              placeholder="Search ticker or company…"
              style={{ paddingLeft: 32 }}
            />
          </div>
          <Select
            value={industry}
            onChange={(event) => update("industry", event.target.value === "all" ? "" : event.target.value)}
            className="w-full sm:w-[190px]"
            aria-label="Filter industry"
          >
            <option value="all">All industries</option>
            {industries.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone="muted">{filtered.length} shown</Badge>
          {(query || industry !== "all") && (
            <Button size="sm" variant="ghost" onClick={() => setParams({}, { replace: true })}>
              Clear filters
            </Button>
          )}
        </div>
      </div>

      {loading ? (
        <div className="panel p-4">
          <div className="skeleton h-10 rounded-md" />
          {Array.from({ length: 6 }).map((_, index) => (
            <div key={index} className="skeleton mt-2 h-11 rounded-md" />
          ))}
        </div>
      ) : error ? (
        <div className="panel">
          <ErrorState message={error} onRetry={refetch} />
        </div>
      ) : filtered.length === 0 ? (
        <div className="panel">
          <EmptyState
            title="No companies match"
            message="Try a different ticker, company name, or industry filter."
            action={
              <Button size="sm" onClick={() => setParams({}, { replace: true })}>
                Clear filters
              </Button>
            }
          />
        </div>
      ) : (
        <SentimentTable rows={filtered} title="Company universe" subtitle="Filtered view of tracked issuers" />
      )}

      {rows.length > 0 && (
        <div className="panel overflow-hidden">
          <div className="border-b border-line-soft px-4 py-3">
            <h2 className="text-[13px] font-semibold text-ink">Industry coverage</h2>
            <p className="mt-0.5 text-[11.5px] text-muted">Latest sentiment by industry group, equal weighted</p>
          </div>
          <div className="grid gap-x-6 gap-y-1 px-4 py-3 sm:grid-cols-2 xl:grid-cols-3">
            {[...new Set(rows.map((row) => row.industry))].sort().map((name) => {
              const group = rows.filter((row) => row.industry === name && row.score !== null);
              const score = group.length ? group.reduce((sum, row) => sum + (row.score ?? 0), 0) / group.length : null;
              return (
                <button
                  key={name}
                  onClick={() => update("industry", name)}
                  className="flex items-center justify-between gap-3 border-b border-line-soft py-2 text-left last:border-0 hover:text-ink"
                >
                  <span className="text-[12px] text-muted">{name}</span>
                  <span className="flex items-center gap-3">
                    <span className="text-[10.5px] text-faint">{group.length} rated</span>
                    <span className={cn("num text-[12px] font-semibold", scoreColor(score))}>{fmtScore(score)}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
