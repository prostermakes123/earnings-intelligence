import clsx from "clsx";

export const SERIES_COLORS = [
  "#42DCA0",
  "#5AA9FF",
  "#E7C84B",
  "#FF5C67",
  "#B084FF",
  "#4ED6D6",
  "#F59E0B",
  "#8FA6B2",
  "#7DD3FC",
  "#F472B6",
];

export function cn(...values: Parameters<typeof clsx>) {
  return clsx(...values);
}

export function fmtScore(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}`;
}

export function fmtNumber(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function fmtPct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value.toFixed(digits)}%`;
}

export function fmtDate(value: string | null | undefined, opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric", year: "numeric" }): string {
  if (!value) return "—";
  const date = new Date(`${value.slice(0, 10)}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString(undefined, opts);
}

export function fmtDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function labelText(label: string | null | undefined): string {
  if (!label) return "Unrated";
  return label.charAt(0).toUpperCase() + label.slice(1);
}

export function labelColor(label: string | null | undefined): string {
  if (label === "positive") return "text-pos";
  if (label === "negative") return "text-neg";
  if (label === "neutral") return "text-neu";
  return "text-muted";
}

export function scoreColor(value: number | null | undefined): string {
  if (value === null || value === undefined) return "text-muted";
  if (value >= 0.2) return "text-pos";
  if (value <= -0.2) return "text-neg";
  return "text-neu";
}

export function strengthText(score: number | null | undefined): string {
  if (score === null || score === undefined) return "Unrated";
  if (score >= 0.6) return "Strongly Positive";
  if (score >= 0.2) return "Positive";
  if (score > -0.2) return "Neutral";
  if (score > -0.6) return "Negative";
  return "Strongly Negative";
}

export function truncate(value: string, length: number): string {
  return value.length > length ? `${value.slice(0, length).trimEnd()}…` : value;
}
