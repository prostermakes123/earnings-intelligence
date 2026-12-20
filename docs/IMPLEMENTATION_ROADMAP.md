# Implementation roadmap

## Phase 0: foundation (done)

- Provider abstraction with caching, throttling and stale fallback (`providers.py`).
- Alembic migrations with a baseline; `Numeric` money columns.
- New theme and sidebar structure; shared UI components (`components/fi.tsx`).
- Checkpoint tag `pre-finance-intelligence` marks the last Earnings-Intelligence-only version.

## Phase 1: markets and earnings (done)

- Overview dashboard with customizable widgets.
- Market overview: indices, Treasury yields, sector ETFs, charts.
- Earnings: configurable cap floors, surprise %, historical quarters, price reaction, AI 10-section report, searchable history, comparison.
- Screener with presets; multiple watchlists with a column chooser.
- News: categories, search, ticker filter, AI explanation and digest.

## Phase 2: investments (done)

- Portfolio ledger, CSV import, holdings, TWR and MWR, benchmarks, allocation, concentration, correlation.
- DCF with sensitivity, scenarios, validation and saved models; comparable companies.

## Phase 3: research (done)

- AI research assistant with retrieval, labelled sections, citations and sessions.
- SEC filings: listing, full-text search, section extraction, risk-factor comparison, AI summaries, XBRL financials.
- Quant Lab: backtests, factor models, options, Monte Carlo, correlation, optimization.
- Macro: FRED indicators, yield curve, calendar, AI macro analyst.

## Phase 4: personal finance and automation (done)

- Budget: cash flows, CSV import, categories, recurring items, goals.
- Net worth: balances, linked portfolio value, history.
- Alerts (in-app; email when SMTP is configured) and daily briefings (manual and scheduled).

## Phase 5: autonomous paper trading (done)

- Simulated $100,000 account, six strategies, AI veto review, deterministic risk engine, simulated fills with spread, slippage and partial fills.
- Positions, orders, permanent trade and decision history (CSV), performance with benchmarks, activity log, controls and settings.
- Historical walk-forward evaluation with an in-sample / out-of-sample split.

## Next

| Item | Why | Notes |
|---|---|---|
| Endpoint tests with FastAPI `TestClient` and mocked providers | Formulas are unit-tested; HTTP routes are only smoke-tested against live providers | Mock `providers.market` and others |
| Full-market screener universe | Current universe is ~110 large caps plus user tickers | Needs a paid bulk-fundamentals feed |
| Longer earnings history | Finnhub free tier returns 4 quarters, so YoY often shows "—" | SEC XBRL quarterly facts could fill this |
| Tax-lot accounting (FIFO, specific ID) | Average cost is the only method | Ledger structure supports adding lots |
| Point-in-time constituents for backtests | Removes survivorship bias | Needs historical index membership data |
| Code-splitting the frontend | The main bundle is about 600 kB | Lazy-load pages with `React.lazy` |
| Extend the paper-trading NYSE calendar | Holidays are hardcoded for 2026–2027; later years are treated as closed | `CALENDAR_YEARS`, `HOLIDAYS`, `EARLY_CLOSES` in `paper_trading/market_scanner.py` |
| Intraday bars for paper trading | Signals use daily bars plus the live price | Needs an intraday data source |
| Scheduled email briefings | Briefings are in-app only | Reuse the SMTP alert sender |
