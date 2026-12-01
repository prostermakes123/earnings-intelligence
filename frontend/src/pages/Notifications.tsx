import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Bell, BellOff, Check, CheckCheck, ExternalLink, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { NotificationItem } from "../lib/types";
import { cn, fmtDateTime } from "../lib/format";
import { Badge, Button, EmptyState, ErrorState, PageHeader, StatCard, Tabs } from "../components/ui";

const TYPE_LABELS: Record<string, string> = {
  new_analysis: "New analysis",
  sentiment_change: "Sentiment change",
  drift_alert: "Drift alert",
  guidance_change: "Guidance change",
};

export default function Notifications() {
  const { data, error, loading, refetch } = useApi<{ notifications: NotificationItem[]; unread: number }>("/notifications");
  const [filter, setFilter] = useState<"all" | "unread">("all");
  const [type, setType] = useState("all");
  const [busy, setBusy] = useState<number | "all" | null>(null);

  const rows = data?.notifications ?? [];
  const types = useMemo(() => [...new Set(rows.map((row) => row.type))], [rows]);

  const visible = rows.filter((row) => {
    if (filter === "unread" && row.read) return false;
    if (type !== "all" && row.type !== type) return false;
    return true;
  });

  async function markRead(row: NotificationItem, read: boolean) {
    setBusy(row.id);
    try {
      await api.patch(`/notifications/${row.id}`, { read });
      refetch();
    } finally {
      setBusy(null);
    }
  }

  async function readAll() {
    setBusy("all");
    try {
      await api.post("/notifications/read-all");
      refetch();
    } finally {
      setBusy(null);
    }
  }

  async function remove(row: NotificationItem) {
    setBusy(row.id);
    try {
      await api.del(`/notifications/${row.id}`);
      refetch();
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Review queue"
        title="Notifications"
        description="Alerts are generated only from stored analyses and configured thresholds. Each one links to the transcript evidence that triggered it."
        actions={
          <Button variant="secondary" onClick={readAll} loading={busy === "all"} disabled={!data?.unread}>
            <CheckCheck size={13} /> Mark all read
          </Button>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Total alerts" value={rows.length} icon={<Bell size={14} />} sub="Stored for this user" />
        <StatCard label="Unread" value={data?.unread ?? 0} tone={(data?.unread ?? 0) > 0 ? "accent" : "default"} sub="Awaiting review" />
        <StatCard
          label="Negative signals"
          value={rows.filter((row) => row.severity === "warning").length}
          tone="negative"
          sub="Warnings and deteriorations"
        />
        <StatCard label="Analysis notices" value={rows.filter((row) => row.type === "new_analysis").length} sub="New transcript completions" />
      </div>

      <div className="panel overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-line-soft px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <Tabs
            tabs={[
              { value: "all", label: "All", count: rows.length },
              { value: "unread", label: "Unread", count: data?.unread ?? 0 },
            ]}
            value={filter}
            onChange={(value) => setFilter(value)}
          />
          <div className="flex items-center gap-1.5">
            <button
              onClick={() => setType("all")}
              className={cn(
                "rounded-md border px-2 py-1 text-[10.5px] transition-colors",
                type === "all" ? "border-accent/35 bg-accent/10 text-ink" : "border-line text-muted hover:text-ink",
              )}
            >
              All types
            </button>
            {types.map((item) => (
              <button
                key={item}
                onClick={() => setType(item)}
                className={cn(
                  "rounded-md border px-2 py-1 text-[10.5px] transition-colors",
                  type === item ? "border-accent/35 bg-accent/10 text-ink" : "border-line text-muted hover:text-ink",
                )}
              >
                {TYPE_LABELS[item] ?? item}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 5 }).map((_, index) => (
              <div key={index} className="skeleton h-16 rounded-lg" />
            ))}
          </div>
        ) : error ? (
          <ErrorState message={error} onRetry={refetch} />
        ) : visible.length === 0 ? (
          <EmptyState
            title={filter === "unread" ? "No unread notifications" : "No notifications"}
            message={
              filter === "unread"
                ? "You are caught up. Switch to All to review previously read alerts."
                : "Analyze a transcript or lower the drift threshold to generate alerts."
            }
            icon={<BellOff size={18} />}
          />
        ) : (
          <div className="divide-y divide-line-soft">
            {visible.map((row) => (
              <div
                key={row.id}
                className={cn(
                  "flex items-start gap-3 px-4 py-3 transition-colors",
                  row.read ? "opacity-75" : "bg-white/[0.012]",
                )}
              >
                <span
                  className={cn(
                    "mt-1 h-2 w-2 shrink-0 rounded-full",
                    row.severity === "warning" ? "bg-neg" : row.severity === "success" ? "bg-pos" : "bg-sky-400",
                  )}
                />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={row.severity === "warning" ? "negative" : row.severity === "success" ? "positive" : "info"}>
                      {TYPE_LABELS[row.type] ?? row.type}
                    </Badge>
                    {!row.read && <Badge tone="accent">unread</Badge>}
                    <span className="ml-auto text-[10px] text-faint">{fmtDateTime(row.created_at)}</span>
                  </div>
                  <p className="mt-1.5 text-[12px] leading-relaxed text-ink/90">{row.message}</p>
                  <div className="mt-1.5 flex flex-wrap items-center gap-3">
                    {row.link && (
                      <Link to={row.link} className="inline-flex items-center gap-1 text-[11px] font-medium text-accent hover:underline">
                        Open evidence <ExternalLink size={10} />
                      </Link>
                    )}
                    <button
                      onClick={() => markRead(row, !row.read)}
                      disabled={busy === row.id}
                      className="inline-flex items-center gap-1 text-[11px] text-muted hover:text-ink disabled:opacity-50"
                    >
                      <Check size={11} /> {row.read ? "Mark unread" : "Mark read"}
                    </button>
                    <button
                      onClick={() => remove(row)}
                      disabled={busy === row.id}
                      className="inline-flex items-center gap-1 text-[11px] text-muted hover:text-neg disabled:opacity-50"
                    >
                      <Trash2 size={11} /> Delete
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
        <div className="border-t border-line-soft px-4 py-2.5 text-[10.5px] leading-relaxed text-faint">
          Notifications are generated from analyzed transcripts only. Demo transcripts produce demo alerts; they are
          labelled in the analysis view.
        </div>
      </div>
    </div>
  );
}
