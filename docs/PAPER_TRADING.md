# AI paper trading agent

An autonomous agent that trades a **simulated** $100,000 account. It never sends real orders, never connects to a brokerage and never uses real money. Every fill is computed from a live quote plus a modelled spread, slippage and commission, and is labelled "simulated fill".

Pages: sidebar → **Autonomous Trading** (`/paper`, `/paper/history`, `/paper/performance`, `/paper/activity`; plus the Open Positions, Orders and Settings tabs).

## How a decision is made

Each cycle (every 5 minutes while the agent runs) goes through these steps in order. Any failed step means no trade, and the reason is recorded.

1. **Market context.** S&P 500 and Nasdaq against their 200-day averages, VIX, 10-year yield, sector ETF returns. The regime is `risk_off` when the S&P 500 is below its 200-day average or the VIX is above `vix_risk_off` (30).
2. **Monitoring.** Re-price positions, run stop-loss and take-profit orders, expire day orders, check the daily loss limit.
3. **Exit review** of every position (strategy exit rules, maximum holding period).
4. **Entry scan**, only while RUNNING inside the trading window (15 minutes after the open to 15 minutes before the close). The universe is S&P 500 large caps, liquid ETFs, your watchlists and any extra tickers. Each enabled strategy runs on daily bars plus today's live price.
5. For the strongest candidates (strength × strategy weight):
   1. Re-confirm the live quote (not stale).
   2. Pre-check risk.
   3. **AI review**: Gemini (the light `GEMINI_ARTICLE_MODEL` first, falling back to `GEMINI_MODEL`; set `PAPER_AI_MODEL` to try another model first) gets the computed indicators, fundamentals and recent headlines and returns strict JSON (verdict, confidence, risks, catalysts, facts used). The AI can only **veto**. It cannot pick tickers, size positions or override limits. Invalid JSON, an error, a missing key, an `oppose` or `neutral` verdict, or confidence below `ai_min_confidence` means no trade.
   4. **Final risk check.**
   5. A limit BUY (day order) with a stop-loss and take-profit bracket, executed at once against the live quote.

## Strategies

| Key | Entry | Exit (or the maximum holding period) |
|---|---|---|
| `ma_crossover` | 50-day crossed above the 200-day within 10 sessions; price and 20-day EMA above the 50-day | 50-day below the 200-day, or price below the 200-day; 120 days |
| `momentum` | 6-1 month return > 15%, price above the 200-day, MACD histogram positive | 6-1 momentum negative, or price below the 200-day; 90 days |
| `mean_reversion` | RSI(14) < 30 and price below the lower Bollinger band, while above the 200-day | RSI > 55 or price back above the 20-day; 15 days |
| `relative_strength` | Beats the S&P 500 by > 5% over 3 months and is ahead over 1 month; price above the 50-day | 3-month relative strength turns negative; 90 days |
| `earnings_momentum` | Last EPS surprise ≥ 5%, quarter ended ≤ 75 days ago, price above the 50-day and up over a month | Price below the 50-day; 60 days |
| `ai_multifactor` | Average of technical checks (trend, MACD, RSI 45–70, relative strength) and fundamental checks (growth, margin, forward P/E, leverage) ≥ 0.75 | Price below the 50-day or score < 0.4; 120 days |

Every position also has an ATR stop (2 × ATR) and a target (4 × ATR). Strategy weights only rank candidates. They change by at most ±0.1 per week, only after 30+ closed trades in 180 days, and stay within [0.5, 1.5]. The agent cannot switch strategies on its own.

## Risk limits (defaults, editable in Settings)

| Limit | Default |
|---|---|
| Max position | 10% of equity |
| Max sector | 25% of equity |
| Max invested | 80% of equity |
| Risk per trade | 1% of equity (size = risk ÷ stop distance) |
| Daily loss limit | 3%: new entries stop for the rest of the day; exits continue |
| Max open positions | 10 |
| Stale price | Quotes older than 20 minutes are refused |
| Liquidity | ≥ $20M average daily dollar volume; order ≤ 5% of average volume |

These are fixed and cannot be changed: no margin, no short selling, no options.

## Fill simulation

- Half spread: 2 bps, widened for thinner stocks (up to 10×).
- Slippage: 3 bps plus square-root market impact (daily volatility × √(shares ÷ average volume)).
- Commission: $0 per share by default (configurable).
- Each check fills at most 1% of average daily volume, so large orders fill partially over several checks.
- A stop that gaps fills at the worse live price, not at the stop price.

## Agent states and controls

| Control | Effect |
|---|---|
| Start | STOPPED → STARTING → RUNNING. Also clears an emergency stop |
| Pause | No new entries; stops, targets and exits keep working |
| Resume | PAUSED or ERROR → RUNNING (not after an emergency stop) |
| Stop | Cancels pending entries; positions keep their protective orders, but nothing executes while stopped |
| Emergency stop | Cancels **every** open order, including stops, and halts everything until Start |
| Reset | Only while stopped, and only after typing `RESET`. Archives the account and all its history, then opens a new $100,000 account |

Three consecutive cycle errors put the agent in ERROR. Cycles never overlap (one process-wide lock). Agent state is stored in the database, so a backend restart resumes where it left off.

## Records

All of these are kept permanently, including after a reset:

- `paper_trades`: one row per fill, never edited.
- `paper_trade_decisions`: every evaluated candidate, including rejections, with indicators, fundamentals, headlines, the AI review, every risk check and the final reason.
- `paper_orders`: unique idempotency keys, so the same entry can't be placed twice in a session, even across restarts.
- `paper_agent_logs` and `paper_risk_events`.

**Daily summary.** 15 minutes after each session closes, the agent posts one Notification (the bell icon; it links to Trade History) with equity, day P/L, every fill, decision counts with the top rejection reasons, and risk events. It is also emailed when SMTP is configured (`SMTP_HOST` and `ALERT_EMAIL_TO` in `backend/.env`). Nothing is sent on days the agent was stopped and had no fills.

After every cycle, the account is reconciled: cash and realized P/L must match the trade ledger.

Trade History exports CSV with `/api/paper-trading/trades?format=csv` (same filters as the page).

## Performance

- Total return, plus annualized return after one year.
- Sharpe and Sortino in excess of T-bills, once there are 20+ daily returns.
- Max drawdown, win rate, average win and loss, profit factor, holding period, trade frequency.
- Benchmarks: S&P 500, Nasdaq and buy-and-hold SPY over the same period.

Anything with fewer than 30 closed trades is flagged as too small a sample.

**Historical evaluation** (Strategy Performance → Run evaluation) walks each rule-based strategy over 5 years of daily bars for up to 60 tickers. It splits the trades 70/30 into in-sample and out-of-sample. It has no AI review and is subject to survivorship bias (today's tickers).

## Limits to know

- Market holidays and 1 PM early closes are calculated from NYSE's rules for any year. Unscheduled closures (national days of mourning, storms) can't be predicted; on those days quotes stop updating, so the stale-price check blocks every fill.
- Sectors come from the Finnhub industry classification, which is finer than GICS. The 25% sector limit is therefore applied to narrower groups.
- Earnings momentum uses the fiscal quarter-end date as a proxy for the report date.
- Quotes come from the free Yahoo chart API and can lag. Anything older than 20 minutes is refused.
- With `require_ai_review` on (the default) and no `GEMINI_API_KEY`, the agent places no entries.
