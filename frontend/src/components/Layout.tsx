import { Suspense, useEffect, useRef, useState } from "react";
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
  Search,
  Settings as SettingsIcon,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import { useDebounced } from "../lib/hooks";
import type { CompanyRow } from "../lib/types";
import { cn } from "../lib/format";
import { CommandPalette, type Command } from "./CommandPalette";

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

function SearchBox({ onNavigate }: { onNavigate?: () => void }) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [results, setResults] = useState<CompanyRow[]>([]);
  const [loading, setLoading] = useState(false);
  const debounced = useDebounced(query, 200);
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
    if (!debounced.trim()) {
      setResults([]);
      return;
    }
    setLoading(true);
    api
      .get<{ companies: CompanyRow[] }>(`/companies?q=${encodeURIComponent(debounced.trim())}`)
      .then((payload) => {
        if (alive) setResults(payload.companies.slice(0, 6));
      })
      .catch(() => {
        if (alive) setResults([]);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [debounced]);

  useEffect(() => {
    function onClick(event: MouseEvent) {
      if (boxRef.current && !boxRef.current.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    navigate(`/companies?q=${encodeURIComponent(query.trim())}`);
    setOpen(false);
    onNavigate?.();
  }

  return (
    <div ref={boxRef} className="relative w-full max-w-md">
      <form onSubmit={submit}>
        <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-faint" />
        <input
          ref={inputRef}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          placeholder="Search a ticker or company"
          aria-label="Search companies"
          className="h-9 w-full rounded-lg border border-line bg-surface/80 pr-14 text-[12.5px] text-ink placeholder:text-faint focus-ring transition-colors"
          style={{ paddingLeft: 34 }}
        />
        <kbd className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 rounded border border-line bg-white/[0.03] px-1.5 py-0.5 text-[12px] text-faint">
          /
        </kbd>
      </form>
      {open && query.trim() && (
        <div className="absolute left-0 right-0 top-11 z-50 overflow-hidden rounded-lg border border-line bg-[#1A1C1F] shadow-2xl">
          {loading && <div className="px-3 py-3 text-[12px] text-muted">Searching…</div>}
          {!loading && results.length === 0 && (
            <div className="px-3 py-3 text-[12px] text-muted">No tracked company matches “{query.trim()}”.</div>
          )}
          {results.map((row) => (
            <button
              key={row.ticker}
              onClick={() => {
                navigate(`/companies/${row.ticker}`);
                setOpen(false);
                setQuery("");
                onNavigate?.();
              }}
              className="flex w-full items-center justify-between gap-3 border-b border-line-soft px-3 py-2 text-left last:border-0 hover:bg-white/[0.04]"
            >
              <span className="flex items-center gap-2.5">
                <span className="num rounded bg-white/[0.05] px-1.5 py-0.5 text-[12px] font-semibold text-ink">
                  {row.ticker}
                </span>
                <span className="truncate text-[12px] text-muted">{row.company}</span>
              </span>
              <span className={cn("num text-[12px]", row.score === null ? "text-faint" : row.score > 0 ? "text-pos" : row.score < 0 ? "text-neg" : "text-neu")}>
                {row.score === null ? "—" : `${row.score > 0 ? "+" : ""}${row.score.toFixed(2)}`}
              </span>
            </button>
          ))}
        </div>
      )}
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

  useEffect(() => {
    setDrawer(false);
  }, [location.pathname]);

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
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-[224px] border-r border-line-soft bg-surface lg:block">
        <SidebarContent />
      </aside>

      {drawer && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setDrawer(false)} />
          <aside className="absolute inset-y-0 left-0 w-[250px] border-r border-line bg-[#1A1C1F] shadow-2xl">
            <button
              onClick={() => setDrawer(false)}
              className="absolute right-3 top-4 z-10 text-muted hover:text-ink"
              aria-label="Close navigation"
            >
              <X size={17} />
            </button>
            <SidebarContent onNavigate={() => setDrawer(false)} />
          </aside>
        </div>
      )}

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
        </header>

        <main id="main" tabIndex={-1} className="mx-auto max-w-[1560px] outline-none px-4 py-6 md:px-6 lg:py-7">
          <Suspense fallback={<div className="space-y-3" aria-busy="true">{[0, 1, 2].map((i) => <div key={i} className="skeleton h-24 rounded-lg" />)}</div>}>
            <Outlet />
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
