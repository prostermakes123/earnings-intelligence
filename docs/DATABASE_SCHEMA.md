# Database schema

SQLite by default (`data/earnings.db`, ignored by Git). PostgreSQL works through `DATABASE_URL`. Migrations are managed by Alembic (`backend/migrations`); `init_db` creates missing tables and stamps or upgrades to head on startup.

## Conventions

- Money columns (`price`, `amount`, `fees`, `value`, `monthly_limit`, and so on) are `NUMERIC(20, 4)`; quantities are `NUMERIC(24, 8)`. The API returns them as numbers; calculations use `Decimal`.
- Timestamps are stored as naive UTC and returned with a `Z` suffix.
- Holdings are not stored. They are derived from `portfolio_transactions` on every request.
- `data_cache` holds provider responses (JSON) with `expires_at`, `source` and `fetched_at`. It can be cleared at any time without data loss.

## Main groups

| Group | Tables |
|---|---|
| Earnings Intelligence | `earnings_news_events`, `upcoming_earnings_events`, `market_cap_cache`, and the transcript-analysis tables (`companies`, `transcripts`, `earnings_calls`, `transcript_segments`, `segment_sentiments`, `sentiment_results`, `financial_events`, `stock_prices`, `event_studies`, `backtest_runs`, `model_experiments`) |
| Markets | `security_metrics`, `watchlist_lists`, `watchlist_entries`, `news_articles`, `news_analysis`, `sec_filing_analysis` (the older single-list `watchlists` table is migrated into `watchlist_lists` on first use) |
| Investments | `portfolios`, `portfolio_transactions`, `valuation_models` |
| Personal finance | `budget_categories`, `cash_flows`, `recurring_flows`, `financial_goals`, `balance_items`, `net_worth_snapshots` |
| Automation and AI | `alert_rules`, `daily_briefings`, `ai_research_sessions`, `ai_research_messages`, `notifications`, `users` (single local user) |
| Infrastructure | `data_cache`, `alembic_version`, `app_settings` |

## Tables (generated from the SQLAlchemy models)


### `ai_research_messages`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| session_id | INTEGER | FK → ai_research_sessions.id, indexed, not null |
| role | VARCHAR(10) | not null |
| content_json | TEXT | not null |
| created_at | DATETIME | not null |

### `ai_research_sessions`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| title | VARCHAR(200) | not null |
| created_at | DATETIME | not null |

### `alert_rules`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| rule_type | VARCHAR(40) | not null |
| ticker | VARCHAR(16) |  |
| threshold | FLOAT |  |
| params_json | TEXT | not null |
| active | BOOLEAN | not null |
| email | BOOLEAN | not null |
| last_triggered_at | DATETIME |  |
| last_state_json | TEXT | not null |
| created_at | DATETIME | not null |

### `app_settings`

| Column | Type | Notes |
|---|---|---|
| key | VARCHAR(80) | PK |
| value | TEXT | not null |

### `backtest_runs`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| params_json | TEXT | not null |
| results_json | TEXT | not null |
| created_at | DATETIME | not null |

### `balance_items`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| side | VARCHAR(10) | not null |
| category | VARCHAR(40) | not null |
| name | VARCHAR(120) | not null |
| value | NUMERIC(20, 4) | not null |
| updated_at | DATETIME | not null |

### `budget_categories`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| name | VARCHAR(80) | unique, not null |
| monthly_limit | NUMERIC(20, 4) | not null |

### `cash_flows`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| kind | VARCHAR(10) | not null |
| flow_date | DATE | indexed, not null |
| amount | NUMERIC(20, 4) | not null |
| category | VARCHAR(80) | not null |
| description | VARCHAR(300) | not null |
| import_key | VARCHAR(200) | unique |
| created_at | DATETIME | not null |

### `companies`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| ticker | VARCHAR(12) | unique, indexed, not null |
| company_name | VARCHAR(255) | not null |
| industry | VARCHAR(120) | not null |
| exchange | VARCHAR(40) | not null |
| is_benchmark | BOOLEAN | not null |
| created_at | DATETIME | not null |

### `daily_briefings`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| briefing_date | DATE | indexed, not null |
| trigger | VARCHAR(20) | not null |
| content_json | TEXT | not null |
| created_at | DATETIME | not null |

### `data_cache`

| Column | Type | Notes |
|---|---|---|
| key | VARCHAR(255) | PK |
| source | VARCHAR(40) | not null |
| payload_json | TEXT | not null |
| fetched_at | DATETIME | not null |

