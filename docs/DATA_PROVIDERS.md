# Data providers

All provider access goes through `backend/app/providers.py`. Pages and routers never call external APIs directly, so a provider can be replaced by writing a class with the same methods.

| Interface (instance) | Implementation | Methods |
|---|---|---|
| Market data (`market`) | `YahooFinnhubMarketData` | `get_quote`, `get_quotes`, `get_historical_prices`, `get_company_profile`, `get_peers`, `get_metrics`, `get_earnings`, `get_earnings_calendar`, `get_analyst_estimates`, `get_financial_statements` |
| News (`news_source`) | `FinnhubNews` | `get_market_news`, `get_company_news` |
| Economy (`economy`) | `FredData` | `get_historical_observations`, `get_indicator`, `get_series_info`, `get_release_calendar` |
| Filings (`sec`) | `SecEdgar` | `get_cik`, `get_company_filings`, `get_filing_content`, `search`, `get_financial_facts` |
| AI | `app/ai.py` (Gemini) | `ask_json`, `research` |

## Providers

| Provider | Key | Used for | Limits and notes |
|---|---|---|---|
| Finnhub | `FINNHUB_API_KEY` (required) | Earnings calendar and surprises, profiles, market cap, fundamentals (`metric=all`), peers, market and company news | Free tier: 60 calls/minute. Requests are throttled to about 1 per second. The key is sent in the `X-Finnhub-Token` header |
| Yahoo Finance chart API | none | Quotes, daily history (raw and adjusted close), split events, index and Treasury-yield quotes | Unofficial and may be delayed or change without notice |
| Google Gemini | `GEMINI_API_KEY` (required for AI features) | Earnings AI reports, research assistant, news and filing summaries, briefings | Uses `GEMINI_MODEL`, then falls back to `GEMINI_ARTICLE_MODEL` |
| FRED (St. Louis Fed) | `FRED_API_KEY` (optional) | Indicators and the yield curve via the public CSV endpoint (no key). The release calendar needs a key | The CSV endpoint returns 403 on bursts; requests are spaced 0.6 s apart and retried once |
| SEC EDGAR | `SEC_USER_AGENT` (recommended) | Company tickers and CIKs, filing lists, filing documents, full-text search, XBRL company facts | SEC asks for a descriptive User-Agent with contact details and at most 10 requests per second. Requests are spaced 0.15 s apart |
| Kenneth R. French Data Library | none | Daily Fama-French 3-factor data | Cached for 7 days. Lags about a month |

## Caching

Responses are cached in the `data_cache` table with a time-to-live, source and fetch time. If a refresh fails, the stale copy is served and flagged as stale rather than failing the page. Typical TTLs:

| Data | TTL |
|---|---|
| Quotes | 2 minutes |
| Market news / company news | 15 minutes / 1 hour |
| Daily price history, earnings calendar | 6 hours |
| Earnings history | 12 hours |
| Fundamentals (`metric=all`) | 24 hours |
| Profiles, peers, SEC ticker list | 7 days |
| SEC submissions, full-text search | 6 hours |
| SEC XBRL facts | 1 day |
| SEC documents | 30 days |
| FRED series / release calendar | 6 hours / 12 hours |
| Fama-French factors | 7 days |

## Missing configuration

| Missing | Effect |
|---|---|
| `FINNHUB_API_KEY` | Earnings dashboards, screener fundamentals and news are unavailable; quotes and charts still work |
| `GEMINI_API_KEY` | AI features return a clear "not configured" message; all data views still work |
| `FRED_API_KEY` | The economic calendar shows "not configured"; indicators and the yield curve still work |
| `SEC_USER_AGENT` | A generic User-Agent is used; SEC may throttle it |
| SMTP settings | Alerts are delivered in-app only |

## Known provider limitations

- Finnhub's free tier returns only the last 4 quarters of earnings, so year-over-year EPS comparisons need a fifth quarter and often show "—".
- Finnhub `/calendar/earnings` and `/company-news` sometimes return empty results for every ticker. The app shows "no data" rather than inventing values.
- The screener universe is a fixed list of about 110 large US companies plus every watchlist and portfolio ticker. A full-market screen needs a paid data feed.
- Ticker lists are chosen today, so backtests carry survivorship bias.
