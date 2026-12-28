import { announce } from "../lib/announce";
import { useEffect, useRef, useState } from "react";
import { Plus, Send, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { cn } from "../lib/format";
import { Button, PageHeader, Textarea } from "../components/ui";
import { confirmDialog } from "../components/Confirm";
import { Card, ErrorBox, KIND_LABEL, KindBadge, Note, ResearchAnswerView, useAction, type ResearchAnswer } from "../components/fi";

interface Message { id: number; role: "user" | "assistant"; content: { question?: string } & Partial<ResearchAnswer>; created_at: string }
interface SessionDetail { id: number; title: string; messages: Message[] }

const EXAMPLES = ["Why did NVDA move after its latest earnings?", "Compare MSFT and GOOGL operating margins and valuation.",
  "What changed in AAPL's latest 10-K risk factors?",
  "Which large-cap stocks in the screener have the highest ROE?", "How do current Treasury yields compare with a year ago?"];

export default function Assistant() {
  const list = useApi<{ sessions: { id: number; title: string; created_at: string }[] }>("/research/sessions");
  const [sid, setSid] = useState<number | null>(null);
  const [version, setVersion] = useState(0);
  const detail = useApi<SessionDetail>(sid ? `/research/sessions/${sid}?v=${version}` : null);
  const [question, setQuestion] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const bottom = useRef<HTMLDivElement>(null);
  const messages = sid ? detail.data?.messages ?? [] : [];
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [messages.length, pending]);

  const ask = (q: string) => {
    if (!q.trim() || busy) return;
    setPending(q);
    setQuestion("");
    void run(async () => {
      try {
        const r = await api.post<{ session_id: number; answer: ResearchAnswer }>("/research/ask", { question: q, session_id: sid });
        setSid(r.session_id);
        announce("Answer ready");
        setVersion((v) => v + 1);
        list.refetch();
      } finally {
        setPending(null);
      }
    });
  };

  return (
    <div className="space-y-4 animate-fade-up">
      <PageHeader eyebrow="Research" title="Research assistant"
        description="Answers are built from data retrieved for each question (quotes, fundamentals, earnings, SEC filings, news and macro) and cite their sources. Each section is labelled by kind." />
      <div className="flex flex-wrap gap-1.5">{Object.keys(KIND_LABEL).map((k) => <KindBadge key={k} kind={k} />)}</div>
      <div className="grid gap-4 xl:grid-cols-[240px_minmax(0,1fr)]">
        <Card title="Sessions" bodyClass="p-2" action={<button type="button" onClick={() => setSid(null)} className="flex items-center gap-1 text-[12px] text-accent"><Plus size={12} /> New</button>}>
          <div className="max-h-[60vh] space-y-0.5 overflow-y-auto">
            {list.data?.sessions.length ? list.data.sessions.map((s) => (
              <div key={s.id} className={cn("group flex items-center gap-1 rounded-md px-2 py-1.5 text-[12px]", s.id === sid ? "bg-accent/10 text-ink" : "text-muted hover:bg-white/[0.04]")}>
                <button type="button" onClick={() => setSid(s.id)} className="min-w-0 flex-1 truncate text-left" title={s.title}>{s.title}</button>
                <button type="button" aria-label="Delete session" className="opacity-0 hover:text-neg group-hover:opacity-100"
                  onClick={() => void confirmDialog({ title: "Delete this research session?", message: "Its questions and answers are removed. This can't be undone.", confirmLabel: "Delete session", danger: true })
                    .then((ok) => { if (ok) void run(async () => { await api.del(`/research/sessions/${s.id}`); if (s.id === sid) setSid(null); list.refetch(); }); })}><Trash2 size={12} /></button>
              </div>
            )) : <p className="p-2 text-[12px] text-faint">No saved sessions.</p>}
          </div>
        </Card>
        <div className="space-y-3">
          {messages.length === 0 && !pending && (
            <Card title="Ask a research question">
              <div className="flex flex-wrap gap-1.5">{EXAMPLES.map((x) => (
                <button key={x} type="button" onClick={() => ask(x)} className="rounded-full border border-line px-2.5 py-1 text-[12px] text-muted hover:border-accent/50 hover:text-ink">{x}</button>
              ))}</div>
            </Card>
          )}
          {messages.map((m) => m.role === "user" ? (
            <div key={m.id} className="ml-auto w-fit max-w-[80%] rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-[13px] text-ink">{m.content.question}</div>
          ) : (
            <Card key={m.id}>{m.content.sections ? <ResearchAnswerView answer={m.content as ResearchAnswer} onFollowUp={ask} /> : <p className="text-[12px] text-muted">{m.content.summary}</p>}</Card>
          ))}
          {pending && <>
            <div className="ml-auto w-fit max-w-[80%] rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-[13px] text-ink">{pending}</div>
            <Card><div className="flex items-center gap-2 text-[12px] text-muted"><span className="h-2 w-2 animate-pulse rounded-full bg-accent" /> Retrieving data and writing the answer (usually 10–40 seconds)…</div></Card>
          </>}
          <ErrorBox message={error ?? detail.error} />
          <div ref={bottom} />
          <form className="panel sticky bottom-3 flex gap-2 p-2" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
            <Textarea rows={2} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder={sid ? "Ask a follow-up…" : "Ask about a company, earnings, filings or the economy"}
              aria-label="Research question" onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(question); } }} />
            <Button variant="primary" type="submit" loading={busy} disabled={question.trim().length < 3} className="self-end"><Send size={13} /> Ask</Button>
          </form>
          <Note>The assistant only cites figures present in the retrieved data; anything missing is stated as missing.</Note>
        </div>
      </div>
    </div>
  );
}
