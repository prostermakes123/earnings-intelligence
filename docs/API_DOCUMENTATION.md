# API documentation

Base URL: `http://127.0.0.1:8000/api`. Interactive documentation (Swagger UI) is at `http://127.0.0.1:8000/api/docs` while the backend runs.

## Conventions

- JSON in and out. CSV imports use `multipart/form-data` with a `file` field.
- Errors return `{"detail": "readable message"}`:
  - `422`: invalid input (for example, selling more shares than held).
  - `404`: not found.
  - `502`: provider failure.
  - `503`: a required key is not configured.
- Tickers are validated (letters, digits, `.`, `-`, `=`, optionally starting with `^`; at most 12 characters).
- AI endpoints can take 10–60 seconds.

## Examples (Windows CMD, curl)

```cmd
curl http://127.0.0.1:8000/api/markets/quote/MSFT
curl -X POST http://127.0.0.1:8000/api/portfolios -H "Content-Type: application/json" -d "{\"name\": \"Main\"}"
curl -X POST http://127.0.0.1:8000/api/portfolios/1/import -F "file=@transactions.csv"
curl -X POST http://127.0.0.1:8000/api/quant/black-scholes -H "Content-Type: application/json" -d "{\"spot\":100,\"strike\":100,\"days\":365,\"rate\":0.05,\"volatility\":0.2}"
```

## CSV formats

| Import | Columns |
|---|---|
| Portfolio transactions | `date` (YYYY-MM-DD), `type` (buy, sell, dividend, split, deposit, withdrawal), `ticker`, `quantity` (split: new shares per old share), `price`, `amount` (cash kinds), `fees`, `note`. Rows are validated together; nothing is saved if any row fails |
| Budget cash flows | `date`, `amount`, `description`, `category`, optional `type` (income or expense; without it, negative amounts are expenses). Re-importing the same file skips rows already imported |

## Endpoint reference (generated from the OpenAPI schema)

159 operations.


### alerts and briefings

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/alerts` | — | List Alerts |
| POST | `/api/alerts` | — | Create Alert |
| POST | `/api/alerts/check` | — | Check Now |
| DELETE | `/api/alerts/{rid}` | — | Delete Alert |
| PUT | `/api/alerts/{rid}` | — | Update Alert |
| GET | `/api/briefings` | — | List Briefings |
| POST | `/api/briefings/generate` | with_ai | Generate |
| GET | `/api/briefings/latest` | — | Latest Briefing |
| GET | `/api/briefings/{bid}` | — | Get Briefing |
| POST | `/api/earnings/report` | — | Earnings Report |

### backtesting

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/backtest/results` | — | Backtest Results |
| POST | `/api/backtest/run` | — | Create Backtest |
| GET | `/api/backtest/{run_id}` | — | Get Backtest |
| POST | `/api/event-study/recompute` | — | Recompute |
| POST | `/api/event-study/{call_id}/compute` | — | Compute Single |
| GET | `/api/event-study/{ticker}` | window | Company Event Study |

### companies

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/companies` | q | List Companies |
| GET | `/api/companies/{ticker}` | — | Get Company |
| GET | `/api/companies/{ticker}/compare` | left, right | Compare Calls |
| GET | `/api/companies/{ticker}/earnings` | — | Get Company Earnings |
| GET | `/api/companies/{ticker}/prices` | start | Get Company Prices |
| GET | `/api/companies/{ticker}/sentiment` | — | Get Company Sentiment |

### dashboard

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/dashboard` | — | Get Dashboard |

### financial news

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/news/dashboard` | — | Dashboard |
| GET | `/api/news/historical` | — | Historical |
| POST | `/api/news/refresh` | — | Refresh |
| GET | `/api/news/status` | — | Status |
| GET | `/api/news/upcoming` | — | Upcoming |
| POST | `/api/news/upcoming/refresh` | — | Refresh Upcoming |
| POST | `/api/news/analyze/{ticker}` | refresh | Pre-earnings news analysis for any US stock (cached for an hour; `refresh=true` re-runs) |
| GET | `/api/news/symbols` | q | Search US-listed stocks by ticker or company name |

### macro

| Method | Path | Query parameters | Description |
|---|---|---|---|
| POST | `/api/macro/ask` | — | Ask |
| GET | `/api/macro/calendar` | days | Calendar |
| GET | `/api/macro/snapshot` | compact | Get Snapshot |

### markets

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/earnings/compare` | tickers | Earnings Compare |
| GET | `/api/earnings/history/{ticker}` | — | Earnings History Endpoint |
| GET | `/api/markets/chart/{symbol}` | range | Chart |
| GET | `/api/markets/news/{symbol}` | days | Company News |
| GET | `/api/markets/overview` | — | Market Overview |
| GET | `/api/markets/quote/{symbol}` | — | Quote Detail |
| GET | `/api/screener` | — | Screener |
| POST | `/api/screener/refresh` | full | Screener Refresh |
| POST | `/api/screener/universe` | — | Screener Add |
| GET | `/api/watchlists` | — | List Watchlists |
| POST | `/api/watchlists` | — | Create Watchlist |
| DELETE | `/api/watchlists/{watchlist_id}` | — | Delete Watchlist |
| GET | `/api/watchlists/{watchlist_id}` | — | Watchlist Detail |
| PATCH | `/api/watchlists/{watchlist_id}` | — | Rename Watchlist |
| POST | `/api/watchlists/{watchlist_id}/items` | — | Add Watch Item |
| DELETE | `/api/watchlists/{watchlist_id}/items/{ticker}` | — | Remove Watch Item |

