import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ExternalLink, Search, Sparkles } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { cn } from "../lib/format";
import { Button, Input, PageHeader, Select, TabPanel, Tabs } from "../components/ui";
import { Card, DataTable, ErrorBox, Note, Unavailable, compact, num, useAction, type Column } from "../components/fi";

interface Filing { accession: string; form: string; filing_date: string; report_date: string | null; description: string; items: string; document_url: string; index_url: string; analyzed: boolean }
interface Filings { ticker: string; cik: number; name: string; sic_description: string | null; filings: Filing[] }
interface SearchHit { accession: string; form: string; filing_date: string; company: string; period: string | null; document_url: string }
interface Part { summary: string; key_points: string[]; sections_used: string[] }
interface Analysis { accession: string; ticker: string; form: string; document_url: string; model: string; created_at: string; label: string;
  analysis: Record<string, Part> & { material_changes?: string[] }; filing: Filing; previous_filing: Filing | null;
  risk_factor_comparison: { similarity: number; added: string[]; removed: string[]; length_change_pct: number | null } | null; sections_found: Record<string, number> }
type Facts = { name: string; annual: Record<string, number | string>[]; source: string }

const FORMS = ["", "10-K", "10-Q", "8-K", "DEF 14A", "4"];
const PARTS: [string, string][] = [["business_overview", "Business overview"], ["revenue_segments", "Revenue segments"], ["risk_factors", "Risk factors"],
  ["mdna", "Management discussion & analysis"], ["financial_statements", "Financial statements"], ["cash_flow", "Cash flow"],
  ["debt_obligations", "Debt & obligations"], ["important_developments", "Important developments"], ["changes_from_previous", "Changes from previous filing"]];
const ANALYZABLE = new Set(["10-K", "10-Q", "8-K", "DEF 14A"]);

