import type { ReactNode } from "react";
import { cn } from "../lib/format";

export interface Digest { summary: string; themes: { theme: string; detail: string; tone?: string; items: number[] }[]; watch_next: string[]; model: string; label: string;
  articles: { n: number; headline: string; url: string; source: string }[] }

// Same pattern as the earnings bull/bear blocks: heading on its own line, then prose or a bullet list.
// Heading colour = the AI's sentiment: green positive, red negative, white neutral/mixed (same colours as bull/bear).
const toneClass = (tone?: string) => tone === "positive" ? "text-pos" : tone === "negative" ? "text-neg" : "text-ink";
export function Section({ title, tone, children, className }: { title: string; tone?: string; children: ReactNode; className?: string }) {
  return <div className={className}><div className={cn("mb-1 text-[13px] font-semibold", toneClass(tone))}>{title}</div>{children}</div>;
}
export const Bullets = ({ items }: { items: string[] }) => items.length
  ? <ul className="list-disc space-y-1 pl-4 text-[13px] leading-relaxed text-muted">{items.map((x, i) => <li key={i}>{x}</li>)}</ul>
  : <p className="text-[13px] text-faint">Not stated</p>;

/** AI digest body: summary, tone-coloured themes with [n] source links, and what to watch. */
export function DigestBody({ digest, columns = 2 }: { digest: Digest; columns?: 1 | 2 }) {
  return (
    <>
      <p className="max-w-[75ch] text-[14px] leading-relaxed text-ink">{digest.summary}</p>
      <div className={cn("mt-4 grid gap-x-6 gap-y-4", columns === 2 && "md:grid-cols-2")}>{(digest.themes ?? []).map((t) => (
        <Section key={t.theme} title={t.theme} tone={t.tone}>
          <p className="text-[13px] leading-relaxed text-muted">{t.detail}{" "}
            {(t.items ?? []).map((n) => { const a = digest.articles.find((x) => x.n === n); return a ? <a key={n} href={a.url} target="_blank" rel="noreferrer" title={a.headline} className="num text-[12px] text-accent hover:underline">[{n}]</a> : null; })}</p>
        </Section>
      ))}</div>
      {(digest.watch_next?.length ?? 0) > 0 && <Section title="Watch next" className="mt-4 border-t border-line-soft pt-3"><Bullets items={digest.watch_next} /></Section>}
    </>
  );
}