### model evaluation

| Method | Path | Query parameters | Description |
|---|---|---|---|
| POST | `/api/models/evaluate` | — | Evaluate |
| GET | `/api/models/experiments` | — | Experiments |
| GET | `/api/models/performance` | — | Performance |

### notifications

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/notifications` | unread_only, limit | List Notifications |
| POST | `/api/notifications/read-all` | — | Read All |
| DELETE | `/api/notifications/{notification_id}` | — | Delete Notification |
| PATCH | `/api/notifications/{notification_id}` | — | Update Notification |

### paper trading

Simulated only. See [PAPER_TRADING.md](PAPER_TRADING.md).

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/paper-trading/account` | account_id | Account |
| GET | `/api/paper-trading/accounts` | — | Accounts |
| GET | `/api/paper-trading/activity` | category, after_id, limit | Activity Log |
| POST | `/api/paper-trading/cycle` | — | Run Cycle |
| GET | `/api/paper-trading/decisions` | ticker, action, outcome, strategy, limit, offset, account_id | Decisions |
| POST | `/api/paper-trading/emergency-stop` | — | Emergency Stop |
| GET | `/api/paper-trading/orders` | status, ticker, limit, account_id | Orders |
| POST | `/api/paper-trading/pause` | — | Pause |
| GET | `/api/paper-trading/performance` | account_id | Performance |
| GET | `/api/paper-trading/positions` | account_id | Positions |
| POST | `/api/paper-trading/reset` | — | Reset |
| POST | `/api/paper-trading/resume` | — | Resume |
| GET | `/api/paper-trading/risk-events` | limit | Risk Events |
| GET | `/api/paper-trading/settings` | — | Get Settings |
| POST | `/api/paper-trading/settings` | — | Post Settings |
| POST | `/api/paper-trading/start` | — | Start |
| POST | `/api/paper-trading/stop` | — | Stop |
| GET | `/api/paper-trading/strategies` | — | Strategies |
| POST | `/api/paper-trading/strategies/evaluate` | — | Evaluate Strategies |
| POST | `/api/paper-trading/strategies/{key}` | — | Update Strategy |
| GET | `/api/paper-trading/trades` | ticker, side, strategy, start, end, result, status, limit, format, account_id | Trades |

### personal finance

| Method | Path | Query parameters | Description |
|---|---|---|---|
| POST | `/api/personal/balances` | — | Add Balance |
| DELETE | `/api/personal/balances/{bid}` | — | Delete Balance |
| PUT | `/api/personal/balances/{bid}` | — | Update Balance |
| GET | `/api/personal/categories` | — | Categories |
| POST | `/api/personal/categories` | — | Add Category |
| DELETE | `/api/personal/categories/{cid}` | — | Delete Category |
| PUT | `/api/personal/categories/{cid}` | — | Update Category |
| GET | `/api/personal/flows` | month | Flows |
| POST | `/api/personal/flows` | — | Add Flow |
| POST | `/api/personal/flows/import` | — | CSV columns: date, description, amount, category, and optionally type (income/expense). |
| DELETE | `/api/personal/flows/{fid}` | — | Delete Flow |
| GET | `/api/personal/goals` | — | Goals |
| POST | `/api/personal/goals` | — | Add Goal |
| DELETE | `/api/personal/goals/{gid}` | — | Delete Goal |
| PUT | `/api/personal/goals/{gid}` | — | Update Goal |
| GET | `/api/personal/networth` | — | Get Net Worth |
| GET | `/api/personal/recurring` | — | Recurring |
| POST | `/api/personal/recurring` | — | Add Recurring |
| DELETE | `/api/personal/recurring/{rid}` | — | Delete Recurring |
| GET | `/api/personal/report` | month | Report |
| GET | `/api/personal/summary` | — | Summary |

