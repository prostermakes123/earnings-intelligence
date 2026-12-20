import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Archive,
  Bell,
  BellRing,
  BookOpenText,
  Bot,
  BotMessageSquare,
  Briefcase,
  Calculator,
  CalendarClock,
  ChevronsUpDown,
  FileText,
  FlaskConical,
  History,
  Globe2,
  Landmark,
  LayoutDashboard,
  LineChart,
  ListChecks,
  Menu,
  Newspaper,
  PiggyBank,
  ScrollText,
  Search,
  Settings as SettingsIcon,
  SlidersHorizontal,
  Wallet,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import { useDebounced } from "../lib/hooks";
import type { CompanyRow } from "../lib/types";
import { cn } from "../lib/format";

const NAV_GROUPS: { label: string; items: { to: string; label: string; icon: typeof LayoutDashboard; end?: boolean }[] }[] = [
  { label: "Workspace", items: [{ to: "/", label: "Overview", icon: LayoutDashboard, end: true }] },
  {
    label: "Markets",
    items: [
      { to: "/markets", label: "Market Overview", icon: Globe2 },
      { to: "/screener", label: "Stock Screener", icon: SlidersHorizontal },
      { to: "/watchlists", label: "Watchlists", icon: ListChecks },
      { to: "/earnings", label: "Earnings Intelligence", icon: CalendarClock },
      { to: "/news", label: "Financial News", icon: Newspaper },
      { to: "/macro", label: "Macroeconomic Intelligence", icon: Landmark },
    ],
  },
  {
    label: "Investments",
    items: [
      { to: "/portfolio", label: "Portfolio", icon: Briefcase },
      { to: "/valuation", label: "Valuation Models", icon: Calculator },
    ],
  },
  {
    label: "Research",
    items: [
      { to: "/assistant", label: "AI Research Assistant", icon: Bot },
      { to: "/sec", label: "SEC Filings", icon: FileText },
      { to: "/quant", label: "Quantitative Research Lab", icon: FlaskConical },
    ],
  },
  {
    label: "Autonomous Trading",
    items: [
      { to: "/paper", label: "AI Paper Trading Agent", icon: BotMessageSquare, end: true },
      { to: "/paper/history", label: "Trade History", icon: History },
      { to: "/paper/performance", label: "Strategy Performance", icon: LineChart },
      { to: "/paper/activity", label: "Agent Activity Log", icon: ScrollText },
    ],
  },
  {
    label: "Personal Finance",
    items: [
      { to: "/budget", label: "Budgeting", icon: PiggyBank },
      { to: "/networth", label: "Net Worth", icon: Wallet },
    ],
  },
  {
    label: "System",
    items: [
      { to: "/alerts", label: "Alerts", icon: BellRing },
      { to: "/briefings", label: "Daily Briefings", icon: BookOpenText },
      { to: "/historical", label: "Historical Data", icon: Archive },
      { to: "/settings", label: "Settings", icon: SettingsIcon },
    ],
  },
];

