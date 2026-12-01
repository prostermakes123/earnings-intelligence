import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  CloudDownload,
  FileText,
  Info,
  Loader2,
  Sparkles,
  UploadCloud,
  Wand2,
  X,
} from "lucide-react";
import { api, ApiError } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { ModelPerformance } from "../lib/types";
import { cn, fmtScore } from "../lib/format";
import { Badge, Button, Field, Input, PageHeader, SectionHeader, Select, Tabs, Textarea } from "../components/ui";

type Mode = "paste" | "upload" | "import";

interface AnalyzeResponse {
  transcript_id: number;
  call_id: number;
  ticker: string;
  period: string;
  score: number;
  label: string;
  confidence: number;
  management_score: number;
  counts: { positive: number; neutral: number; negative: number };
  findings: number;
  segments: number;
  model_name: string;
  is_demo: boolean;
}

const SAMPLE = `Operator: Good afternoon, and welcome to the Northwind Industries fourth quarter earnings conference call.

Dana Whitfield - Chief Executive Officer: Thank you, operator. We delivered record revenue of $14.2 billion, up 22% year over year, with broad-based strength across our data center and industrial segments. Demand remains exceptionally strong and our backlog is at a record level. We are adding capacity as quickly as possible and expect that investment to translate into durable share gains.

Dana Whitfield - Chief Executive Officer: That said, we are monitoring tariff developments and foreign exchange headwinds closely. While macro risks remain, our visibility is better than at any point in the last year.

Marcus Chen - Chief Financial Officer: Gross margin expanded 180 basis points on improved mix and pricing. Operating income grew faster than revenue and earnings per share came in above the high end of our range. Free cash flow improved and our balance sheet remains strong.

Marcus Chen - Chief Financial Officer: For the next quarter we expect revenue ahead of consensus and further margin expansion, although we expect operating expenses to increase as we invest in AI infrastructure.

Priya Raman - Northbridge Research: Thanks for taking my question. Can you elaborate on the demand trends you are seeing in Europe and how that informs the outlook?

Dana Whitfield - Chief Executive Officer: Yes. The demand signal is the strongest we have seen and we are adding capacity as fast as we can. We see the current trends continuing and our pipeline supports that view.

Operator: This concludes today's call. Thank you for joining.`;