### portfolio

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/portfolios` | — | List Portfolios |
| POST | `/api/portfolios` | — | Create Portfolio |
| GET | `/api/portfolios/summary` | — | Portfolios Summary |
| DELETE | `/api/portfolios/{pid}` | — | Delete Portfolio |
| GET | `/api/portfolios/{pid}` | — | Portfolio Detail |
| PATCH | `/api/portfolios/{pid}` | — | Rename Portfolio |
| POST | `/api/portfolios/{pid}/import` | — | CSV columns: date (YYYY-MM-DD), type (buy/sell/dividend/split/deposit/withdrawal), ticker, quantity, price, amount, fees, note. |
| GET | `/api/portfolios/{pid}/performance` | benchmarks | Performance |
| GET | `/api/portfolios/{pid}/transactions` | — | List Transactions |
| POST | `/api/portfolios/{pid}/transactions` | — | Add Transaction |
| DELETE | `/api/portfolios/{pid}/transactions/{tid}` | — | Delete Transaction |

### predictor

| Method | Path | Query parameters | Description |
|---|---|---|---|
| POST | `/api/predictor/run` | — | Predictor Run |

### quant lab

| Method | Path | Query parameters | Description |
|---|---|---|---|
| POST | `/api/quant/backtest` | — | Backtest |
| POST | `/api/quant/black-scholes` | — | Black Scholes |
| POST | `/api/quant/capm` | — | Capm |
| POST | `/api/quant/correlation` | — | Correlation |
| POST | `/api/quant/fama-french` | — | Fama French |
| POST | `/api/quant/historical-volatility` | — | Historical Volatility |
| POST | `/api/quant/monte-carlo` | — | Monte Carlo |
| POST | `/api/quant/optimize` | — | Optimize |
| POST | `/api/quant/regression` | — | Regression |

### research

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/feed` | category, ticker, q, sector, limit, refresh | Feed |
| POST | `/api/feed/digest` | category | Digest |
| GET | `/api/feed/watchlist` | watchlist_id | Watchlist Feed |
| POST | `/api/feed/{article_id}/analyze` | — | Analyze Article |
| POST | `/api/research/ask` | — | Ask |
| GET | `/api/research/sessions` | — | Sessions |
| DELETE | `/api/research/sessions/{sid}` | — | Delete Session |
| GET | `/api/research/sessions/{sid}` | — | Session Detail |
| GET | `/api/sec/analysis/{accession}` | — | Get Analysis |
| POST | `/api/sec/analyze` | — | Analyze Filing |
| GET | `/api/sec/search` | q, ticker, forms | Sec Search |
| GET | `/api/sec/{ticker}/filings` | form | Filings |
| GET | `/api/sec/{ticker}/financials` | — | Sec Financials |

### sentiment

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/sentiment/compare` | left, right | Compare |
| GET | `/api/sentiment/drift` | threshold | Drift |
| GET | `/api/sentiment/overview` | — | Overview |
| GET | `/api/sentiment/topics` | — | Topics |
| GET | `/api/sentiment/trends` | tickers, mode, transcript_id | Trends |

### settings

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/settings` | — | Read Settings |
| PUT | `/api/settings` | — | Update Settings |
| POST | `/api/settings/clear-demo` | — | Clear Demo |
| POST | `/api/settings/refresh-prices` | — | Refresh Prices |
| POST | `/api/settings/reseed-demo` | — | Reseed Demo |

### system

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/health` | — | Health |

### transcripts

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/transcripts` | limit | List Transcripts |
| POST | `/api/transcripts/analyze-text` | — | Analyze Text |
| POST | `/api/transcripts/upload` | — | Upload Transcript |
| DELETE | `/api/transcripts/{transcript_id}` | — | Delete Transcript |
| GET | `/api/transcripts/{transcript_id}` | — | Get Transcript |
| GET | `/api/transcripts/{transcript_id}/results` | — | Get Transcript Results |

### valuation

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/valuation/comps/{ticker}` | peers | Comps |
| POST | `/api/valuation/dcf` | — | Run Dcf |
| GET | `/api/valuation/defaults/{ticker}` | — | Suggested DCF inputs from SEC 10-K data (USD millions). Every value is editable and labelled with its source. |
| GET | `/api/valuation/models` | ticker | List Models |
| POST | `/api/valuation/models` | — | Save Model |
| DELETE | `/api/valuation/models/{mid}` | — | Delete Model |

### watchlist

| Method | Path | Query parameters | Description |
|---|---|---|---|
| GET | `/api/watchlist` | — | List Watchlist |
| POST | `/api/watchlist` | — | Add Watchlist |
| DELETE | `/api/watchlist/{company_id}` | — | Remove Watchlist |
