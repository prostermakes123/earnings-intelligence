import { Suspense, lazy, useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Bell,
  BellRing,
  BookOpenText,
  Bot,
  BotMessageSquare,
  Calculator,
  CalendarClock,
  FileText,
  FlaskConical,
  Globe2,
  Landmark,
  LayoutDashboard,
  ListChecks,
  Menu,
  Newspaper,
  Plus,
  Search,
  Settings as SettingsIcon,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import { useDebounced } from "../lib/hooks";
import { searchSymbols, type SymbolHit } from "../lib/symbols";
import { cn } from "../lib/format";
import { CommandPalette, type Command } from "./CommandPalette";
import { ConfirmHost } from "./Confirm";

const Stock = lazy(() => import("../pages/Stock"));

const NAV_GROUPS: { label: string; items: { to: string; label: string; icon: typeof LayoutDashboard; end?: boolean; also?: string[] }[] }[] = [
  { label: "", items: [{ to: "/", label: "Overview", icon: LayoutDashboard, end: true }] },
  {
    label: "Markets",
    items: [
      { to: "/markets", label: "Markets", icon: Globe2 },
      { to: "/screener", label: "Screener", icon: SlidersHorizontal },
      { to: "/watchlists", label: "Watchlists", icon: ListChecks },
      { to: "/earnings", label: "Earnings", icon: CalendarClock, also: ["/future", "/historical"] },
      { to: "/news", label: "News", icon: Newspaper },
      { to: "/macro", label: "Economy", icon: Landmark },
    ],
  },
  {
    label: "Research",
    items: [
      { to: "/assistant", label: "Research assistant", icon: Bot },
      { to: "/sec", label: "SEC filings", icon: FileText },
      { to: "/quant", label: "Quant lab", icon: FlaskConical },
      { to: "/valuation", label: "Valuation", icon: Calculator },
    ],
  },
  // One entry: history, performance and the activity log are tabs on the paper trading page.
  { label: "Simulated trading", items: [{ to: "/paper", label: "Paper trading agent", icon: BotMessageSquare }] },
  {
    label: "Your setup",
    items: [
      { to: "/alerts", label: "Alerts", icon: BellRing },
      { to: "/briefings", label: "Daily briefings", icon: BookOpenText },
      { to: "/settings", label: "Settings", icon: SettingsIcon },
    ],
  },
];

const COMMANDS: Command[] = [
  ...NAV_GROUPS.flatMap((g) => g.items.map((i) => ({ label: i.label, to: i.to, group: g.label || "Home" }))),
  { label: "Upcoming earnings", to: "/future", group: "Earnings" },
  { label: "Earnings archive", to: "/historical", group: "Earnings" },
  { label: "Compare earnings", to: "/earnings/compare", group: "Earnings" },
  { label: "Notifications", to: "/notifications", group: "Your setup" },
  // Pages reachable only from other pages; listed so Ctrl+K reaches every route.
  { label: "Tracked companies", to: "/companies", group: "Research" },
  { label: "Transcript analyzer", to: "/analyzer", group: "Research" },
  { label: "Sentiment trends", to: "/sentiment", group: "Research" },
  { label: "Sentiment drift", to: "/drift", group: "Research" },
  { label: "Event study", to: "/event-study", group: "Research" },
  { label: "Backtesting", to: "/backtesting", group: "Research" },
  { label: "Predictor", to: "/predictor", group: "Research" },
  { label: "Model performance", to: "/models", group: "Research" },
];

function Logo() {
  return (
    <Link to="/" className="flex items-center gap-2.5">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden>
        <path d="M3 17 8.5 11l4 3.5L21 5" stroke="#00C805" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span className="font-display text-[16px] font-semibold tracking-tight text-ink">Finance Intelligence</span>
    </Link>
  );
}

const TICKER_RE = /^[A-Za-z][A-Za-z.\-]{0,9}$/;

function SearchBox({ onNavigate }: { onNavigate?: () => void }) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [results, setResults] = useState<SymbolHit[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [active, setActive] = useState(0);
  const debounced = useDebounced(query.trim(), 250);
  const navigate = useNavigate();
  const boxRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "/" && !["INPUT", "TEXTAREA"].includes((event.target as HTMLElement)?.tagName)) {
        event.preventDefault();
        inputRef.current?.focus();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    let alive = true;
    setActive(0);
    setError(null);
    if (!debounced) { setResults([]); return; }
    setLoading(true);
    searchSymbols(debounced)
      .then((hits) => { if (alive) setResults(hits); })
      .catch((e: Error) => { if (alive) { setResults([]); setError(e.message); } })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [debounced]);

  useEffect(() => {
    function onClick(event: MouseEvent) {
      if (boxRef.current && !boxRef.current.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  function openTicker(symbol: string, name?: string) {
    navigate(`/stock/${encodeURIComponent(symbol.toUpperCase())}`, { state: { name, newTab: true } });
    setOpen(false);
    setQuery("");
    inputRef.current?.blur();
    onNavigate?.();
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const pick = results[active];
    if (pick) openTicker(pick.symbol, pick.name);
    else if (TICKER_RE.test(query.trim())) openTicker(query.trim());
  }

  const listId = onNavigate ? "symbol-results-m" : "symbol-results";
  const showList = open && query.trim().length > 0;
  return (
    <div ref={boxRef} className="relative w-full max-w-md">
      <form onSubmit={submit} role="search">
        <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-faint" />
        <input
          ref={inputRef}
          value={query}
          onChange={(event) => { setQuery(event.target.value); setOpen(true); }}
          onFocus={() => setOpen(true)}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown") { event.preventDefault(); setActive((i) => Math.min(i + 1, results.length - 1)); }
            else if (event.key === "ArrowUp") { event.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
            else if (event.key === "Escape") setOpen(false);
          }}
          placeholder="Search any US stock or ETF"
          aria-label="Search companies"
          role="combobox"
          aria-expanded={showList}
          aria-controls={listId}
          aria-activedescendant={showList && results[active] ? `${listId}-${active}` : undefined}
          autoComplete="off"
          className="h-9 w-full rounded-lg border border-line bg-surface/80 pr-14 text-[12.5px] text-ink placeholder:text-faint focus-ring transition-colors"
          style={{ paddingLeft: 34 }}
        />
        <kbd className="pointer-events-none absolute right-2.5 top-1/2 hidden [@media(pointer:fine)]:block -translate-y-1/2 rounded border border-line bg-white/[0.03] px-1.5 py-0.5 text-[12px] text-faint">
          /
        </kbd>
      </form>
      {showList && (
        <div className="absolute left-0 right-0 top-11 z-50 overflow-hidden rounded-lg border border-line bg-[#1A1C1F] shadow-2xl">
          {loading && results.length === 0 && <div className="px-3 py-3 text-[12px] text-muted">Searching US-listed securities…</div>}
          {error && <div className="px-3 py-3 text-[12px] text-neg">{error}</div>}
          {!loading && !error && results.length === 0 && debounced && (
            <div className="px-3 py-3 text-[12px] text-muted">No US-listed match for “{query.trim()}”.</div>
          )}
          <ul id={listId} role="listbox" aria-label="Matching securities">
            {results.map((row, i) => (
              <li
                key={row.symbol}
                id={`${listId}-${i}`}
                role="option"
                aria-selected={i === active}
                onMouseEnter={() => setActive(i)}
                onMouseDown={(event) => { event.preventDefault(); openTicker(row.symbol, row.name); }}
                className={cn("flex cursor-pointer items-center gap-2.5 border-b border-line-soft px-3 py-2 last:border-0", i === active && "bg-white/[0.06]")}
              >
                <span className="num rounded bg-white/[0.05] px-1.5 py-0.5 text-[12px] font-semibold text-ink">{row.symbol}</span>
                <span className="min-w-0 flex-1 truncate text-[12px] text-muted">{row.name}</span>
                <span className="shrink-0 text-[12px] text-faint">{row.type}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

const STOCK_RE = /^\/stock\/([A-Za-z.\-]{1,10})\/?$/;
const stockOf = (path: string) => path.match(STOCK_RE)?.[1].toUpperCase() ?? null;
// Tabs are page paths ("/screener", "/stock/CRWV"). Older saves held bare tickers; convert them.
const readTabs = (): string[] => {
  try {
    const saved = localStorage.getItem("fi.tabs2");
    if (saved) return JSON.parse(saved);
    return (JSON.parse(localStorage.getItem("fi.tabs") ?? "[]") as string[]).map((t) => `/stock/${t}`);
  } catch { return []; }
};
const pageOf = (path: string) => {
  const pathname = path.split("?")[0];
  const cmd = COMMANDS.filter((c) => (c.to === "/" ? pathname === "/" : pathname.startsWith(c.to))).sort((a, b) => b.to.length - a.to.length)[0];
  const icon = NAV_GROUPS.flatMap((g) => g.items).find((i) => i.to === cmd?.to)?.icon ?? LayoutDashboard;
  return { label: cmd?.label ?? pathname, icon };
};

/** "+" menu: open a section or any US company in a new tab. Sections filter as you type; companies come from the all-US symbol search. */
function NewTabMenu({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SymbolHit[]>([]);
  const [active, setActive] = useState(0);
  const dq = useDebounced(q.trim(), 250);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let alive = true;
    searchSymbols(dq).then((h) => alive && setHits(h.slice(0, 6))).catch(() => alive && setHits([]));
    return () => { alive = false; };
  }, [dq]);
  useEffect(() => {
    const out = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) onClose(); };
    document.addEventListener("mousedown", out);
    return () => document.removeEventListener("mousedown", out);
  }, [onClose]);
  const needle = q.trim().toLowerCase();
  const sections = COMMANDS.filter((c) => !needle || c.label.toLowerCase().includes(needle));
  const items = [
    ...sections.map((c) => ({ key: c.to, to: c.to, label: c.label, hint: c.group, name: undefined as string | undefined })),
    ...(dq ? hits.map((h) => ({ key: `s-${h.symbol}`, to: `/stock/${h.symbol}`, label: h.symbol, hint: h.name, name: h.name })) : []),
  ];
  useEffect(() => setActive(0), [needle, hits]);
  const open = (i: number) => { const it = items[i]; if (!it) return; navigate(it.to, { state: { newTab: true, name: it.name } }); onClose(); };
  return (
    <div ref={ref} className="absolute right-0 top-10 z-50 w-80 rounded-lg border border-line bg-raised p-2 shadow-2xl">
      <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search a section or company" aria-label="Open in a new tab"
        role="combobox" aria-expanded aria-controls="newtab-list" aria-activedescendant={items[active] ? `newtab-${active}` : undefined} autoComplete="off"
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setActive((i) => Math.min(i + 1, items.length - 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
          else if (e.key === "Enter") { e.preventDefault(); open(active); }
          else if (e.key === "Escape") onClose();
        }}
        className="h-9 w-full rounded-md border border-line bg-surface px-3 text-[13px] text-ink placeholder:text-faint focus-ring" />
      <ul id="newtab-list" role="listbox" aria-label="Sections and companies" className="mt-1 max-h-80 overflow-y-auto">
        {items.map((it, i) => (
          <li key={it.key} id={`newtab-${i}`} role="option" aria-selected={i === active} onMouseEnter={() => setActive(i)} onMouseDown={(e) => { e.preventDefault(); open(i); }}
            className={cn("flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-[13px]", i === active && "bg-white/[0.06]",
              i === sections.length && i > 0 && "mt-1 border-t border-line-soft pt-2")}>
            <span className={cn("shrink-0", it.name ? "num font-semibold text-ink" : "text-ink")}>{it.label}</span>
            <span className="truncate text-[12px] text-faint">{it.hint}</span>
          </li>
        ))}
        {dq && !hits.length && <li className="px-2 py-1.5 text-[12px] text-faint">No US-listed company matches “{q.trim()}”.</li>}
      </ul>
    </div>
  );
}

/** Browser-style tab strip. Every tab is a page; the sidebar navigates the current tab, "+" opens a new one. */
function AppTabs({ tabs, current, names, onClose }: { tabs: string[]; current: string; names: Record<string, string>; onClose: (path: string) => void }) {
  const [menu, setMenu] = useState(false);
  const tab = "group flex h-9 w-[190px] shrink-0 items-center gap-2 rounded-t-lg border border-b-0 pl-3 pr-1.5 text-[12.5px] transition-colors";
  return (
    <div className="relative flex items-end gap-1 px-4 pt-1.5 md:px-6">
      <nav aria-label="Open tabs" className="flex min-w-0 items-end gap-1 overflow-x-auto [scrollbar-width:none]">
        {tabs.map((path) => {
          const t = stockOf(path), { label, icon: Icon } = pageOf(path), on = path === current;
          return (
            <div key={path} onAuxClick={(e) => { if (e.button === 1) { e.preventDefault(); onClose(path); } }}
              className={cn(tab, on ? "border-line bg-base text-ink" : "border-transparent text-muted hover:bg-white/[0.04] hover:text-ink")}>
              <Link to={path} aria-current={on ? "page" : undefined} title={t ? (names[t] ? `${t} · ${names[t]}` : t) : label}
                className="flex min-w-0 flex-1 items-center gap-1.5 outline-none focus-visible:underline">
                {t ? <><span className="num font-semibold">{t}</span>{names[t] && <span className="truncate text-faint">{names[t]}</span>}</>
                  : <><Icon size={13} className="shrink-0" /><span className="truncate">{label}</span></>}
              </Link>
              {tabs.length > 1 && (
                <button type="button" onClick={() => onClose(path)} aria-label={`Close ${t ?? label}`}
                  className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-faint hover:bg-white/[0.08] hover:text-ink">
                  <X size={12} />
                </button>
              )}
            </div>
          );
        })}
      </nav>
      <button type="button" aria-label="Open a new tab" aria-expanded={menu} onClick={() => setMenu((m) => !m)}
        className="mb-1 ml-1 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-muted hover:bg-white/[0.06] hover:text-ink">
        <Plus size={14} />
      </button>
      {menu && <NewTabMenu onClose={() => setMenu(false)} />}
    </div>
  );
}

function SidebarContent({ onNavigate }: { onNavigate?: () => void }) {
  const { pathname } = useLocation();
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-14 items-center justify-between px-4">
        <Logo />
      </div>
      <nav className="flex-1 space-y-4 overflow-y-auto px-2.5 py-2">
        {NAV_GROUPS.map((group) => (
          <div key={group.label}>
            {group.label && <div className="px-2.5 pb-1 text-[12px] font-medium text-faint">{group.label}</div>}
            <div className="space-y-0.5">
              {group.items.map((item) => {
                // NavLink's own match, plus sibling routes that belong to this entry (Earnings tabs).
                const sub = !!item.also?.some((p) => pathname.startsWith(p));
                return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cn(
                      "group flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13.5px] transition-colors",
                      isActive || sub
                        ? "bg-raised font-medium text-ink"
                        : "text-muted hover:bg-white/[0.04] hover:text-ink",
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <item.icon size={15} className={isActive || sub ? "text-accent" : "text-faint group-hover:text-muted"} />
                      {item.label}
                    </>
                  )}
                </NavLink>
                );
              }
              )}
            </div>
          </div>
        ))}
      </nav>
      <div className="flex items-center justify-between border-t border-line-soft px-5 py-3 text-[12px] text-faint">
        <span><kbd className="rounded border border-line px-1">Ctrl</kbd> <kbd className="rounded border border-line px-1">K</kbd> to jump</span>
        <a href="/api/docs" target="_blank" rel="noreferrer" className="hover:text-muted">API docs</a>
      </div>
    </div>
  );
}

export function Layout() {
  const [drawer, setDrawer] = useState(false);
  const [unread, setUnread] = useState(0);
  const location = useLocation();
  const navigate = useNavigate();
  const drawerRef = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = drawerRef.current;
    if (drawer && d && !d.open) d.showModal();
    if (!drawer && d?.open) d.close();
  }, [drawer]);

  useEffect(() => {
    setDrawer(false);
  }, [location.pathname]);

  const current = location.pathname + location.search;
  const activeStock = stockOf(location.pathname);
  const [tabs, setTabs] = useState<string[]>(readTabs);
  const [names, setNames] = useState<Record<string, string>>(() => { try { return JSON.parse(localStorage.getItem("fi.tabnames") ?? "{}"); } catch { return {}; } });
  const prev = useRef<string | null>(null);
  // Navigation rules: an open tab's path switches to it; {newTab} opens a tab; anything else changes the current tab.
  useEffect(() => {
    const st = location.state as { newTab?: boolean; name?: string } | null;
    setTabs((ts) => {
      if (ts.includes(current)) return ts;
      const i = prev.current ? ts.indexOf(prev.current) : -1;
      if (st?.newTab || i < 0) return [...ts, current];
      const next = [...ts]; next[i] = current; return next;
    });
    if (activeStock && st?.name) setNames((n) => ({ ...n, [activeStock]: st.name! }));
    prev.current = current;
  }, [current, location.key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { localStorage.setItem("fi.tabs2", JSON.stringify(tabs)); }, [tabs]);
  useEffect(() => { localStorage.setItem("fi.tabnames", JSON.stringify(names)); }, [names]);
  // Company pages stay mounted while their tab is open (switching re-fetches nothing); only ones visited this session.
  const mounted = useRef(new Set<string>());
  if (activeStock) mounted.current.add(activeStock);
  const shown = tabs.includes(current) ? tabs : [...tabs, current];
  const openStocks = new Set(shown.map(stockOf).filter(Boolean) as string[]);
  function closeTab(path: string) {
    const i = tabs.indexOf(path), rest = tabs.filter((x) => x !== path);
    const t = stockOf(path);
    if (t && !rest.some((x) => stockOf(x) === t)) mounted.current.delete(t);
    setTabs(rest.length ? rest : ["/"]);
    if (path === current) navigate(rest[i] ?? rest[i - 1] ?? "/");
  }

  useEffect(() => {
    let alive = true;
    function load() {
      api
        .get<{ unread: number }>("/notifications?unread_only=true")
        .then((payload) => {
          if (alive) setUnread(payload.unread);
        })
        .catch(() => undefined);
    }
    load();
    const timer = window.setInterval(load, 60_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [location.pathname]);

  return (
    <div className="min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-full focus:bg-accent focus:px-4 focus:py-2 focus:text-[13px] focus:font-semibold focus:text-black">
        Skip to content
      </a>
      {/* Polite announcements for action results; see lib/announce.ts. */}
      <div id="live-region" aria-live="polite" className="sr-only" />
      <CommandPalette commands={COMMANDS} />
      <ConfirmHost />
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-[224px] border-r border-line-soft bg-surface lg:block">
        <SidebarContent />
      </aside>

      {/* Mobile menu: native modal dialog, so Esc closes it, focus stays inside and the page behind is inert. */}
      <dialog ref={drawerRef} onClose={() => setDrawer(false)} aria-label="Navigation"
        onClick={(e) => { if (e.target === drawerRef.current) setDrawer(false); }}
        className="m-0 h-full max-h-none w-[260px] max-w-[85vw] border-r border-line bg-[#1A1C1F] p-0 text-ink shadow-2xl backdrop:bg-black/60 lg:hidden">
        <button type="button" onClick={() => setDrawer(false)} aria-label="Close navigation"
          className="absolute right-2 top-2 z-10 inline-flex h-11 w-11 items-center justify-center rounded-lg text-muted hover:bg-white/[0.06] hover:text-ink">
          <X size={18} />
        </button>
        {drawer && <SidebarContent onNavigate={() => setDrawer(false)} />}
      </dialog>

      <div className="lg:pl-[224px]">
        <header className="sticky top-0 z-30 border-b border-line-soft bg-base/90 backdrop-blur-md">
          <div className="mx-auto flex h-14 max-w-[1560px] items-center gap-3 px-4 md:px-6">
            <button
              onClick={() => setDrawer(true)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-line text-muted hover:text-ink lg:hidden"
              aria-label="Open navigation"
            >
              <Menu size={16} />
            </button>
            <div className="flex flex-1 items-center justify-end gap-2">
              <div className="hidden flex-1 sm:flex">
                <SearchBox />
              </div>
              <Link
                to="/notifications"
                className="relative inline-flex h-9 w-9 items-center justify-center rounded-lg border border-line bg-white/[0.02] text-muted transition-colors hover:text-ink"
                aria-label="Notifications"
              >
                <Bell size={15} />
                {unread > 0 && (
                  <span className="num absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full border border-base bg-neg px-1 text-[12px] font-semibold text-white">
                    {unread > 99 ? "99+" : unread}
                  </span>
                )}
              </Link>
            </div>
          </div>
          <div className="border-t border-line-soft px-4 py-2 sm:hidden">
            <SearchBox />
          </div>
          <AppTabs tabs={shown} current={current} names={names} onClose={closeTab} />
        </header>

        <main id="main" tabIndex={-1} className="mx-auto max-w-[1560px] outline-none px-4 py-6 md:px-6 lg:py-7">
          <Suspense fallback={<div className="space-y-3" aria-busy="true">{[0, 1, 2].map((i) => <div key={i} className="skeleton h-24 rounded-lg" />)}</div>}>
            {!activeStock && <Outlet />}
            {[...openStocks].filter((t) => mounted.current.has(t)).map((t) => (
              <div key={t} hidden={t !== activeStock}><Stock ticker={t} active={t === activeStock} /></div>
            ))}
          </Suspense>
        </main>

        <footer className="mx-auto max-w-[1560px] px-4 pb-8 pt-2 md:px-6">
          <p className="border-t border-line-soft pt-4 text-[12px] leading-relaxed text-faint">
            Personal research tooling, not investment advice. Article coverage depends on what publishers and the connected data plans allow.
          </p>
        </footer>
      </div>
    </div>
  );
}