function AnalysisView({ a }: { a: Analysis }) {
  const cmp = a.risk_factor_comparison;
  return (
    <Card title={`${a.form} filed ${a.filing.filing_date}${a.filing.report_date ? ` · period ${a.filing.report_date}` : ""}`}
      subtitle={`${a.label} Model ${a.model}. Sections extracted: ${Object.entries(a.sections_found).map(([k, v]) => `${k} (${num(v, 0)} chars)`).join(", ")}`}
      action={<a href={a.document_url} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-[12px] text-accent">Open filing <ExternalLink size={11} /></a>}>
      {(a.analysis.material_changes?.length ?? 0) > 0 && (
        <div className="mb-3 rounded-md border border-warn/30 bg-warn/5 p-2.5 text-[12px]"><b className="text-warn">Material changes vs previous filing</b>
          <ul className="mt-1 list-disc pl-4 text-muted">{a.analysis.material_changes!.map((c, i) => <li key={i}>{c}</li>)}</ul></div>
      )}
      <div className="grid gap-3 md:grid-cols-2">
        {PARTS.map(([k, label]) => { const p = a.analysis[k]; return p ? (
          <div key={k} className="rounded-md border border-line-soft bg-base/40 p-3">
            <div className="text-[12.5px] font-semibold text-ink">{label}</div>
            <p className="mt-1 text-[12px] leading-relaxed text-muted">{p.summary}</p>
            {p.key_points?.length > 0 && <ul className="mt-1 list-disc pl-4 text-[12px] text-ink/85">{p.key_points.map((x, i) => <li key={i}>{x}</li>)}</ul>}
            {p.sections_used?.length > 0 && <div className="mt-1 text-[12px] text-faint">From: {p.sections_used.join(", ")}</div>}
          </div>) : null; })}
      </div>
      {cmp && (
        <div className="mt-3 text-[12px]">
          <div className="label mb-1">Risk-factor headings vs {a.previous_filing?.filing_date} filing (text comparison, no AI)</div>
          <p className="text-muted">Similarity {(cmp.similarity * 100).toFixed(0)}%{cmp.length_change_pct != null ? ` · length ${cmp.length_change_pct > 0 ? "+" : ""}${cmp.length_change_pct}%` : ""}</p>
          <div className="mt-1 grid gap-3 md:grid-cols-2">
            <div><b className="text-pos">Added ({cmp.added.length})</b><ul className="mt-0.5 max-h-48 list-disc overflow-y-auto pl-4 text-muted">{cmp.added.map((x, i) => <li key={i}>{x}</li>)}</ul></div>
            <div><b className="text-neg">Removed ({cmp.removed.length})</b><ul className="mt-0.5 max-h-48 list-disc overflow-y-auto pl-4 text-muted">{cmp.removed.map((x, i) => <li key={i}>{x}</li>)}</ul></div>
          </div>
        </div>
      )}
    </Card>
  );
}

function CompanyTab() {
  const initial = useSearchParams()[0].get("ticker")?.toUpperCase() ?? ""; // deep link from a company tab
  const [ticker, setTicker] = useState(initial || "AAPL");
  const [form, setForm] = useState("");
  const [data, setData] = useState<Filings | null>(null);
  const [facts, setFacts] = useState<Facts | null>(null);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [working, setWorking] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const load = () => void run(async () => {
    setAnalysis(null);
    const t = ticker.trim().toUpperCase();
    const [f, x] = await Promise.all([api.get<Filings>(`/sec/${encodeURIComponent(t)}/filings`), api.get<Facts>(`/sec/${encodeURIComponent(t)}/financials`).catch(() => null)]);
    setData(f); setFacts(x);
  });
  useEffect(() => { if (initial) load(); }, [initial]); // eslint-disable-line react-hooks/exhaustive-deps
  const open = (f: Filing) => void run(async () => {
    setWorking(f.accession);
    try {
      try { setAnalysis(await api.get<Analysis>(`/sec/analysis/${f.accession}`)); return; }
      catch (e) { if (!(e instanceof ApiError && e.status === 404)) throw e; }
      setAnalysis(await api.post<Analysis>("/sec/analyze", { ticker: data!.ticker, accession: f.accession }));
      setData((d) => d && { ...d, filings: d.filings.map((x) => (x.accession === f.accession ? { ...x, analyzed: true } : x)) });
    } finally { setWorking(null); }
  });
  const cols: Column<Filing>[] = [
    { key: "form", label: "Form", render: (f) => <b className="text-ink">{f.form}</b> },
    { key: "filing_date", label: "Filed" }, { key: "report_date", label: "Period", render: (f) => f.report_date ?? "—" },
    { key: "description", label: "Description", render: (f) => <span className="block max-w-[320px] truncate text-muted" title={f.description}>{f.description || (f.items ? `Items ${f.items}` : "—")}</span> },
    { key: "links", label: "", render: (f) => <span className="flex justify-end gap-3">
      <a href={f.document_url} target="_blank" rel="noreferrer" className="text-accent hover:underline">Document</a>
      {ANALYZABLE.has(f.form) && <button type="button" disabled={busy} onClick={() => open(f)} className="flex items-center gap-1 text-accent hover:underline disabled:opacity-50">
        <Sparkles size={11} />{working === f.accession ? "Analyzing…" : f.analyzed ? "View summary" : "Summarize"}</button>}</span> },
  ];
  const rows = (data?.filings ?? []).filter((f) => !form || f.form === form);
  return (
    <div className="space-y-4">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); load(); }}>
        <label><span className="label mb-1 block">Ticker</span><Input value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} className="w-28" /></label>
        <label><span className="label mb-1 block">Form</span><Select value={form} onChange={(e) => setForm(e.target.value)} className="w-32">{FORMS.map((f) => <option key={f} value={f}>{f || "All forms"}</option>)}</Select></label>
        <Button variant="primary" type="submit" loading={busy && !working}>Load filings</Button>
      </form>
      <ErrorBox message={error} />
      {working && <Note>Downloading the filing and the previous one of the same form from EDGAR, extracting sections and summarizing. This can take up to a minute.</Note>}
      {analysis && <AnalysisView a={analysis} />}
      {!data ? <Unavailable>Load a company to list its recent filings from SEC EDGAR.</Unavailable> : (
        <Card title={`${data.name} · CIK ${data.cik}`} subtitle={data.sic_description ?? undefined} bodyClass="p-0">
          <DataTable rows={rows} columns={cols} rowKey={(f) => f.accession} searchText={(f) => `${f.form} ${f.description} ${f.items}`} maxHeight={480} empty="No filings of this form." />
        </Card>
      )}
      {facts && facts.annual.length > 0 && (
        <Card title="Reported annual financials (XBRL, 10-K)" subtitle={facts.source} bodyClass="p-0">
          <div className="overflow-x-auto"><table className="w-full text-[12px]"><thead className="text-[12px] text-muted"><tr>
            {["FY", "Revenue", "Operating income", "Net income", "Op. cash flow", "CapEx", "Cash", "LT debt", "Diluted EPS"].map((h) => <th key={h} className="px-3 py-2 text-right first:text-left">{h}</th>)}</tr></thead>
            <tbody>{facts.annual.map((y) => <tr key={String(y.year)} className="border-t border-line-soft"><td className="px-3 py-1.5">{String(y.year)}</td>
              {["revenue", "operating_income", "net_income", "operating_cash_flow", "capital_expenditures", "cash", "long_term_debt"].map((k) => <td key={k} className="num px-3 text-right">{compact(y[k] as number | undefined, "$")}</td>)}
              <td className="num px-3 text-right">{num(y.eps_diluted as number | undefined)}</td></tr>)}</tbody></table></div>
        </Card>
      )}
    </div>
  );
}

