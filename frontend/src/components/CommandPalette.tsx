import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { CornerDownLeft, Search } from "lucide-react";
import { cn } from "../lib/format";

export type Command = { label: string; to: string; group: string };

// Ctrl/Cmd+K: jump to any page or look up a ticker. No open/close animation: it is keyboard-driven and used often.
export function CommandPalette({ commands }: { commands: Command[] }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const navigate = useNavigate();

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        const dialog = ref.current;
        if (!dialog) return;
        if (dialog.open) dialog.close();
        else { setQuery(""); setIndex(0); dialog.showModal(); }
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    const pages = q ? commands.filter((c) => `${c.label} ${c.group}`.toLowerCase().includes(q)) : commands;
    const ticker = query.trim().toUpperCase();
    const lookup: Command[] = /^[A-Z.\-]{1,6}$/.test(ticker) ? [{ label: `Look up ${ticker}`, to: `/companies?q=${encodeURIComponent(ticker)}`, group: "Company" }] : [];
    return [...pages, ...lookup];
  }, [query, commands]);

  function go(command: Command | undefined) {
    if (!command) return;
    ref.current?.close();
    navigate(command.to);
  }

  return (
    <dialog ref={ref} aria-label="Go to a page"
      className="m-auto mt-[12vh] w-[min(560px,calc(100vw-2rem))] overflow-hidden rounded-lg border border-line bg-[#1A1C1F] p-0 text-ink shadow-2xl backdrop:bg-black/60"
      onClick={(event) => { if (event.target === ref.current) ref.current?.close(); }}>
      <div className="flex items-center gap-2 border-b border-line px-3">
        <Search size={15} className="text-faint" aria-hidden />
        <input autoFocus value={query} placeholder="Go to a page or type a ticker" aria-label="Search pages"
          aria-controls="palette-results" aria-activedescendant={results[index] ? `palette-${index}` : undefined}
          onChange={(e) => { setQuery(e.target.value); setIndex(0); }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setIndex((i) => Math.min(i + 1, results.length - 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setIndex((i) => Math.max(i - 1, 0)); }
            else if (e.key === "Enter") { e.preventDefault(); go(results[index]); }
          }}
          className="h-12 w-full bg-transparent text-[15px] text-ink placeholder:text-faint outline-none" />
      </div>
      <ul id="palette-results" role="listbox" className="max-h-[50vh] overflow-y-auto py-1">
        {results.length === 0 && <li className="px-4 py-3 text-[13px] text-muted">No page matches “{query}”.</li>}
        {results.map((c, i) => (
          <li key={c.to + c.label} id={`palette-${i}`} role="option" aria-selected={i === index}
            onMouseMove={() => setIndex(i)} onClick={() => go(c)}
            className={cn("flex cursor-pointer items-center justify-between gap-3 px-4 py-2 text-[13.5px]", i === index ? "bg-white/[0.06] text-ink" : "text-muted")}>
            <span>{c.label} <span className="ml-1 text-[12px] text-faint">{c.group}</span></span>
            {i === index && <CornerDownLeft size={13} className="text-faint" aria-hidden />}
          </li>
        ))}
      </ul>
    </dialog>
  );
}
