# Methodology

This document describes exactly how each number in the app is produced, and where the methods are weak. The goal is auditability: every score can be traced to stored text.

---

## 1. Transcript ingestion and segmentation

**Input:** pasted text or an uploaded `.txt`, `.pdf` (pypdf), or `.docx` (python-docx). Uploads are capped at `ECI_MAX_UPLOAD_BYTES` (8 MB by default). Extraction failures return a 422 with a readable message rather than a partial analysis.

**Cleaning:** normalize line endings, non-breaking spaces, curly quotes/dashes, collapse runs of whitespace, trim each line.

**Speaker attribution:** a speaker line is accepted only when it looks like a label at the start of a line — a capitalized name of up to four tokens, optionally followed by `,`/`-` and a title, then `:`. Inline markers that follow a sentence end (`... thank you. Jane Doe, CFO: ...`) are split onto their own line. Tokens such as `Revenue:` or `Guidance:` are explicitly rejected as speaker names. Text before any speaker label is kept as an unattributed segment rather than assigned to a guessed executive.

**Roles:** title/name matching maps speakers to `CEO`, `CFO`, `Investor Relations`, `Analyst`, `Executive`, `Operator`, or `Unknown`.

**Sections:** an initial `Prepared Remarks` phase, an `Outlook & Guidance` phase when guidance/outlook language appears, a `Q&A` phase after operator prompts such as "we will now begin the question and answer session", and `Closing` after closing triggers. Section assignment is monotonic; the call does not return to an earlier section.

**Chunking:** each speaker turn is split into sentences, then packed into chunks of roughly 25–90 words (long sentences are split further). Very short operator boilerplate is retained but excluded from findings.

---

## 2. Segment scoring

The default engine, `finance-lexicon-v1`, is deterministic:

1. Tokenize the segment (lowercase words and contractions).
2. Match multi-word finance phrases and single terms against curated positive/negative lexicons.
3. Look back up to three tokens for a negator (`not`, `never`, `without`, `failed`, ...) and flip polarity with a 0.8 multiplier.
4. Look back up to two tokens for an intensifier (`record`, `significantly`, `strongly`, ...) → ×1.5, or a diminisher (`slightly`, `modestly`, ...) → ×0.6.
5. Sum the weighted hits and squash with `tanh(raw / 2)`, giving a score in `(-1, +1)`.
6. Confidence rises with the number of hits and falls when positive and negative language are mixed.

Labels: `positive` if score ≥ +0.20, `negative` if ≤ −0.20, otherwise `neutral`. Strength bands are ±0.20 and ±0.60.

The optional `finbert` engine uses `ProsusAI/finbert` through `transformers` and maps its positive/negative/neutral probabilities to the same `[-1, +1]` scale. It is only selectable when the package and weights are actually available.

---

## 3. Transcript aggregation

Each scored segment gets an **importance weight**:

```
importance = role_weight
           × 1.25 if the segment is forward-looking
           × 1.20 if its primary topic is Future Guidance
capped at 3.0
```

Role weights: CEO/CFO 1.45, other executives 1.25, analysts/IR/operator/unknown 0.85.

The transcript score is the **weighted mean** of segment scores, with one guard: after summing total weight, each segment's weight is capped at **12% of the total**. This prevents a single dramatic sentence from dominating a long call, while still letting strong statements matter.

```
weight_i' = min(weight_i, 0.12 × Σ weight)
overall   = Σ(score_i × weight_i') / Σ weight_i'
```

**Confidence** combines cross-segment agreement with average segment confidence:

```
agreement  = max(0, 1 - min(1, weighted_stdev / 0.9))
confidence = clamp(0.5 × agreement + 0.5 × weighted_avg_confidence, 0.30, 0.96)
```

**Management score** repeats the same weighted mean over management-role segments only (CEO/CFO/Executive/IR). If there are none, it falls back to the overall score.

**Findings** are the top segments ranked by `importance × |score|`, balanced between positive and negative, capped at eight. Each stores the verbatim text, speaker, role, section, topic, event type, confidence and a "why it matters" explanation drawn from the topic taxonomy. Findings never invent evidence; they quote the stored segment.

**Topic scores** are weighted means within each detected topic; **outlook** is built from guidance, demand, margin, capex, competition and risk sections plus detected drivers/risks.

---

## 4. Drift detection

For a company with at least two analyzed calls, ordered by earnings date:

- `slope` = least-squares slope of overall scores per call.
- `deltas` = consecutive score differences.
- `largest_change` = the largest absolute delta.
- `consecutive` = length of the current run of same-sign deltas.

A company is flagged when **either**:

