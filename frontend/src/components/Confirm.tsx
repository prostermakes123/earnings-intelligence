import { useEffect, useRef, useState } from "react";
import { cn } from "../lib/format";

interface Opts { title: string; message: string; details?: string[]; confirmLabel: string; danger?: boolean }
let opener: ((o: Opts) => Promise<boolean>) | null = null;

/** In-app replacement for window.confirm. Resolves true when confirmed. Needs <ConfirmHost/> mounted (Layout does). */
export function confirmDialog(o: Opts): Promise<boolean> {
  return opener ? opener(o) : Promise.resolve(window.confirm(`${o.title}\n\n${o.message}`));
}

/** Native <dialog> (Esc closes, focus stays inside, background inert). Cancel is focused first so Enter never destroys by accident. */
export function ConfirmHost() {
  const ref = useRef<HTMLDialogElement>(null);
  const [opts, setOpts] = useState<Opts | null>(null);
  const resolver = useRef<((v: boolean) => void) | null>(null);
  useEffect(() => {
    opener = (o) => new Promise<boolean>((resolve) => { resolver.current = resolve; setOpts(o); });
    return () => { opener = null; };
  }, []);
  useEffect(() => { if (opts && !ref.current?.open) ref.current?.showModal(); }, [opts]);
  const done = (v: boolean) => { resolver.current?.(v); resolver.current = null; ref.current?.close(); setOpts(null); };
  return (
    <dialog ref={ref} onClose={() => resolver.current && done(false)} aria-labelledby="confirm-title" aria-describedby="confirm-body"
      onClick={(e) => { if (e.target === ref.current) done(false); }}
      className="m-auto w-[min(440px,calc(100vw-32px))] rounded-xl border border-line bg-raised p-0 text-ink shadow-2xl backdrop:bg-black/70">
      {opts && (
        <div className="p-5">
          <h2 id="confirm-title" className="font-display text-[17px] font-semibold">{opts.title}</h2>
          <div id="confirm-body" className="mt-2 text-[13.5px] leading-relaxed text-muted">
            <p>{opts.message}</p>
            {opts.details && <ul className="mt-2 list-disc space-y-1 pl-5">{opts.details.map((d) => <li key={d}>{d}</li>)}</ul>}
          </div>
          <div className="mt-5 flex justify-end gap-2">
            <button type="button" autoFocus onClick={() => done(false)} className="h-10 rounded-full border border-line px-4 text-[13px] font-semibold text-ink hover:bg-white/[0.06]">Cancel</button>
            <button type="button" onClick={() => done(true)}
              className={cn("h-10 rounded-full px-4 text-[13px] font-semibold", opts.danger ? "bg-neg text-black hover:brightness-110" : "bg-accent text-black hover:brightness-110")}>{opts.confirmLabel}</button>
          </div>
        </div>
      )}
    </dialog>
  );
}