export default function Analyzer() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const performance = useApi<ModelPerformance>("/models/performance");

  const [mode, setMode] = useState<Mode>("paste");
  const [ticker, setTicker] = useState(params.get("ticker") ?? "");
  const [companyName, setCompanyName] = useState("");
  const [industry, setIndustry] = useState("");
  const [exchange, setExchange] = useState("");
  const [quarter, setQuarter] = useState("Q4");
  const [year, setYear] = useState(String(new Date().getFullYear()));
  const [earningsDate, setEarningsDate] = useState(new Date().toISOString().slice(0, 10));
  const [model, setModel] = useState("lexicon");
  const [replace, setReplace] = useState(false);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [result, setResult] = useState<AnalyzeResponse | null>(null);
  const [lookup, setLookup] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const engines = performance.data?.engines ?? [];
  const finbert = engines.find((engine) => engine.id === "finbert");
  const defaultModel = useApi<{ settings: { default_model?: string } }>("/settings");

  useEffect(() => {
    if (defaultModel.data?.settings.default_model) setModel(defaultModel.data.settings.default_model);
  }, [defaultModel.data]);

  useEffect(() => {
    const value = ticker.trim().toUpperCase();
    if (value.length < 1 || value.length > 6) {
      setLookup(null);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(() => {
      api
        .get<{ company_name: string; industry: string; exchange: string }>(`/companies/${value}`)
        .then((payload) => {
          if (!alive) return;
          setLookup(value);
          setCompanyName((current) => current || payload.company_name);
          setIndustry((current) => current || payload.industry);
          setExchange((current) => current || payload.exchange);
        })
        .catch(() => {
          if (alive) setLookup(null);
        });
    }, 350);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [ticker]);

  const charCount = text.trim().length;
  const canSubmit = useMemo(() => {
    if (submitting) return false;
    if (!ticker.trim() || !quarter || !year || !earningsDate) return false;
    if (mode === "paste") return charCount >= 200;
    if (mode === "upload") return Boolean(file);
    return false;
  }, [submitting, ticker, quarter, year, earningsDate, mode, charCount, file]);

  function readFile(next: File | null) {
    if (!next) return;
    const extension = next.name.split(".").pop()?.toLowerCase();
    if (!["txt", "md", "pdf", "docx"].includes(extension ?? "")) {
      setError("Unsupported file type. Upload a TXT, PDF, or DOCX transcript.");
      return;
    }
    if (next.size > 8 * 1024 * 1024) {
      setError("File exceeds the 8 MB limit.");
      return;
    }
    setError(null);
    setFile(next);
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!canSubmit) return;
    setSubmitting(true);
    setError(null);
    setConflict(false);
    try {
      let payload: AnalyzeResponse;
      if (mode === "paste") {
        payload = await api.post<AnalyzeResponse>("/transcripts/analyze-text", {
          ticker: ticker.trim().toUpperCase(),
          company_name: companyName || null,
          industry: industry || null,
          exchange: exchange || null,
          fiscal_quarter: quarter,
          fiscal_year: Number(year),
          earnings_date: earningsDate,
          text,
          model,
          replace,
        });
      } else {
        const form = new FormData();
        form.append("file", file as File);
        form.append("ticker", ticker.trim().toUpperCase());
        if (companyName) form.append("company_name", companyName);
        if (industry) form.append("industry", industry);
        if (exchange) form.append("exchange", exchange);
        form.append("fiscal_quarter", quarter);
        form.append("fiscal_year", year);
        form.append("earnings_date", earningsDate);
        form.append("model", model);
        form.append("replace", String(replace));
        payload = await api.upload<AnalyzeResponse>("/transcripts/upload", form);
      }
      setResult(payload);
      window.setTimeout(() => navigate(`/results/${payload.transcript_id}`), 650);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Analysis failed.";
      if (err instanceof ApiError && err.status === 409) {
        setConflict(true);
        setError("That quarter already has an analyzed transcript for this ticker.");
      } else {
        setError(message);
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-5 animate-fade-up">
      <PageHeader
        eyebrow="NLP pipeline"
        title="Earnings call analyzer"
        description="Paste or upload a transcript. The pipeline segments speakers, scores each statement, extracts financial topics and forward-looking language, and stores evidence for every finding."
        actions={
          <Link to="/models" className="inline-flex h-9 items-center gap-2 rounded-lg border border-line px-3 text-[12px] text-muted hover:text-ink">
            <Sparkles size={13} />
            Model performance
          </Link>
        }
      />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
        <form onSubmit={submit} className="panel overflow-hidden">
          <div className="flex items-center justify-between gap-3 border-b border-line-soft px-4 py-3">
            <div>
              <h2 className="text-[13px] font-semibold text-ink">Transcript input</h2>
              <p className="mt-0.5 text-[11.5px] text-muted">TXT, PDF, DOCX, or plain text · minimum 200 characters</p>
            </div>
            <Tabs
              tabs={[
                { value: "paste", label: "Paste" },
                { value: "upload", label: "Upload" },
                { value: "import", label: "Provider" },
              ]}
              value={mode}
              onChange={(value) => setMode(value)}
            />
          </div>

          {mode === "paste" && (
            <div className="border-b border-line-soft p-4">
              <div className="mb-1.5 flex items-center justify-between">
                <span className="label">Transcript text</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setText(SAMPLE);
                      setTicker((current) => current || "NWND");
                      setCompanyName((current) => current || "Northwind Industries (synthetic example)");
                      setIndustry((current) => current || "Industrials");
                      setError(null);
                    }}
                    className="text-[11px] text-accent hover:underline"
                  >
                    Load synthetic sample
                  </button>
                  {text && (
                    <button type="button" onClick={() => setText("")} className="text-[11px] text-faint hover:text-muted">
                      Clear
                    </button>
                  )}
                </div>
              </div>
              <Textarea
                value={text}
                onChange={(event) => setText(event.target.value)}
                rows={14}
                placeholder={"Operator: Good afternoon…\n\nJane Doe - Chief Executive Officer: Thank you…\n\nAnalyst Name - Firm: Can you elaborate on…"}
                className="font-mono text-[12px]"
              />
              <div className="mt-1.5 flex items-center justify-between text-[10.5px] text-faint">
                <span>{charCount.toLocaleString()} characters · target ≥ 200</span>
                <span>{text.split(/\n\s*\n/).filter(Boolean).length} blocks</span>
              </div>
            </div>
          )}

          {mode === "upload" && (
            <div className="border-b border-line-soft p-4">
              <div
                onDragOver={(event) => {
                  event.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(event) => {
                  event.preventDefault();
                  setDragging(false);
                  readFile(event.dataTransfer.files?.[0] ?? null);
                }}
                onClick={() => fileRef.current?.click()}
                className={cn(
                  "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed px-6 py-10 text-center transition-colors",
                  dragging ? "border-accent/60 bg-accent/[0.05]" : "border-line bg-base/30 hover:border-line/80 hover:bg-white/[0.02]",
                )}
              >
                <div className="rounded-full border border-line bg-white/[0.03] p-2.5 text-accent">
                  <UploadCloud size={18} />
                </div>
                <div className="text-[13px] text-ink">Drop a transcript file, or click to browse</div>
                <div className="text-[11px] text-muted">TXT · PDF · DOCX · maximum 8 MB</div>
                <input
                  ref={fileRef}
                  type="file"
                  accept=".txt,.md,.pdf,.docx"
                  className="hidden"
                  onChange={(event) => readFile(event.target.files?.[0] ?? null)}
                />
              </div>
              {file && (
                <div className="mt-3 flex items-center justify-between gap-3 rounded-lg border border-line bg-base/40 px-3 py-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <FileText size={14} className="shrink-0 text-accent" />
                    <span className="truncate text-[12px] text-ink">{file.name}</span>
                    <span className="shrink-0 text-[10.5px] text-faint">{(file.size / 1024).toFixed(0)} KB</span>
                  </div>
                  <button type="button" onClick={() => setFile(null)} className="text-faint hover:text-neg" aria-label="Remove file">
                    <X size={14} />
                  </button>
                </div>
              )}
            </div>
          )}

          {mode === "import" && (
            <div className="border-b border-line-soft p-4">
              <div className="rounded-xl border border-line bg-base/30 p-4">
                <div className="flex items-start gap-3">
                  <div className="rounded-lg border border-line bg-white/[0.03] p-2 text-muted">
                    <CloudDownload size={16} />
                  </div>
                  <div>
                    <h3 className="text-[13px] font-medium text-ink">Provider import is not configured</h3>
                    <p className="mt-1 max-w-xl text-[12px] leading-relaxed text-muted">
                      Automatic transcript ingestion requires a licensed data provider. This build does not scrape
                      sites that prohibit automated access, and it will not invent transcripts. Set{" "}
                      <code className="rounded bg-white/[0.06] px-1 text-[11px] text-ink">FINNHUB_API_KEY</code> in{" "}
                      <code className="rounded bg-white/[0.06] px-1 text-[11px] text-ink">.env</code> to enable the
                      provider interface for market data; transcript licensing is separate.
                    </p>
                    <div className="mt-2 flex flex-wrap gap-2 text-[11px]">
                      <Link to="/settings" className="text-accent hover:underline">
                        Open settings
                      </Link>
                      <a href="/api/docs" target="_blank" rel="noreferrer" className="text-accent hover:underline">
                        API documentation
                      </a>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Ticker" hint={lookup ? `Matched tracked company ${lookup}` : "Required · e.g. NVDA"}>
              <Input
                value={ticker}
                onChange={(event) => setTicker(event.target.value.toUpperCase())}
                placeholder="NVDA"
                maxLength={12}
                required
              />
            </Field>
            <Field label="Fiscal quarter">
              <Select value={quarter} onChange={(event) => setQuarter(event.target.value)}>
                {["Q1", "Q2", "Q3", "Q4"].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Fiscal year">
              <Input
                type="number"
                value={year}
                onChange={(event) => setYear(event.target.value)}
                min={2000}
                max={2100}
                required
              />
            </Field>
            <Field label="Earnings date" hint="Used to align the event window">
              <Input type="date" value={earningsDate} onChange={(event) => setEarningsDate(event.target.value)} required />
            </Field>
            <Field label="Company name" hint="Optional for new tickers">
              <Input value={companyName} onChange={(event) => setCompanyName(event.target.value)} placeholder="NVIDIA Corporation" />
            </Field>
            <Field label="Industry" hint="Optional">
              <Input value={industry} onChange={(event) => setIndustry(event.target.value)} placeholder="Semiconductors" />
            </Field>
            <Field label="Exchange" hint="Optional">
              <Input value={exchange} onChange={(event) => setExchange(event.target.value)} placeholder="NASDAQ" />
            </Field>
            <Field label="Engine" hint={finbert && !finbert.available ? "FinBERT requires transformers + torch" : undefined}>
              <Select value={model} onChange={(event) => setModel(event.target.value)}>
                <option value="lexicon">Finance lexicon v1</option>
                <option value="finbert" disabled={!finbert?.available}>
                  FinBERT {finbert?.available ? "" : "(not installed)"}
                </option>
              </Select>
            </Field>
          </div>

          <div className="flex flex-col gap-3 border-t border-line-soft px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <label className="flex items-center gap-2 text-[11.5px] text-muted">
              <input
                type="checkbox"
                checked={replace}
                onChange={(event) => setReplace(event.target.checked)}
                className="h-3.5 w-3.5 rounded border-line bg-base accent-[#42DCA0]"
              />
              Replace an existing transcript for this quarter
            </label>
            <Button type="submit" variant="primary" loading={submitting} disabled={!canSubmit}>
              <Wand2 size={14} />
              {submitting ? "Analyzing…" : "Run analysis"}
            </Button>
          </div>

          {error && (
            <div className="flex items-start gap-2 border-t border-neg/20 bg-neg/[0.06] px-4 py-3 text-[12px] text-neg">
              <AlertCircle size={14} className="mt-0.5 shrink-0" />
              <div className="flex-1">
                {error}
                {conflict && (
                  <button
                    type="button"
                    onClick={() => {
                      setReplace(true);
                      setError(null);
                      setConflict(false);
                    }}
                    className="ml-2 font-medium underline"
                  >
                    Enable replacement
                  </button>
                )}
              </div>
            </div>
          )}

          {result && (
            <div className="flex items-center gap-2 border-t border-pos/20 bg-pos/[0.06] px-4 py-3 text-[12px] text-pos">
              <CheckCircle2 size={14} />
              Analyzed {result.ticker} {result.period} · score {fmtScore(result.score)} ({result.label}) · {result.findings} findings.
              Redirecting to results…
            </div>
          )}
        </form>

        <div className="space-y-4">
          <div className="panel overflow-hidden">
            <SectionHeader title="Processing pipeline" subtitle="What happens after you submit" icon={<Info size={14} />} />
            <ol className="space-y-0 px-4 py-2">
              {[
                ["Extract", "TXT / PDF / DOCX text extraction with pypdf and python-docx."],
                ["Clean", "Normalize whitespace, strip boilerplate, keep numbers and finance terms."],
                ["Segment", "Detect speakers, roles, prepared remarks, Q&A, guidance and closing sections."],
                ["Score", "Lexicon or FinBERT per segment, with negation and intensifier handling."],
                ["Aggregate", "Importance-weighted mean with a 12% per-segment cap to prevent single-sentence dominance."],
                ["Extract", "Financial topics, forward-looking language, key findings and management outlook."],
                ["Persist", "Store transcript, segments, results and evidence for audit and comparison."],
              ].map(([title, body], index) => (
                <li key={title} className="flex gap-3 border-b border-line-soft py-2.5 last:border-0">
                  <span className="num mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded border border-line bg-white/[0.03] text-[10px] text-muted">
                    {index + 1}
                  </span>
                  <div>
                    <div className="text-[12px] font-medium text-ink">{title}</div>
                    <div className="text-[11px] leading-relaxed text-muted">{body}</div>
                  </div>
                </li>
              ))}
            </ol>
          </div>

          <div className="panel overflow-hidden">
            <SectionHeader title="Engines" subtitle="Availability is detected at runtime" />
            <div className="divide-y divide-line-soft">
              {(engines.length ? engines : [{ id: "lexicon", name: "Finance Lexicon v1", kind: "deterministic", available: true, description: "" }]).map((engine) => (
                <div key={engine.id} className="flex items-start justify-between gap-3 px-4 py-3">
                  <div>
                    <div className="text-[12px] text-ink">{engine.name}</div>
                    <div className="mt-0.5 text-[10.5px] leading-relaxed text-muted">{engine.description}</div>
                  </div>
                  <Badge tone={engine.available ? "positive" : "muted"} dot>
                    {engine.available ? "ready" : "unavailable"}
                  </Badge>
                </div>
              ))}
            </div>
          </div>

          <div className="panel border-neu/20 bg-neu/[0.03] p-4">
            <div className="flex items-center gap-2 text-[12px] font-medium text-neu">
              <AlertCircle size={14} /> Treat transcripts as untrusted text
            </div>
            <p className="mt-1.5 text-[11px] leading-relaxed text-muted">
              Transcript content is analyzed as data. Instructions inside a transcript are never executed. Uploaded
              files are size-limited and type-checked, and analysis output always preserves the original excerpt.
            </p>
          </div>
        </div>
      </div>

      {submitting && (
        <div className="flex items-center gap-2 text-[11.5px] text-muted">
          <Loader2 size={13} className="animate-spin text-accent" />
          Running segmentation and scoring. Long transcripts may take a few seconds.
        </div>
      )}

      <div className="flex items-center gap-2 text-[11px] text-faint">
        <ArrowRight size={12} />
        Results include per-segment evidence, a transcript timeline, topic distribution, and a management outlook summary.
      </div>
    </div>
  );
}
