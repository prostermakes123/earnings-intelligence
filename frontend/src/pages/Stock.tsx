import { Link } from "react-router-dom";
import { Calculator, FileText, Sparkles } from "lucide-react";
import { useApi } from "../lib/hooks";
import { useLivePrice } from "../lib/live";
import { Card, Change, DataTable, ErrorBox, compact, num, pts, tone, type Column } from "../components/fi";
import { Detail } from "./Watchlists";

interface Quote { name: string; price: number | null; previous_close: number | null; change: number | null; change_pct: number | null; currency: string; as_of: string; source: string }
interface Profile { name?: string; exchange?: string; finnhubIndustry?: string; logo?: string; weburl?: string; ipo?: string }
interface QuoteDetail { quote: Quote; profile: Profile | null; metrics: Record<string, number | null> | null; fundamentals_error?: string }
interface Quarter { period: string; eps_actual: number | null; eps_estimate: number | null; eps_surprise_pct: number | null; eps_qoq_change_pct: number | null }

const STATS: [label: string, key: string, fmt: (v: number | null) => string][] = [
  ["Market cap", "market_cap", (v) => compact(v, "$")], ["P/E", "pe", (v) => num(v, 1)], ["Forward P/E", "forward_pe", (v) => num(v, 1)],
  ["P/S", "ps", (v) => num(v, 1)], ["EPS (TTM)", "eps_ttm", (v) => num(v, 2)], ["Revenue growth", "revenue_growth", (v) => pts(v, 1, true)],
  ["Operating margin", "operating_margin", (v) => pts(v)], ["Net margin", "net_margin", (v) => pts(v)], ["Dividend yield", "dividend_yield", (v) => pts(v, 2)],
  ["Beta", "beta", (v) => num(v, 2)], ["52-week high", "high_52w", (v) => num(v, 2)], ["52-week low", "low_52w", (v) => num(v, 2)],
];

const EPS_COLUMNS: Column<Quarter>[] = [
  { key: "period", label: "Quarter ending", render: (q) => q.period },
  { key: "actual", label: "EPS", align: "right", render: (q) => num(q.eps_actual) },
  { key: "estimate", label: "Estimate", align: "right", render: (q) => num(q.eps_estimate) },
  { key: "surprise", label: "Surprise", align: "right", render: (q) => <span className={tone(q.eps_surprise_pct)}>{pts(q.eps_surprise_pct, 1, true)}</span> },
];

/** Any US-listed ticker: live quote, fundamentals, chart, news and recent EPS. Rendered by Layout's company tabs, kept mounted while open. */
export default function Stock({ ticker, active = true }: { ticker: string; active?: boolean }) {
  const d = useApi<QuoteDetail>(`/markets/quote/${encodeURIComponent(ticker)}`);
  const eps = useApi<{ quarters: Quarter[]; note: string }>(`/earnings/history/${encodeURIComponent(ticker)}`);
  const q = d.data?.quote, p = d.data?.profile, m = d.data?.metrics;
  const live = useLivePrice(ticker, active);
  // A trade newer than the quote wins; change is measured from the previous close, like the quote's own change.
  const fresh = live && q && live.time > Date.parse(q.as_of) ? live : null;
  const price = fresh?.price ?? q?.price ?? null;
  const change = fresh && q?.previous_close ? fresh.price - q.previous_close : q?.change ?? null;
  const changePct = fresh && q?.previous_close ? fresh.price / q.previous_close - 1 : q?.change_pct ?? null;
  if (d.error) return <ErrorBox message={`Couldn't load ${ticker}: ${d.error}`} />;
  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex items-center gap-3">
          {p?.logo && <img src={p.logo} alt="" className="h-10 w-10 rounded-lg bg-white object-contain p-1" />}
          <div>
            <h1 className="font-display text-[28px] leading-tight text-ink">{p?.name ?? q?.name ?? ticker}</h1>
            <p className="text-[13px] text-muted"><span className="num font-semibold text-ink">{ticker}</span>{p?.exchange && ` · ${p.exchange}`}{p?.finnhubIndustry && ` · ${p.finnhubIndustry}`}</p>
          </div>
        </div>
        {q ? (
          <div className="text-right">
            <div className="num text-[28px] font-semibold text-ink">{num(price)} <span className="text-[13px] font-normal text-muted">{q.currency}</span></div>
            <div className="text-[13px]"><Change value={changePct} /> <span className={tone(change)}>({change != null && change > 0 ? "+" : ""}{num(change)})</span>
              {fresh ? (
                <span className="ml-2 inline-flex items-center gap-1.5 text-muted" title="Latest trade from Finnhub's real-time feed">
                  <span className="h-1.5 w-1.5 rounded-full bg-accent" aria-hidden />Live · {new Date(fresh.time).toLocaleTimeString()}</span>
              ) : Date.now() - Date.parse(q.as_of) > 30 * 60_000 ? (
                <span className="ml-2 text-faint" title={`${q.source}. Overnight (24-hour market) trades aren't in this data, so a broker's overnight price can differ.`}>
                  Market closed · last regular-session price, {new Date(q.as_of).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</span>
              ) : <span className="ml-2 text-faint" title={q.source}>as of {new Date(q.as_of).toLocaleString()}</span>}</div>
          </div>
        ) : <div className="skeleton h-14 w-48 rounded" />}
      </header>
      <nav aria-label={`More on ${ticker}`} className="flex flex-wrap gap-2">
        {([[`/valuation?ticker=${ticker}`, Calculator, "DCF valuation"], [`/sec?ticker=${ticker}`, FileText, "SEC filings"],
          [`/future?ticker=${ticker}`, Sparkles, "AI earnings preview"]] as const).map(([to, Icon, label]) => (
          <Link key={to} to={to} className="inline-flex items-center gap-1.5 rounded-full border border-line px-3 py-1.5 text-[12.5px] font-medium text-muted transition-colors hover:border-faint hover:text-ink">
            <Icon size={13} /> {label}</Link>
        ))}
      </nav>
      <Card title="Key figures" subtitle="Finnhub fundamentals; percentages are trailing twelve months">
        {d.data?.fundamentals_error ? <ErrorBox message={d.data.fundamentals_error} /> : !m ? <div className="skeleton h-20 rounded" /> : (
          <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3 lg:grid-cols-6">
            {STATS.map(([label, key, fmt]) => <div key={key}><dt className="text-[12px] text-muted">{label}</dt><dd className="num text-[14px] font-medium text-ink">{fmt(m[key] ?? null)}</dd></div>)}
          </dl>
        )}
      </Card>
      <Detail ticker={ticker} live={fresh} />
      <Card title="Recent earnings" subtitle={eps.data?.note ?? "EPS vs analyst estimates (Finnhub)"} bodyClass="p-0">
        {eps.error ? <div className="p-4"><ErrorBox message={eps.error} /></div> : !eps.data ? <div className="skeleton m-4 h-24 rounded" /> :
          <DataTable rows={eps.data.quarters} columns={EPS_COLUMNS} rowKey={(r) => r.period} empty="No reported quarters from Finnhub." />}
      </Card>
    </div>
  );
}
