# Product requirements: Finance Intelligence

**Product:** a personal financial research terminal for one investor, running locally.

**Principles:**
- Real data only. When data is missing, say so; never fill the gap with placeholders.
- Every AI statement is labelled by kind and traceable to sources.
- Methods and assumptions are visible next to every number.

## Users and goals

A self-directed investor who wants one place to:
- follow markets and earnings;
- research companies, filings and the economy;
- track portfolios and personal finances;
- test ideas quantitatively.

## Functional requirements and status

| # | Module | Requirements | Status |
|---|---|---|---|
| 1 | Unified dashboard | Customizable widgets (reorder, hide), saved per browser | Done |
| 2 | Earnings Intelligence | Configurable cap floors (default above $200B reported / $300B upcoming); EPS and revenue surprise %; historical quarters; price reaction; 10-section AI report; searchable history; multi-company comparison; media sentiment separate from beat/miss | Done |
| 3 | Screener and watchlists | Filters on valuation, growth, margins, returns, leverage, dividend yield, 52-week performance, volume; presets; multiple watchlists with chosen columns | Done (fixed large-cap universe plus user tickers) |
| 4 | Portfolio | Multiple portfolios; buy, sell, dividend, split, deposit and withdrawal; CSV import; average-cost basis; TWR and MWR; sector, asset and concentration; correlation; S&P 500, Nasdaq or custom benchmarks | Done |
| 5 | AI research assistant | Retrieval-based answers; sections labelled verified data, third-party reporting, AI interpretation or hypothetical; citations; saved sessions | Done |
| 6 | News | Categories (general, company, technology, financials, consumer/retail, energy, healthcare, Fed, macro, earnings); search; ticker filter; deduplication; AI explanation and digest; publication time kept distinct from event time | Done |
| 7 | SEC filings | 10-K, 10-Q, 8-K, DEF 14A and Form 4 listing; full-text search; section extraction; risk-factor comparison with the previous filing; 9-section AI summary; XBRL financials | Done |
| 8 | Valuation | DCF with editable, sourced inputs; sensitivity grid; bear/base/bull scenarios; validation; saved models; comparable companies | Done |
| 9 | Personal finance | Income and expenses with CSV import; budgets; recurring items; goals; net worth with history | Done |
| 10 | Quant Lab | Buy-and-hold, MA crossover, momentum and mean-reversion backtests with costs, slippage, next-close execution and out-of-sample reporting; Sharpe, Sortino, drawdown and more; CAPM; Fama-French; regression; Black-Scholes and Greeks; Monte Carlo; correlation; optimization | Done |
| 11 | Macro | FRED indicators, yield curve, release calendar (with key), AI macro analyst | Done |
| 12 | Alerts and briefings | In-app alerts with optional email; manual and scheduled daily briefings | Done |

## Non-functional requirements

- **Security:** API keys only in `backend/.env` (ignored by Git), never sent to the browser or written to logs. No brokerage credentials.
- **Privacy:** personal finance data stays in the local database and is not sent to AI models.
- **Precision:** money is stored as decimals.
- **API economy:** shared cache with TTLs, per-host throttling, stale fallback.
- **Correctness:** financial formulas are unit-tested with hand-computed expected values.
- **Platform:** Windows CMD instructions for setup and running.

## Out of scope

- Brokerage connections.
- Real-time streaming quotes.
- Trading.
- Multi-user accounts.
- Investment advice.
