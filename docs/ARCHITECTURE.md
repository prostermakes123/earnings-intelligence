# Architecture

```
React (Vite, Tailwind v4, Recharts)  --/api-->  FastAPI routers  -->  finance/ (pure calculations)
         localhost:5173 (dev proxy)                    |                   providers.py (external data + cache)
                                                       |                   ai.py (Gemini, retrieval, labelling)
                                                       v
                                         SQLAlchemy 2 + Alembic  -->  SQLite (data/earnings.db) or PostgreSQL
                                                       ^
                                     automation loop (alerts, scheduled briefing, screener refresh)
```

## Backend (`backend/app`)

| Module | Responsibility |
|---|---|
| `main.py` | App setup, router registration, startup (database init, earnings auto-refresh, automation loop) |
| `config.py`, `db.py` | Settings, engine and sessions. `init_db` creates tables, then stamps or upgrades Alembic to head |
| `providers.py` | Provider abstraction, per-host throttling, retry, `data_cache` with TTL and stale fallback, ticker validation |
| `fin_models.py` | Tables for markets, investments, personal finance, alerts, briefings and research sessions |
| `finance/portfolio.py` | Transaction ledger, average-cost basis, holdings, valuation series, time- and money-weighted returns |
| `finance/valuation.py` | Input validation, DCF, sensitivity grid, scenarios, comparable-company multiples |
| `finance/quant.py` | Performance metrics, strategy signals, backtester, OLS, CAPM, Black-Scholes, GBM Monte Carlo, correlation, optimizer |
| `ai.py` | Retrieval for the research assistant (quotes, fundamentals, earnings, filings, news, macro, portfolio, screener), prompt rules, answer validation |
| `routers/news.py` | Earnings Intelligence: mega-cap earnings dashboard, future earnings, historical archive, price reaction |
| `routers/markets.py` | Market overview, charts, screener, watchlists, earnings history and comparison |
| `routers/portfolio.py` | Portfolios, transactions, CSV import, snapshot, performance vs benchmarks |
| `routers/valuation.py` | DCF defaults from SEC data, DCF runs, saved models, comparables |
| `routers/research.py` | News feed and AI explanations, SEC filings and analysis, research assistant sessions |
| `routers/quant.py` | Quant Lab endpoints |
| `routers/macro.py` | FRED indicators, yield curve, release calendar, AI macro analyst |
| `routers/personal.py` | Budgets, cash flows, recurring items, goals, net worth |
| `routers/automation.py` | Alert rules and evaluation, briefings, AI earnings report, background loop |

The earlier transcript-analysis tools (`routers/` for companies, transcripts, sentiment, backtesting, predictor, model evaluation) are unchanged and reachable from the Quant Lab.

### Design rules

- Financial formulas live in `finance/` as pure functions with unit tests (`tests/test_finance.py`). Routers only fetch data and call them.
- Money and quantities are stored as `Numeric` (Decimal) columns. The ledger computes in `Decimal`; statistics use NumPy floats.
- Holdings are always derived from the transaction ledger, never stored, so they cannot drift from the transactions.
- Every provider failure surfaces as a `ProviderError` and becomes a 502 or 503 with a readable message, or a stale cached value.
- AI output is validated: a section labelled "verified data" without a cited verified source is relabelled as AI interpretation.

### Background work

`automation.automation_loop()` runs inside the API process:

1. Every `ECI_ALERT_INTERVAL_MINUTES`, it evaluates active alert rules and writes Notifications (and email if SMTP is configured).
2. Once a day after `ECI_BRIEFING_HOUR_UTC`, it generates the scheduled briefing.
3. It refreshes screener fundamentals in a background thread.

`paper_trading.scheduler.agent_loop()` also runs in the API process. It ticks every 15 seconds and runs a paper-trading cycle every `scan_interval_minutes` (and a lighter monitoring pass every minute) while the agent is RUNNING or PAUSED. A process-wide lock prevents overlapping cycles. See [PAPER_TRADING.md](PAPER_TRADING.md).

The earnings dashboard has its own twice-daily refresh (`ECI_AUTO_REFRESH_HOURS_UTC`). Set `ECI_AUTOMATION=0` to disable the loop.

## Frontend (`frontend/src`)

| Path | Purpose |
|---|---|
| `App.tsx` | Routes. Old URLs (`/dashboard`, `/watchlist`) redirect to their new pages |
| `components/Layout.tsx` | Sidebar groups: Workspace, Markets, Investments, Research, Autonomous trading, Personal finance, System |
| `components/fi.tsx` | Shared formatting, cards, data table (sort, search, column chooser), charts, AI answer rendering with provenance badges |
| `components/EarningsExtras.tsx` | Earnings tabs and the AI earnings report panel |
| `pages/*` | One file per page |

Theme tokens are in `src/index.css` (`@theme`): navy surfaces, teal accent, no gradients.

## Migrations

Alembic lives in `backend/migrations`. `0001_baseline` is the schema as of Finance Intelligence 2.0; `0002_paper_trading` adds the 11 `paper_*` tables. For a schema change:

```cmd
cd backend
.venv\Scripts\alembic revision --autogenerate -m "describe change"
.venv\Scripts\alembic upgrade head
```
