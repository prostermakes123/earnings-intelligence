# Vendored trader-skill modules

Copied unmodified from https://github.com/Jakeschincariol/trader-skill
(commit 5189e79b9a480755a3733ac9713f5353981dbe18, MIT licence, see LICENSE).

| file | skill | used for |
| --- | --- | --- |
| facts.py | trader-analyst | quarterly XBRL fundamentals (revenue, EPS, margins, growth), point in time by filing date |
| edgar13f.py, filers.json, share_classes.json | trader-copycat | 13F holdings of tracked funds and their quarter-on-quarter changes |
| ptr.py | trader-pelosi | House Periodic Transaction Reports (Congress stock trades) |
| news.py | trader-news | Yahoo headline RSS and SEC 8-K Atom parsing, important 8-K items |
| screen.py | trader-screener | rule screen over fundamentals |
| alerts.py | trader-alerts | NYSE 2026-2027 calendar cross-check (its Stooq quote endpoint now returns 404, so the second-source price check uses Finnhub) |

Only the parsing and analysis functions are called. All network requests go through the app's own
rate-limited, cached fetchers in `app/quant/altdata.py`, never the modules' own CLI fetchers.
The trader-broker, trader-budget, trader-risk and trader-rebalance rules are re-implemented in
`app/paper_trading/aggressive.py`, because the paper agent must never reach a broker and its sizing and
risk checks must run inside the simulator.