### `earnings_calls`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| company_id | INTEGER | FK → companies.id, indexed, not null |
| fiscal_quarter | VARCHAR(8) | not null |
| fiscal_year | INTEGER | not null |
| earnings_date | DATE | indexed, not null |
| transcript_source | VARCHAR(120) | not null |
| transcript_status | VARCHAR(24) | not null |
| created_at | DATETIME | not null |

### `earnings_news_events`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| ticker | VARCHAR(16) | indexed, not null |
| company_name | VARCHAR(255) | not null |
| earnings_date | DATE | indexed, not null |
| market_cap | INTEGER | not null |
| payload_json | TEXT | not null |
| updated_at | DATETIME | not null |

### `event_studies`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| earnings_call_id | INTEGER | FK → earnings_calls.id, indexed, not null |
| event_window | INTEGER | not null |
| return_percentage | FLOAT | not null |
| benchmark_return | FLOAT |  |
| abnormal_return | FLOAT |  |
| calculated_at | DATETIME | not null |

### `financial_events`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| transcript_id | INTEGER | FK → transcripts.id, indexed, not null |
| segment_id | INTEGER | FK → transcript_segments.id |
| event_type | VARCHAR(60) | not null |
| description | TEXT | not null |
| transcript_evidence | TEXT | not null |
| importance | FLOAT | not null |
| sentiment_score | FLOAT | not null |
| topic | VARCHAR(120) | not null |

### `financial_goals`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| name | VARCHAR(120) | not null |
| target_amount | NUMERIC(20, 4) | not null |
| current_amount | NUMERIC(20, 4) | not null |
| target_date | DATE |  |

### `market_cap_cache`

| Column | Type | Notes |
|---|---|---|
| ticker | VARCHAR(16) | PK |
| company_name | VARCHAR(255) | not null |
| market_cap | INTEGER | not null |
| currency | VARCHAR(8) | not null |
| checked_at | DATETIME | not null |

### `model_experiments`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| model_name | VARCHAR(80) | not null |
| dataset_version | VARCHAR(80) | not null |
| accuracy | FLOAT | not null |
| precision | FLOAT | not null |
| recall | FLOAT | not null |
| f1_score | FLOAT | not null |
| macro_f1 | FLOAT | not null |
| weighted_f1 | FLOAT | not null |
| inference_time_ms | FLOAT | not null |
| sample_size | INTEGER | not null |
| confusion_json | TEXT | not null |
| report_json | TEXT | not null |
| created_at | DATETIME | not null |

### `net_worth_snapshots`

| Column | Type | Notes |
|---|---|---|
| snapshot_date | DATE | PK |
| assets | NUMERIC(20, 4) | not null |
| liabilities | NUMERIC(20, 4) | not null |

### `news_analysis`

| Column | Type | Notes |
|---|---|---|
| article_id | INTEGER | PK, FK → news_articles.id |
| model | VARCHAR(80) | not null |
| analysis_json | TEXT | not null |
| created_at | DATETIME | not null |

### `news_articles`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| url | VARCHAR(1000) | unique, not null |
| headline | VARCHAR(1000) | not null |
| headline_key | VARCHAR(300) | indexed, not null |
| summary | TEXT | not null |
| source | VARCHAR(200) | not null |
| provider | VARCHAR(40) | not null |
| category | VARCHAR(60) | indexed, not null |
| tickers | VARCHAR(400) | not null |
| published_at | DATETIME | indexed, not null |
| fetched_at | DATETIME | not null |

### `notifications`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| user_id | INTEGER | FK → users.id, indexed, not null |
| company_id | INTEGER | FK → companies.id |
| notification_type | VARCHAR(60) | not null |
| severity | VARCHAR(20) | not null |
| message | TEXT | not null |
| link | VARCHAR(255) | not null |
| read_status | BOOLEAN | not null |
| created_at | DATETIME | not null |

### `portfolio_transactions`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| portfolio_id | INTEGER | FK → portfolios.id, indexed, not null |
| trade_date | DATE | indexed, not null |
| kind | VARCHAR(16) | not null |
| ticker | VARCHAR(16) |  |
| quantity | NUMERIC(24, 8) |  |
| price | NUMERIC(20, 4) |  |
| amount | NUMERIC(20, 4) |  |
| fees | NUMERIC(20, 4) | not null |
| note | VARCHAR(300) | not null |
| created_at | DATETIME | not null |

### `portfolios`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| name | VARCHAR(120) | unique, not null |
| base_currency | VARCHAR(8) | not null |
| created_at | DATETIME | not null |

