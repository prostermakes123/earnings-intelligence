import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight, CalendarClock, Plus, Search, Star, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { CompanyRow, WatchlistEntry } from "../lib/types";
import { cn, fmtDate, fmtScore, scoreColor } from "../lib/format";
import {
  Badge,
  Button,
  Delta,
  DirectionBadge,
  EmptyState,
  ErrorState,
  PageHeader,
  Input,
  Select,
  StatCard,
} from "../components/ui";

export default function Watchlist() {
  const watchlist = useApi<{ watchlist: WatchlistEntry[] }>("/watchlist");
  const companies = useApi<{ companies: CompanyRow[] }>("/companies");
  const [ticker, setTicker] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  const entries = watchlist.data?.watchlist ?? [];
  const tracked = companies.data?.companies ?? [];

  const available = useMemo(
    () =>
      tracked
        .filter((row) => !entries.some((entry) => entry.ticker === row.ticker))
        .filter((row) =>
          !query.trim() ||
          `${row.ticker} ${row.company}`.toLowerCase().includes(query.trim().toLowerCase()),
        ),
    [tracked, entries, query],
  );

  const ratedEntries = entries.filter((entry) => entry.score !== null && entry.score !== undefined);
  const average = ratedEntries.length
    ? ratedEntries.reduce((sum, entry) => sum + (entry.score ?? 0), 0) / ratedEntries.length
    : null;

  async function add(value: string) {
    if (!value) return;
    setBusy(value);
    setError(null);
    try {
      await api.post("/watchlist", { ticker: value });
      setTicker("");
      watchlist.refetch();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add company.");
    } finally {
      setBusy(null);
    }
  }

  async function remove(companyId: number, symbol: string) {
    setBusy(symbol);
    setError(null);
    try {
      await api.del(`/watchlist/${companyId}`);
      watchlist.refetch();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove company.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Personal coverage"
        title="Watchlist"
        description="Keep a focused list of companies whose earnings language you follow. Watchlist membership is stored per user and drives your notification review workflow."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-faint" />
              <Input
                value={query}
                onChange={(event) => {
                  setQuery(event.target.value);
                  setTicker("");
                }}
                placeholder="Search ticker or name"
                className="h-9 w-[172px] pl-7 text-[12px]"
                aria-label="Search companies to add"
              />
            </div>
            <Select
              value={ticker}
              onChange={(event) => setTicker(event.target.value)}
              className="h-9 w-[210px]"
              aria-label="Select company to add"
            >
              <option value="">{available.length ? "Add a tracked company…" : "No matching company"}</option>
              {available.map((row) => (
                <option key={row.ticker} value={row.ticker}>
                  {row.ticker} · {row.company}
                </option>
              ))}
            </Select>
            <Button variant="primary" onClick={() => add(ticker)} loading={busy === ticker} disabled={!ticker}>
              <Plus size={13} /> Add
            </Button>
          </div>
        }
      />

      {error && (
        <div className="rounded-lg border border-neg/25 bg-neg/[0.06] px-3 py-2 text-[12px] text-neg">{error}</div>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Watchlist companies" value={entries.length} sub={`${tracked.length} tracked in total`} icon={<Star size={14} />} />
        <StatCard
          label="Mean latest score"
          value={fmtScore(entries.length ? average : null)}
          tone={(average ?? 0) > 0 ? "positive" : (average ?? 0) < 0 ? "negative" : "default"}
          sub="Latest call per watched company"
        />
        <StatCard
          label="Negative signals"
          value={entries.filter((entry) => entry.label === "negative").length}
          tone="negative"
          sub="Latest direction negative"
        />
        <StatCard
          label="Significant changes"
          value={entries.filter((entry) => entry.delta !== null && entry.delta !== undefined && Math.abs(entry.delta) >= 0.15).length}
          sub="|Δ| ≥ 0.15 vs prior call"
        />
      </div>

      {watchlist.loading ? (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 4 }).map((_, index) => (
            <div key={index} className="skeleton h-40 rounded-xl" />
          ))}
        </div>
      ) : watchlist.error ? (
        <div className="panel">
          <ErrorState message={watchlist.error} onRetry={watchlist.refetch} />
        </div>
      ) : entries.length === 0 ? (
        <div className="panel">
          <EmptyState
            title="Your watchlist is empty"
            message="Add a tracked company above, or analyze a new transcript to create a company first."
            icon={<Star size={18} />}
            action={
              <Link to="/companies" className="text-[12px] font-medium text-accent hover:underline">
                Browse tracked companies
              </Link>
            }
          />
        </div>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {entries.map((entry) => (
            <div key={entry.company_id} className="panel flex flex-col overflow-hidden">
              <div className="flex items-start justify-between gap-2 border-b border-line-soft px-4 py-3">
                <div>
                  <div className="flex items-center gap-2">
                    <Link to={`/companies/${entry.ticker}`} className="num rounded border border-line bg-white/[0.04] px-1.5 py-0.5 text-[11px] font-semibold text-ink hover:border-accent/40">
                      {entry.ticker}
                    </Link>
                    <DirectionBadge label={entry.label ?? "unrated"} />
                  </div>
                  <div className="mt-1.5 text-[12.5px] text-ink">{entry.company_name}</div>
                  <div className="text-[10.5px] text-faint">{entry.industry}</div>
                </div>
                <button
                  onClick={() => remove(entry.company_id, entry.ticker)}
                  disabled={busy === entry.ticker}
                  className="text-faint transition-colors hover:text-neg disabled:opacity-50"
                  aria-label={`Remove ${entry.ticker} from watchlist`}
                >
                  <Trash2 size={14} />
                </button>
              </div>
              <div className="flex flex-1 flex-col gap-3 px-4 py-3">
                <div className="flex items-end justify-between">
                  <div>
                    <div className="label">Latest sentiment</div>
                    <div className={cn("num mt-1 text-[22px] font-semibold", scoreColor(entry.score))}>{fmtScore(entry.score)}</div>
                  </div>
                  <div className="text-right">
                    <div className="label">Change</div>
                    <Delta value={entry.delta} className="mt-1 justify-end" />
                  </div>
                </div>
                <p className="line-clamp-2 text-[11.5px] leading-relaxed text-muted">{entry.key_finding ?? "No analyzed transcript yet."}</p>
                <div className="mt-auto flex items-center justify-between gap-2 border-t border-line-soft pt-2.5 text-[10.5px] text-faint">
                  <span className="flex items-center gap-1.5">
                    <CalendarClock size={11} /> {entry.earnings_date ? fmtDate(entry.earnings_date) : "No call"}
                  </span>
                  {entry.transcript_id ? (
                    <Link to={`/results/${entry.transcript_id}`} className="inline-flex items-center gap-1 text-accent hover:underline">
                      Analysis <ArrowUpRight size={11} />
                    </Link>
                  ) : (
                    <Badge tone="muted">unrated</Badge>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="panel overflow-hidden">
        <div className="border-b border-line-soft px-4 py-3">
          <h2 className="text-[13px] font-semibold text-ink">Notifications and upcoming calls</h2>
          <p className="mt-0.5 text-[11.5px] text-muted">
            Watchlist companies feed the notification review queue when new analysis or drift is detected.
          </p>
        </div>
        <div className="flex flex-col gap-2 px-4 py-3 text-[11.5px] leading-relaxed text-muted sm:flex-row sm:items-center sm:justify-between">
          <span>
            Upcoming earnings dates require a provider that supplies an earnings calendar. This build shows the latest
            analyzed call date instead of inventing a calendar.
          </span>
          <Link to="/notifications" className="shrink-0 text-accent hover:underline">
            Review notifications
          </Link>
        </div>
      </div>
    </div>
  );
}