function Logo() {
  return (
    <Link to="/" className="flex items-center gap-2.5">
      <span className="relative flex h-8 w-8 items-center justify-center rounded-lg border border-accent/30 bg-accent/10">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden>
          <path d="M3 16.5 8 11l4 3.2L21 5" stroke="#14B8A6" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" />
          <path d="M3 20h18" stroke="#23324A" strokeWidth="1.4" strokeLinecap="round" />
        </svg>
      </span>
      <span className="leading-none">
        <span className="block text-[13.5px] font-semibold tracking-tight text-ink">Finance Intelligence</span>
        <span className="mt-0.5 block text-[9px] font-medium uppercase tracking-[0.22em] text-accent/80">Research terminal</span>
      </span>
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
          placeholder="Search ticker or company…"
          aria-label="Search companies"
          className="h-9 w-full rounded-lg border border-line bg-surface/80 pr-14 text-[12.5px] text-ink placeholder:text-faint focus-ring transition-colors"
          style={{ paddingLeft: 34 }}
        />
        <kbd className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 rounded border border-line bg-white/[0.03] px-1.5 py-0.5 text-[10px] text-faint">
          /
        </kbd>
      </form>
      {open && query.trim() && (
        <div className="absolute left-0 right-0 top-11 z-50 overflow-hidden rounded-lg border border-line bg-[#0F1A2B] shadow-2xl">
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
                <span className="num rounded bg-white/[0.05] px-1.5 py-0.5 text-[11px] font-semibold text-ink">
                  {row.ticker}
                </span>
                <span className="truncate text-[12px] text-muted">{row.company}</span>
              </span>
              <span className={cn("num text-[11.5px]", row.score === null ? "text-faint" : row.score > 0 ? "text-pos" : row.score < 0 ? "text-neg" : "text-neu")}>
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
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-14 items-center justify-between px-4">
        <Logo />
      </div>
      <nav className="flex-1 space-y-5 overflow-y-auto px-2.5 py-3">
        {NAV_GROUPS.map((group) => (
          <div key={group.label}>
            <div className="px-2.5 pb-1.5 text-[9.5px] font-semibold uppercase tracking-[0.18em] text-faint">
              {group.label}
            </div>
            <div className="space-y-0.5">
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cn(
                      "group flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12.5px] font-medium transition-colors",
                      isActive
                        ? "bg-accent/[0.09] text-ink shadow-[inset_2px_0_0_0_#14B8A6]"
                        : "text-muted hover:bg-white/[0.035] hover:text-ink",
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <item.icon size={15} className={isActive ? "text-accent" : "text-faint group-hover:text-muted"} />
                      {item.label}
                    </>
                  )}
                </NavLink>
              ))}
            </div>
          </div>
        ))}
      </nav>
      <div className="border-t border-line-soft p-3">
        <div className="rounded-lg border border-line bg-base/50 p-2.5">
          <div className="flex items-center gap-1.5 text-[10px] font-medium uppercase tracking-[0.12em] text-faint">
            <span className="h-1.5 w-1.5 rounded-full bg-accent" />
            Research mode
          </div>
          <p className="mt-1.5 text-[10.5px] leading-relaxed text-muted">
            AI analysis summarizes post-earnings reporting. Verify source articles before drawing conclusions.
          </p>
        </div>
        <div className="mt-2.5 flex items-center justify-between px-1 text-[10px] text-faint">
          <span>ECI v1.0</span>
          <a href="/api/docs" target="_blank" rel="noreferrer" className="hover:text-muted">
            API docs
          </a>
        </div>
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
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-[232px] border-r border-line bg-surface/60 backdrop-blur lg:block">
        <SidebarContent />
      </aside>

      {drawer && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setDrawer(false)} />
          <aside className="absolute inset-y-0 left-0 w-[250px] border-r border-line bg-[#0D1626] shadow-2xl">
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

      <div className="lg:pl-[232px]">
        <header className="sticky top-0 z-30 border-b border-line bg-base/85 backdrop-blur-md">
          <div className="mx-auto flex h-14 max-w-[1560px] items-center gap-3 px-4 md:px-6">
            <button
              onClick={() => setDrawer(true)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-line text-muted hover:text-ink lg:hidden"
              aria-label="Open navigation"
            >
              <Menu size={16} />
            </button>
            <div className="hidden items-center gap-2 text-[11.5px] text-faint md:flex">
              <span className="flex items-center gap-1.5 rounded-md border border-line bg-white/[0.02] px-2 py-1">
                <span className="h-1.5 w-1.5 rounded-full bg-pos" />
                Live database
              </span>
              <ChevronsUpDown size={12} className="rotate-90" />
              <span className="text-muted">Personal financial research terminal</span>
            </div>
            <div className="ml-auto flex flex-1 items-center justify-end gap-2">
              <div className="hidden flex-1 justify-end sm:flex">
                <SearchBox />
              </div>
              <Link
                to="/notifications"
                className="relative inline-flex h-9 w-9 items-center justify-center rounded-lg border border-line bg-white/[0.02] text-muted transition-colors hover:text-ink"
                aria-label="Notifications"
              >
                <Bell size={15} />
                {unread > 0 && (
                  <span className="num absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full border border-base bg-neg px-1 text-[9.5px] font-semibold text-white">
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

        <main className="mx-auto max-w-[1560px] px-4 py-6 md:px-6 lg:py-7">
          <Outlet />
        </main>

        <footer className="mx-auto max-w-[1560px] px-4 pb-8 pt-2 md:px-6">
          <div className="flex flex-col gap-1 border-t border-line-soft pt-4 text-[10.5px] leading-relaxed text-faint md:flex-row md:items-center md:justify-between">
            <span>
              Finance Intelligence · personal research tooling, not investment advice.
            </span>
            <span>Article coverage is limited by publisher access and connected data-provider plans.</span>
          </div>
        </footer>
      </div>
    </div>
  );
}