function SearchTab() {
  const [q, setQ] = useState("");
  const [ticker, setTicker] = useState("");
  const [forms, setForms] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const { busy, error, run } = useAction();
  return (
    <div className="space-y-4">
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => {
        const p = new URLSearchParams({ q, ...(ticker ? { ticker } : {}), ...(forms ? { forms } : {}) });
        setHits((await api.get<{ results: SearchHit[] }>(`/sec/search?${p}`)).results); }); }}>
        <label className="min-w-[260px] flex-1"><span className="label mb-1 block">Full-text search</span><Input value={q} onChange={(e) => setQ(e.target.value)} placeholder='e.g. "supply chain" tariffs' /></label>
        <label><span className="label mb-1 block">Ticker</span><Input value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} className="w-24" /></label>
        <label><span className="label mb-1 block">Form</span><Select value={forms} onChange={(e) => setForms(e.target.value)} className="w-32">{FORMS.map((f) => <option key={f} value={f}>{f || "All forms"}</option>)}</Select></label>
        <Button variant="primary" type="submit" loading={busy} disabled={q.trim().length < 2}><Search size={13} /> Search</Button>
      </form>
      <ErrorBox message={error} />
      {hits && (
        <Card title={`${hits.length} matching filings`} subtitle="SEC EDGAR full-text search (filings since 2001)" bodyClass="p-0">
          {hits.length ? hits.map((h) => (
            <div key={h.accession + h.document_url} className="flex flex-wrap items-center gap-3 border-b border-line-soft px-4 py-2 text-[12px] last:border-0">
              <b className="w-16 text-ink">{h.form}</b><span className="num text-muted">{h.filing_date}</span>
              <span className="min-w-0 flex-1 truncate text-ink">{h.company}</span>{h.period && <span className="text-faint">period {h.period}</span>}
              <a href={h.document_url} target="_blank" rel="noreferrer" className="text-accent hover:underline">Open</a>
            </div>
          )) : <div className="p-4"><Unavailable>No filings matched.</Unavailable></div>}
        </Card>
      )}
    </div>
  );
}

export default function SecFilings() {
  const [tab, setTab] = useState<"company" | "search">("company");
  return (
    <div className={cn("space-y-4 animate-fade-up")}>
      <PageHeader eyebrow="Research" title="SEC filings" description="10-K, 10-Q, 8-K, proxy statements and Form 4 insider filings from EDGAR, with section extraction, comparison with the previous filing, and AI summaries."
        actions={<Tabs panelId="sec-panel" tabs={[{ value: "company", label: "By company" }, { value: "search", label: "Full-text search" }]} value={tab} onChange={setTab} />} />
      <TabPanel id="sec-panel" value={tab}>{tab === "company" ? <CompanyTab /> : <SearchTab />}</TabPanel>
      <Note>Data comes directly from SEC EDGAR. AI summaries use only extracted filing text and should be checked against the linked documents.</Note>
    </div>
  );
}
