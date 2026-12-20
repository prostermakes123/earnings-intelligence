# Finance Intelligence

A personal financial research terminal. It started as Earnings Intelligence (post-earnings news sentiment for mega-cap companies) and now covers markets, screening, portfolios, valuation, SEC filings, quant research, macro data, personal finance, alerts and daily briefings.

It runs locally: a FastAPI backend with a SQLite database, and a React frontend.

## Modules

| Area | Pages | What it does |
|---|---|---|
| Workspace | Overview | Customizable dashboard widgets: markets, portfolio, earnings, news, macro, personal finance |
| Markets | Markets, Screener, Watchlists, Earnings, News, Macro | Indices, yields and sectors. Fundamental screener. Multiple watchlists. Earnings sentiment dashboard (future, historical, compare, AI report). Categorized news. FRED indicators and the yield curve |
| Investments | Portfolio, Valuation | Transaction ledger with CSV import, average-cost basis, TWR/MWR, benchmarks, allocation, correlation. DCF with sensitivity and scenarios. Comparable companies |
| Research | AI Assistant, SEC Filings, Quant Lab | Retrieval-based Q&A with labelled sections and citations. EDGAR filings with section extraction and AI summaries. Backtests, CAPM, Fama-French, Black-Scholes, Monte Carlo, regression, optimization |
| Autonomous trading | AI Paper Trading Agent, Trade History, Strategy Performance, Activity Log | Simulated $100,000 account traded by rule-based strategies with an AI veto and hard risk limits. No real orders, ever. See [docs/PAPER_TRADING.md](docs/PAPER_TRADING.md) |
| Personal finance | Budget, Net Worth | Income and expenses (CSV import), budgets, recurring items, goals. Assets and liabilities, including portfolio value |
| System | Alerts, Briefings, Historical, Settings | Price, earnings, news, valuation, portfolio and economic alerts. Daily briefings (manual or scheduled). Earnings archive. Configuration |

## Setup (Windows CMD)

Requirements: Python 3.11 or later, and Node.js 20 or later.

```cmd
cd C:\Users\%USERNAME%\Downloads\earnings-intelligence\backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
notepad .env
```

Fill in `FINNHUB_API_KEY` and `GEMINI_API_KEY` in `.env`. The other keys are optional (see [docs/DATA_PROVIDERS.md](docs/DATA_PROVIDERS.md)).

```cmd
cd ..\frontend
npm.cmd install
```

## Run (two CMD windows)

Backend (http://127.0.0.1:8000, API docs at http://127.0.0.1:8000/api/docs):

```cmd
cd C:\Users\%USERNAME%\Downloads\earnings-intelligence\backend
.venv\Scripts\python.exe run.py
```

Frontend (http://localhost:5173):

```cmd
cd C:\Users\%USERNAME%\Downloads\earnings-intelligence\frontend
npm.cmd run dev
```

The database is created and migrated automatically on first start.

## Tests

```cmd
cd C:\Users\%USERNAME%\Downloads\earnings-intelligence\backend
.venv\Scripts\python.exe -m pytest -q
```

```cmd
cd C:\Users\%USERNAME%\Downloads\earnings-intelligence\frontend
npx.cmd tsc -b
npm.cmd run build
```

## Data integrity rules

- No fake or demo data is shown as real. When a provider has no data, the page says so.
- Headline-only analysis is labelled as such and never presented as full-text analysis.
- Media sentiment is kept separate from beat/miss results.
- AI output is labelled: verified data, third-party reporting, AI interpretation, or hypothetical.
- Money is stored as fixed-precision decimals.

## Security

- API keys live only in `backend/.env`, which Git ignores. Never commit it.
- Keys are never sent to the frontend. Finnhub keys travel in a request header, not the URL, and HTTP client URL logging is silenced.
- No brokerage or bank credentials are stored. Portfolio and personal-finance data are entered manually and stay in the local database.

## Documentation

- [Product requirements](docs/PRODUCT_REQUIREMENTS.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Database schema](docs/DATABASE_SCHEMA.md)
- [API documentation](docs/API_DOCUMENTATION.md)
- [Data providers](docs/DATA_PROVIDERS.md)
- [AI paper trading agent](docs/PAPER_TRADING.md)
- [Implementation roadmap](docs/IMPLEMENTATION_ROADMAP.md)
- [Sentiment methodology](docs/methodology.md)

Not investment advice.
