import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, Cpu, FlaskConical, Info, Sparkles } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { Experiment, ModelPerformance as Performance } from "../lib/types";
import { cn, fmtDateTime } from "../lib/format";
import {
  Badge,
  Button,
  EmptyState,
  ErrorState,
  PageHeader,
  SectionHeader,
  Select,
  StatCard,
} from "../components/ui";

const LABELS = ["positive", "neutral", "negative"];

function pct(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${(value * 100).toFixed(1)}%`;
}

function ConfusionMatrix({ experiment }: { experiment: Experiment }) {
  const confusion = experiment.confusion ?? {};
  const max = Math.max(
    1,
    ...LABELS.flatMap((actual) => LABELS.map((predicted) => confusion[actual]?.[predicted] ?? 0)),
  );
  return (
    <div className="overflow-x-auto p-4">
      <table className="w-full min-w-[340px] border-separate border-spacing-1">
        <thead>
          <tr>
            <th className="w-20 text-left text-[9.5px] uppercase tracking-wider text-faint">actual ↓</th>
            {LABELS.map((label) => (
              <th key={label} className="px-1 pb-1 text-center text-[9.5px] uppercase tracking-wider text-muted">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {LABELS.map((actual) => (
            <tr key={actual}>
              <td className="pr-2 text-right text-[10.5px] capitalize text-muted">{actual}</td>
              {LABELS.map((predicted) => {
                const value = confusion[actual]?.[predicted] ?? 0;
                const diagonal = actual === predicted;
                const intensity = value === 0 ? 0 : 0.12 + (value / max) * 0.65;
                return (
                  <td key={predicted}>
                    <div
                      className={cn(
                        "flex h-12 items-center justify-center rounded-md border text-[13px] font-semibold",
                        diagonal ? "border-pos/30 text-pos" : value > 0 ? "border-neg/25 text-neg" : "border-line text-faint",
                      )}
                      style={{
                        background: diagonal
                          ? `rgba(57, 217, 138, ${intensity})`
                          : value > 0
                            ? `rgba(255, 92, 103, ${intensity})`
                            : "rgba(255,255,255,0.015)",
                      }}
                      title={`Actual ${actual} → predicted ${predicted}: ${value}`}
                    >
                      {value}
                    </div>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-1 flex items-center justify-between text-[9.5px] text-faint">
        <span>Rows: labeled actual · columns: model prediction</span>
        <span>Diagonal = correct</span>
      </div>
    </div>
  );
}

export default function ModelPerformance() {
  const performance = useApi<Performance>("/models/performance");
  const experiments = useApi<{ experiments: Experiment[] }>("/models/experiments");
  const [model, setModel] = useState("lexicon");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);

  const engines = performance.data?.engines ?? [];
  const latest = performance.data?.latest ?? [];
  const history = experiments.data?.experiments ?? [];

  const selected = useMemo(() => {
    if (selectedId !== null) return history.find((row) => row.id === selectedId) ?? latest[0] ?? null;
    return latest[0] ?? history[0] ?? null;
  }, [selectedId, history, latest]);

  useEffect(() => {
    if (selectedId === null && latest.length) setSelectedId(latest[0].id);
  }, [latest, selectedId]);

  async function evaluate() {
    setRunning(true);
    setError(null);
    setFlash(null);
    try {
      const payload = await api.post<Experiment & { per_class: Record<string, unknown>; errors: unknown[] }>("/models/evaluate", { model });
      setSelectedId(payload.id);
      performance.refetch();
      experiments.refetch();
      setFlash(`${payload.model_name} evaluated on ${payload.sample_size} labeled examples.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation failed.");
    } finally {
      setRunning(false);
    }
  }

  const finbert = engines.find((engine) => engine.id === "finbert");
  const comparisonModels = useMemo(() => {
    const byName = new Map(latest.map((row) => [row.model_name, row]));
    return ["finance-lexicon-v1", "finbert"].map((name) => ({
      name,
      label: name === "finbert" ? "FinBERT (ProsusAI)" : "Finance Lexicon v1",
      experiment: byName.get(name) ?? null,
      available: name === "finbert" ? Boolean(finbert?.available) : true,
    }));
  }, [latest, finbert]);

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="Model evaluation"
        title="Model performance"
        description="Evaluate the sentiment engine on a small, manually labeled finance dataset. Metrics are measured, stored experiments — not marketing claims. Small samples make confidence intervals wide."
        actions={
          <>
            <Select value={model} onChange={(event) => setModel(event.target.value)} className="h-9 w-[190px]">
              {engines.map((engine) => (
                <option key={engine.id} value={engine.id} disabled={!engine.available}>
                  {engine.name}
                  {engine.available ? "" : " (unavailable)"}
                </option>
              ))}
              {engines.length === 0 && <option value="lexicon">Finance Lexicon v1</option>}
            </Select>
            <Button variant="primary" onClick={evaluate} loading={running}>
              <FlaskConical size={13} /> Run evaluation
            </Button>
          </>
        }
      />

      {flash && (
        <div className="flex items-center gap-2 rounded-lg border border-pos/25 bg-pos/[0.06] px-3 py-2 text-[12px] text-pos">
          <CheckCircle2 size={13} /> {flash}
        </div>
      )}
      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-neg/25 bg-neg/[0.06] px-3 py-2 text-[12px] text-neg">
          <AlertTriangle size={13} /> {error}
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard
          label="Labeled dataset"
          value={performance.data?.dataset.size ?? "—"}
          sub={`${performance.data?.dataset.version ?? "—"} · 3 classes`}
          icon={<Cpu size={14} />}
        />
        <StatCard label="Stored experiments" value={performance.data?.experiment_count ?? 0} sub="Every run is retained" />
        <StatCard
          label="Selected accuracy"
          value={pct(selected?.accuracy)}
          tone="accent"
          sub={selected ? `${selected.model_name} · n=${selected.sample_size}` : "No run yet"}
        />
        <StatCard
          label="Selected macro F1"
          value={pct(selected?.macro_f1)}
          sub={selected ? `Weighted F1 ${pct(selected.weighted_f1)}` : "No run yet"}
        />
      </div>

      {performance.loading ? (
        <div className="panel p-4">
          <div className="skeleton h-72 rounded-lg" />
        </div>
      ) : performance.error ? (
        <div className="panel">
          <ErrorState message={performance.error} onRetry={performance.refetch} />
        </div>
      ) : !selected ? (
        <div className="panel">
          <EmptyState
            title="No evaluation has been run"
            message="Run an evaluation to compute accuracy, precision, recall, F1, and a confusion matrix on the labeled dataset."
            action={<Button onClick={evaluate} loading={running}><FlaskConical size={13} /> Run first evaluation</Button>}
          />
        </div>
      ) : (
        <>
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
            <div className="panel overflow-hidden">
              <SectionHeader
                title="Classification report"
                subtitle={`${selected.model_name} · ${selected.dataset_version} · ${selected.sample_size} examples`}
                action={<Badge tone="accent">{pct(selected.accuracy)} accuracy</Badge>}
              />
              <div className="overflow-x-auto">
                <table className="w-full min-w-[420px] text-left">
                  <thead className="border-b border-line bg-base/30">
                    <tr className="text-[10px] uppercase tracking-[0.1em] text-muted">
                      <th className="px-4 py-2.5 font-medium">Class</th>
                      <th className="px-3 py-2.5 text-right font-medium">Precision</th>
                      <th className="px-3 py-2.5 text-right font-medium">Recall</th>
                      <th className="px-3 py-2.5 text-right font-medium">F1</th>
                      <th className="px-4 py-2.5 text-right font-medium">Support</th>
                    </tr>
                  </thead>
                  <tbody>
                    {LABELS.map((label) => {
                      const row = selected.report?.per_class?.[label];
                      return (
                        <tr key={label} className="border-b border-line-soft last:border-0">
                          <td className="px-4 py-2.5 text-[12px] capitalize text-ink">{label}</td>
                          <td className="num px-3 py-2.5 text-right text-[11.5px] text-muted">{pct(row?.precision)}</td>
                          <td className="num px-3 py-2.5 text-right text-[11.5px] text-muted">{pct(row?.recall)}</td>
                          <td className="num px-3 py-2.5 text-right text-[11.5px] text-ink">{pct(row?.f1)}</td>
                          <td className="num px-4 py-2.5 text-right text-[11.5px] text-muted">{row?.support ?? "—"}</td>
                        </tr>
                      );
                    })}
                    <tr className="border-t border-line bg-base/20">
                      <td className="px-4 py-2.5 text-[11.5px] text-muted">Macro average</td>
                      <td className="num px-3 py-2.5 text-right text-[11.5px] text-ink">{pct(selected.precision)}</td>
                      <td className="num px-3 py-2.5 text-right text-[11.5px] text-ink">{pct(selected.recall)}</td>
                      <td className="num px-3 py-2.5 text-right text-[11.5px] text-ink">{pct(selected.macro_f1)}</td>
                      <td className="num px-4 py-2.5 text-right text-[11.5px] text-muted">{selected.sample_size}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div className="grid grid-cols-3 gap-3 border-t border-line-soft px-4 py-3">
                <div>
                  <div className="label">Accuracy</div>
                  <div className="num mt-1 text-[16px] font-semibold text-ink">{pct(selected.accuracy)}</div>
                </div>
                <div>
                  <div className="label">Weighted F1</div>
                  <div className="num mt-1 text-[16px] font-semibold text-ink">{pct(selected.weighted_f1)}</div>
                </div>
                <div>
                  <div className="label">Inference / item</div>
                  <div className="num mt-1 text-[16px] font-semibold text-ink">{selected.inference_time_ms.toFixed(3)} ms</div>
                </div>
              </div>
            </div>

            <div className="panel overflow-hidden">
              <SectionHeader title="Confusion matrix" subtitle="Interactive heatmap of actual vs predicted" />
              <ConfusionMatrix experiment={selected} />
              <div className="grid grid-cols-3 gap-2 border-t border-line-soft px-4 py-3">
                {LABELS.map((label) => {
                  const row = selected.report?.per_class?.[label];
                  return (
                    <div key={label}>
                      <div className="label capitalize">{label}</div>
                      <div className="num mt-1 text-[13px] text-ink">{pct(row?.f1)} F1</div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Model comparison" subtitle="Latest measured run per engine · missing models are not fabricated" />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[620px] text-left">
                <thead className="border-b border-line bg-base/30">
                  <tr className="text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2.5 font-medium">Metric</th>
                    {comparisonModels.map((item) => (
                      <th key={item.name} className="px-3 py-2.5 text-right font-medium">
                        {item.label}
                        {!item.available && <span className="ml-1 text-faint">· unavailable</span>}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {[
                    ["Accuracy", (row: Experiment) => pct(row.accuracy)],
                    ["Precision (macro)", (row: Experiment) => pct(row.precision)],
                    ["Recall (macro)", (row: Experiment) => pct(row.recall)],
                    ["F1 (macro)", (row: Experiment) => pct(row.macro_f1)],
                    ["F1 (weighted)", (row: Experiment) => pct(row.weighted_f1)],
                    ["Inference / item", (row: Experiment) => `${row.inference_time_ms.toFixed(3)} ms`],
                    ["Sample size", (row: Experiment) => String(row.sample_size)],
                  ].map(([label, formatter]) => (
                    <tr key={label as string} className="border-b border-line-soft last:border-0">
                      <td className="px-4 py-2.5 text-[11.5px] text-muted">{label as string}</td>
                      {comparisonModels.map((item) => (
                        <td key={item.name} className="num px-3 py-2.5 text-right text-[11.5px] text-ink">
                          {item.experiment ? (formatter as (row: Experiment) => string)(item.experiment) : item.available ? "not evaluated" : "not installed"}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="border-t border-line-soft px-4 py-2.5 text-[10.5px] leading-relaxed text-faint">
              FinBERT appears only after <code className="text-muted">pip install transformers torch</code> and a
              successful evaluation. No transformer metrics are pre-populated.
            </div>
          </div>

          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
            <div className="panel overflow-hidden">
              <SectionHeader title="Experiment history" subtitle="Select a stored run to inspect" />
              <div className="max-h-[360px] divide-y divide-line-soft overflow-y-auto">
                {history.map((run) => (
                  <button
                    key={run.id}
                    onClick={() => setSelectedId(run.id)}
                    className={cn(
                      "flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-white/[0.025]",
                      selected.id === run.id && "bg-accent/[0.05]",
                    )}
                  >
                    <div>
                      <div className="text-[11.5px] text-ink">
                        #{run.id} · {run.model_name}
                      </div>
                      <div className="text-[10px] text-faint">{fmtDateTime(run.created_at)} · n={run.sample_size}</div>
                    </div>
                    <span className="flex items-center gap-2">
                      <span className="num text-[11.5px] text-muted">{pct(run.accuracy)}</span>
                      <Badge tone={selected.id === run.id ? "accent" : "muted"}>{selected.id === run.id ? "viewing" : "inspect"}</Badge>
                    </span>
                  </button>
                ))}
                {history.length === 0 && <EmptyState title="No experiments" message="Run an evaluation to store results." />}
              </div>
            </div>

            <div className="panel overflow-hidden">
              <SectionHeader title="Misclassified examples" subtitle="Model errors on the labeled dataset" />
              <div className="max-h-[360px] divide-y divide-line-soft overflow-y-auto">
                {(selected.report?.errors ?? []).map((row, index) => (
                  <div key={index} className="px-4 py-2.5">
                    <div className="flex items-center gap-2">
                      <Badge tone="muted">expected {row.expected}</Badge>
                      <Badge tone="negative">predicted {row.predicted}</Badge>
                      <span className="num ml-auto text-[10.5px] text-faint">score {row.score.toFixed(2)}</span>
                    </div>
                    <p className="mt-1.5 line-clamp-2 text-[11.5px] leading-relaxed text-muted">{row.text}</p>
                  </div>
                ))}
                {(!selected.report?.errors || selected.report.errors.length === 0) && (
                  <EmptyState title="No errors in this run" message="Every labeled example was classified correctly." />
                )}
              </div>
            </div>
          </div>

          <div className="panel border-neu/20 bg-neu/[0.03] p-4">
            <div className="flex items-start gap-2.5">
              <Info size={15} className="mt-0.5 shrink-0 text-neu" />
              <div className="text-[11.5px] leading-relaxed text-muted">
                <span className="font-medium text-neu">About these metrics.</span> The evaluation set is{" "}
                {performance.data?.dataset.size ?? "a small number of"} manually reviewed finance sentences. It is
                deliberately small and not a production benchmark. Lexicon and transformer models are evaluated on the
                same examples, but a model trained or tuned on this set would leak data; no such tuning is performed
                here. {performance.data?.dataset.note}
              </div>
            </div>
          </div>
        </>
      )}

      <div className="panel overflow-hidden">
        <SectionHeader title="Engine registry" subtitle="Availability is detected from the runtime environment" icon={<Sparkles size={14} />} />
        <div className="divide-y divide-line-soft">
          {(engines.length ? engines : [{ id: "lexicon", name: "Finance Lexicon v1", kind: "deterministic", available: true, description: "" }]).map((engine) => (
            <div key={engine.id} className="flex items-start justify-between gap-3 px-4 py-3">
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-[12px] text-ink">{engine.name}</span>
                  <Badge tone="muted">{engine.kind}</Badge>
                </div>
                <div className="mt-0.5 text-[10.5px] leading-relaxed text-muted">{engine.description}</div>
              </div>
              <Badge tone={engine.available ? "positive" : "muted"} dot>
                {engine.available ? "available" : "not installed"}
              </Badge>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