- `|largest_change| ≥ threshold` (a sudden move), **or**
- direction is improving/deteriorating and `|slope| ≥ threshold / 2` (a sustained trend).

The default threshold is **0.15**, configurable in Settings or on the Drift page. Direction is `stable` when `|slope|` is below 0.01.

Topic moves compare the two most recent calls' topic scores and suppress differences below 0.05 as noise. With only two calls, "sustained" language is suppressed in the alert copy because two points cannot establish a trend.

---

## 5. Event study

For each analyzed earnings call with price history:

1. **Base session** — the first trading close on or after the earnings date. This avoids using a close that occurred before the information event.
2. **End session** — the close `N` trading sessions after the base, for `N ∈ {1, 3, 5, 10, 20}`.
3. **Stock return** — `end_close / base_close - 1`, in percent (simple close-to-close).
4. **Benchmark return** — the same date-to-date return for the benchmark (`SPY` by default).
5. **Abnormal return** — `stock return - benchmark return` over the identical window.
6. **Volume context** — base-session volume versus the prior 20-session average, in percent.

Prices come from the configured provider. If the end session is not yet available, the row is omitted rather than extrapolated. Event studies are recomputed after a price refresh or on demand.

The sentiment-vs-abnormal scatter and Pearson correlation are **descriptive**. With four demo events per company, a correlation of 0.35 is not statistically meaningful; the UI says so.

---

## 6. Backtesting

The backtest is a descriptive bucket study, not a portfolio simulation.

- Universe: every analyzed call that has a stored sentiment result and a computable `N`-day return.
- Sentiment at call time is the stored value; no future information is used.
- Buckets: positive (≥ +0.20), negative (≤ −0.20), neutral (otherwise), improving (Δ ≥ +0.15 vs. prior call), deteriorating (Δ ≤ −0.15), management positive/negative (±0.20).
- **Net return** per event = raw return − `2 × cost_bps / 100` percentage points (round trip: entry and exit).
- Statistics per bucket: n, mean, median, population standard deviation, win rate, min/max, 95% CI (`mean ± 1.96 × sd / √n`), maximum drawdown of the sequential equal-weight equity curve, and excess mean versus the all-event mean.
- Buckets below `min_samples` are marked "small n".
- Every run stores its parameters and full event list.

Known issues: overlapping event windows, in-sample selection, no control for earnings surprise/guidance/macro, no liquidity or slippage model, and a demo-heavy sample. The equity curve chains events in date order and is not investable.

---

## 7. Model evaluation

The evaluation set (`nlp/labeled_dataset.jsonl`) contains **66 manually labeled finance sentences**, 22 per class. Labels describe the sentence's directional language, not its investment implication.

For each example the selected engine produces a label; the app computes:

- Per-class precision, recall, F1, support.
- Accuracy, macro precision/recall/F1, weighted F1.
- A 3×3 confusion matrix.
- Misclassified examples with expected/predicted labels and scores.
- Mean inference time per item.

The baseline lexicon result is **86.4% accuracy** (macro F1 86.5%) on this set: positive 95.2% F1, neutral 83.0%, negative 81.1%. Nine errors are directional sentences classified neutral. This is a small, in-domain set and is not a production benchmark. No model is tuned on it; a transformer run is stored only after it actually executes.

---

## 8. Aggregation and display conventions

- Scores are stored to four decimals and displayed to two.
- "Average sentiment" on the dashboard is the **equal-weighted mean of each company's latest call score**, not a call-weighted average.
- "Positive share" / "negative share" count companies whose latest label is positive/negative.
- "Sentiment changes" counts companies whose latest delta is at least the drift threshold.
- Demo transcripts are flagged `is_demo` from `source_type == "demo_fixture"` and are labelled in every view that can show them.
- All timestamps are stored in UTC and rendered in local time by the browser.

---

## 9. Failure modes and honest limitations

- **Sarcasm and hedging** — "Great job missing guidance" scores negative on "missing" but may be read as sarcasm; "we could potentially maybe grow" is under-weighted.
- **Conditionals** — "if demand holds, margins improve" can score both directions without capturing the condition.
- **Negation scope** — the three-token window misses long-distance negation.
- **Domain drift** — the lexicon was written for earnings calls; other genres will degrade.
- **Speaker parsing** — transcripts without speaker labels produce unattributed segments and weaker role weighting.
- **Dates** — demo earnings dates are fictional alignments to real price history.
- **Prices** — Yahoo data can be delayed, adjusted, or missing; the app does not fabricate a session.
- **Small samples** — drift, event studies and backtests over four calls per company are illustrative, not inferential.
- **No advice** — nothing in the app is a recommendation to buy or sell a security.