### `recurring_flows`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| kind | VARCHAR(10) | not null |
| amount | NUMERIC(20, 4) | not null |
| category | VARCHAR(80) | not null |
| description | VARCHAR(300) | not null |
| start_month | VARCHAR(7) | not null |
| end_month | VARCHAR(7) |  |

### `sec_filing_analysis`

| Column | Type | Notes |
|---|---|---|
| accession | VARCHAR(40) | PK |
| ticker | VARCHAR(16) | indexed, not null |
| form | VARCHAR(20) | not null |
| document_url | VARCHAR(500) | not null |
| model | VARCHAR(80) | not null |
| analysis_json | TEXT | not null |
| created_at | DATETIME | not null |

### `security_metrics`

| Column | Type | Notes |
|---|---|---|
| ticker | VARCHAR(16) | PK |
| name | VARCHAR(255) | not null |
| sector | VARCHAR(120) | not null |
| exchange | VARCHAR(120) | not null |
| currency | VARCHAR(8) | not null |
| metrics_json | TEXT | not null |
| source | VARCHAR(40) | not null |
| fetched_at | DATETIME | indexed, not null |

### `segment_sentiments`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| segment_id | INTEGER | FK → transcript_segments.id, unique, not null |
| sentiment_label | VARCHAR(20) | not null |
| sentiment_score | FLOAT | not null |
| confidence | FLOAT | not null |
| financial_topic | VARCHAR(255) | not null |
| forward_looking | BOOLEAN | not null |
| importance | FLOAT | not null |

### `sentiment_results`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| transcript_id | INTEGER | FK → transcripts.id, unique, not null |
| model_name | VARCHAR(80) | not null |
| overall_score | FLOAT | not null |
| sentiment_label | VARCHAR(20) | not null |
| confidence | FLOAT | not null |
| management_score | FLOAT |  |
| forward_looking_pct | FLOAT | not null |
| positive_count | INTEGER | not null |
| neutral_count | INTEGER | not null |
| negative_count | INTEGER | not null |
| topics_json | TEXT | not null |
| summary_json | TEXT | not null |
| created_at | DATETIME | not null |

### `stock_prices`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| company_id | INTEGER | FK → companies.id, indexed, not null |
| trading_date | DATE | indexed, not null |
| open | FLOAT | not null |
| high | FLOAT | not null |
| low | FLOAT | not null |
| close | FLOAT | not null |
| volume | FLOAT | not null |

### `transcript_segments`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| transcript_id | INTEGER | FK → transcripts.id, indexed, not null |
| speaker | VARCHAR(120) | not null |
| speaker_role | VARCHAR(40) | not null |
| section | VARCHAR(60) | not null |
| text | TEXT | not null |
| start_position | INTEGER | not null |
| end_position | INTEGER | not null |
| ordinal | INTEGER | not null |

### `transcripts`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| earnings_call_id | INTEGER | FK → earnings_calls.id, unique, not null |
| original_text | TEXT | not null |
| processed_text | TEXT | not null |
| source_type | VARCHAR(32) | not null |
| created_at | DATETIME | not null |

### `upcoming_earnings_events`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| ticker | VARCHAR(16) | indexed, not null |
| company_name | VARCHAR(255) | not null |
| earnings_date | DATE | indexed, not null |
| market_cap | INTEGER | not null |
| payload_json | TEXT | not null |
| updated_at | DATETIME | not null |

### `users`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| email | VARCHAR(255) | unique, not null |
| password_hash | VARCHAR(255) |  |
| external_auth_id | VARCHAR(255) |  |
| created_at | DATETIME | not null |

### `valuation_models`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| ticker | VARCHAR(16) | indexed, not null |
| name | VARCHAR(160) | not null |
| assumptions_json | TEXT | not null |
| result_json | TEXT | not null |
| created_at | DATETIME | not null |

### `watchlist_entries`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| watchlist_id | INTEGER | FK → watchlist_lists.id, indexed, not null |
| ticker | VARCHAR(16) | indexed, not null |
| added_at | DATETIME | not null |

### `watchlist_lists`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| name | VARCHAR(120) | unique, not null |
| created_at | DATETIME | not null |

### `watchlists`

| Column | Type | Notes |
|---|---|---|
| id | INTEGER | PK |
| user_id | INTEGER | FK → users.id, indexed, not null |
| company_id | INTEGER | FK → companies.id, indexed, not null |
| created_at | DATETIME | not null |
