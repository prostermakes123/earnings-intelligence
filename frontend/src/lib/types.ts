export type SentimentLabel = "positive" | "neutral" | "negative" | "unrated";

export interface Metrics {
  companies_tracked: number;
  calls_analyzed: number;
  average_sentiment: number | null;
  positive_pct: number | null;
  negative_pct: number | null;
  sentiment_changes: number;
  latest_earnings_date: string | null;
  demo_calls: number;
  rated_companies: number;
  drift_threshold: number;
}

export interface CompanyRow {
  ticker: string;
  company: string;
  industry: string;
  earnings_date: string | null;
  period: string | null;
  score: number | null;
  label: SentimentLabel;
  confidence: number | null;
  delta: number | null;
  delta_flag?: string;
  key_finding: string;
  call_id: number | null;
  transcript_id: number | null;
  is_demo: boolean;
  calls_analyzed: number;
}

export interface DriftPoint {
  period: string;
  date: string;
  score: number;
}

export interface DriftAlert {
  ticker: string;
  company: string;
  industry: string;
  direction: "improving" | "deteriorating" | "stable";
  scores: DriftPoint[];
  deltas: number[];
  slope: number;
  total_delta: number;
  consecutive: number;
  threshold_met: boolean;
  sudden_change: boolean;
  largest_change: number;
  message: string;
  evidence: string;
  topic_changes?: { topic: string; previous_score: number; latest_score: number; delta: number }[];
  latest_call_id: number;
  latest_transcript_id: number;
  latest_period: string;
  latest_date: string;
  latest_score: number;
  calls_analyzed: number;
}

export interface RecentCall {
  call_id: number;
  transcript_id: number;
  ticker: string;
  company: string;
  period: string;
  earnings_date: string;
  score: number | null;
  label: SentimentLabel;
  confidence: number | null;
  is_demo: boolean;
}

export interface DashboardData {
  metrics: Metrics;
  companies: CompanyRow[];
  drift_alerts: DriftAlert[];
  recent_calls: RecentCall[];
  unread_notifications: number;
  settings: Record<string, unknown>;
}

export interface Topic {
  topic: string;
  count: number;
  score: number;
  label: SentimentLabel;
  confidence: number;
  positive: number;
  neutral: number;
  negative: number;
  evidence: string;
}

export interface Finding {
  event_type: string;
  description: string;
  evidence: string;
  importance: number;
  sentiment_score: number;
  topic: string;
  topics: string[];
  speaker: string;
  role: string;
  section: string;
  ordinal: number;
  confidence: number;
  why_it_matters: string;
}

export interface Segment {
  ordinal: number;
  speaker: string;
  role: string;
  section: string;
  text: string;
  start: number;
  end: number;
  score: number;
  label: SentimentLabel;
  confidence: number;
  topics: string[];
  forward_looking: boolean;
  importance: number;
}

export interface ResultPayload {
  transcript_id: number;
  call_id: number;
  source_type: string;
  is_demo: boolean;
  company: { ticker: string; company_name: string; industry: string; exchange: string };
  call: {
    id: number;
    period: string;
    fiscal_quarter: string;
    fiscal_year: number;
    earnings_date: string;
    transcript_source: string;
  };
  result: {
    model_name: string;
    overall_score: number;
    sentiment_label: SentimentLabel;
    strength: string;
    confidence: number;
    management_score: number | null;
    management_label: string | null;
    forward_looking_pct: number;
    positive_count: number;
    neutral_count: number;
    negative_count: number;
    created_at: string | null;
  };
  topics: Topic[];
  findings: Finding[];
  outlook: {
    management_score: number;
    management_label: string;
    confidence: number;
    forward_looking_pct: number;
    sections: { topic: string; score: number; label: string; count: number; evidence: string }[];
    drivers: string[];
    risks: string[];
    narrative: string;
  };
  timeline: { ordinal: number; section: string; speaker: string; role: string; score: number; label: string }[];
  segments: Segment[];
  processed_text: string;
}

export interface CompanyHistoryRow {
  call_id: number;
  transcript_id: number;
  period: string;
  earnings_date: string;
  score: number;
  label: SentimentLabel;
  confidence: number;
  management_score: number | null;
  source_type: string;
}

export interface CompanyProfile {
  company_id: number;
  ticker: string;
  company_name: string;
  industry: string;
  exchange: string;
  stats: {
    calls_analyzed: number;
    average_score: number | null;
    latest_score: number | null;
    latest_label: SentimentLabel | null;
    latest_date: string | null;
    delta: number | null;
    drift_direction: string;
    drift_slope: number | null;
    price_points: number;
  };
  history: CompanyHistoryRow[];
  topics: {
    topic: string;
    average_score: number;
    latest_score: number;
    delta: number | null;
    calls: number;
    points: { period: string; date: string; score: number; count: number }[];
  }[];
  prices: { date: string; close: number; volume: number }[];
  latest: (CompanyHistoryRow & {
    counts: { positive: number; neutral: number; negative: number };
    findings: Finding[];
    outlook: ResultPayload["outlook"];
  }) | null;
  drift: DriftAlert | null;
}

export interface WatchlistEntry extends Partial<CompanyRow> {
  company_id: number;
  ticker: string;
  company_name: string;
  industry: string;
  added_at: string | null;
}

export interface NotificationItem {
  id: number;
  type: string;
  severity: "info" | "success" | "warning";
  message: string;
  link: string;
  read: boolean;
  company_id: number | null;
  created_at: string;
}

export interface BacktestGroup {
  label: string;
  sufficient_data: boolean;
  n: number;
  mean_return: number;
  median_return: number;
  win_rate: number;
  stdev: number;
  ci95_low: number;
  ci95_high: number;
  min_return: number;
  max_return: number;
  max_drawdown: number;
  benchmark_mean: number | null;
  excess_mean: number | null;
  equity_curve: number[];
}

export interface BacktestResult {
  id?: number;
  created_at?: string | null;
  params: Record<string, unknown>;
  events: {
    call_id: number;
    transcript_id?: number;
    ticker: string;
    company: string;
    date: string;
    score: number;
    management_score: number | null;
    delta: number | null;
    return_pct: number;
    benchmark_return: number | null;
  }[];
  groups: Record<string, BacktestGroup>;
  correlation: number | null;
  sample_size: number;
  note: string;
}

export interface Experiment {
  id: number;
  model_name: string;
  dataset_version: string;
  accuracy: number;
  precision: number;
  recall: number;
  f1: number;
  macro_f1: number;
  weighted_f1: number;
  inference_time_ms: number;
  sample_size: number;
  confusion: Record<string, Record<string, number>>;
  report: {
    per_class?: Record<string, { precision: number; recall: number; f1: number; support: number }>;
    errors?: { text: string; expected: string; predicted: string; score: number; confidence: number }[];
    total_time_ms?: number;
  };
  created_at: string | null;
}

export interface ModelPerformance {
  engines: { id: string; name: string; kind: string; available: boolean; description: string }[];
  dataset: { version: string; size: number; labels: string[]; note: string };
  latest: Experiment[];
  experiment_count: number;
}
