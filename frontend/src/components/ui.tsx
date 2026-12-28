import type {
  ButtonHTMLAttributes,
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from "react";
import {
  AlertTriangle,
  ChevronRight,
  Inbox,
  Loader2,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { useId } from "react";
import { cn, fmtScore, labelText, scoreColor } from "../lib/format";

export function Panel({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("panel", className)}>{children}</div>;
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between" data-section={eyebrow}>
      <div>
        <h1 className="font-display text-[28px] font-semibold leading-tight tracking-tight text-ink">{title}</h1>
        {description && <p className="mt-1.5 max-w-[60ch] text-[14px] leading-relaxed text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function SectionHeader({
  title,
  subtitle,
  action,
  icon,
}: {
  title: string;
  subtitle?: string;
  action?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-line-soft px-4 py-3">
      <div className="flex items-center gap-2.5">
        {icon && <span className="text-muted">{icon}</span>}
        <div>
          <h2 className="text-[14px] font-semibold text-ink">{title}</h2>
          {subtitle && <p className="mt-0.5 text-[12px] text-muted">{subtitle}</p>}
        </div>
      </div>
      {action}
    </div>
  );
}

type Tone = "positive" | "negative" | "neutral" | "accent" | "muted" | "info" | "warning";

const TONE_CLASSES: Record<Tone, string> = {
  positive: "border-pos/30 bg-pos/10 text-pos",
  negative: "border-neg/30 bg-neg/10 text-neg",
  neutral: "border-neu/30 bg-neu/10 text-neu",
  accent: "border-accent/30 bg-accent/10 text-accent",
  muted: "border-line bg-white/[0.03] text-muted",
  info: "border-info/30 bg-info/10 text-info",
  warning: "border-warn/30 bg-warn/10 text-warn",
};

export function Badge({
  children,
  tone = "muted",
  className,
  dot = false,
}: {
  children: ReactNode;
  tone?: Tone;
  className?: string;
  dot?: boolean;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[12px] font-medium leading-4",
        TONE_CLASSES[tone],
        className,
      )}
    >
      {dot && <span className="h-1.5 w-1.5 rounded-full bg-current" />}
      {children}
    </span>
  );
}

export function DirectionBadge({ label, showDot = true }: { label: string | null | undefined; showDot?: boolean }) {
  const tone: Tone = label === "positive" ? "positive" : label === "negative" ? "negative" : label === "neutral" ? "neutral" : "muted";
  return (
    <Badge tone={tone} dot={showDot}>
      {labelText(label)}
    </Badge>
  );
}

export function Score({
  value,
  size = "md",
  suffix,
  className,
}: {
  value: number | null | undefined;
  size?: "sm" | "md" | "lg" | "xl";
  suffix?: string;
  className?: string;
}) {
  const sizes = {
    sm: "text-[13px]",
    md: "text-base",
    lg: "text-2xl",
    xl: "text-[40px] leading-none",
  };
  return (
    <span className={cn("num font-semibold tracking-tight", sizes[size], scoreColor(value), className)}>
      {fmtScore(value)}
      {suffix && <span className="ml-1 text-[12px] font-normal text-muted">{suffix}</span>}
    </span>
  );
}

export function Delta({ value, className }: { value: number | null | undefined; className?: string }) {
  if (value === null || value === undefined) return <span className={cn("text-muted", className)}>—</span>;
  const up = value > 0;
  const flat = Math.abs(value) < 0.005;
  const Icon = up ? TrendingUp : TrendingDown;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 num text-[12.5px] font-medium",
        flat ? "text-muted" : up ? "text-pos" : "text-neg",
        className,
      )}
    >
      {!flat && <Icon size={13} strokeWidth={2.2} />}
      {fmtScore(value)}
    </span>
  );
}

export function Confidence({ value, className }: { value: number | null | undefined; className?: string }) {
  const pct = Math.round((value ?? 0) * 100);
  return (
    <div className={cn("flex items-center gap-2", className)}>
      <div className="h-1 w-14 overflow-hidden rounded-full bg-white/[0.06]">
        <div className="h-full rounded-full bg-accent/70" style={{ width: `${pct}%` }} />
      </div>
      <span className="num text-[12px] text-muted">{pct}%</span>
    </div>
  );
}

export function StatCard({
  label,
  value,
  sub,
  icon,
  tone = "default",
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  tone?: "default" | "positive" | "negative" | "accent";
}) {
  const valueTone =
    tone === "positive" ? "text-pos" : tone === "negative" ? "text-neg" : tone === "accent" ? "text-accent" : "text-ink";
  return (
    <div className="panel relative overflow-hidden p-4">
      <div className="flex items-start justify-between gap-2">
        <span className="label">{label}</span>
        {icon && <span className="text-faint">{icon}</span>}
      </div>
      <div className={cn("figure mt-2 text-[24px] leading-none", valueTone)}>{value}</div>
      {sub && <div className="mt-2 text-[12px] text-muted">{sub}</div>}
    </div>
  );
}

export function Button({
  children,
  variant = "secondary",
  size = "md",
  className,
  loading,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
  loading?: boolean;
}) {
  const variants = {
    // A disabled primary drops its green so it never reads as the action to take.
    primary: "bg-accent text-[#000000] enabled:hover:bg-accent-light border-accent font-semibold disabled:bg-transparent disabled:text-faint disabled:border-line disabled:font-medium",
    secondary: "bg-raised text-ink enabled:hover:bg-[#24272B] border-line disabled:opacity-50",
    ghost: "bg-transparent text-muted enabled:hover:text-ink enabled:hover:bg-white/[0.04] border-transparent disabled:opacity-50",
    danger: "bg-neg/10 text-neg enabled:hover:bg-neg/15 border-neg/30 disabled:opacity-50",
  };
  const sizes = { sm: "h-8 px-4 text-[12.5px]", md: "h-10 px-5 text-[13.5px]" };
  return (
    <button
      {...props}
      disabled={props.disabled || loading}
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-full border transition-[background-color,color,transform] duration-150 enabled:active:scale-[0.97] disabled:cursor-not-allowed focus-ring",
        variants[variant],
        sizes[size],
        className,
      )}
    >
      {loading && <Loader2 size={14} className="animate-spin" />}
      {children}
    </button>
  );
}

export function IconButton({
  children,
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...props}
      className={cn(
        "inline-flex h-8 w-8 items-center justify-center rounded-full border border-line bg-white/[0.02] text-muted transition-colors hover:bg-white/[0.06] hover:text-ink",
        className,
      )}
    >
      {children}
    </button>
  );
}

export function Field({
  label,
  hint,
  children,
  className,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <label className={cn("block", className)}>
      <span className="label mb-1.5 block">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[12px] text-faint">{hint}</span>}
    </label>
  );
}

const inputClasses =
  "w-full rounded-md border border-line bg-base px-3 py-2 text-[13.5px] text-ink placeholder:text-faint focus-ring transition-colors";

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={cn(inputClasses, props.className)} />;
}

export function Textarea(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={cn(inputClasses, "resize-y leading-relaxed", props.className)} />;
}

export function Select({
  children,
  className,
  ...props
}: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select {...props} className={cn(inputClasses, "select-chevron appearance-none pr-8", className)}>
      {children}
    </select>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
  description,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  description?: string;
}) {
  const id = useId();
  return (
    <div className="flex items-start justify-between gap-4 py-3">
      <div>
        <div id={`${id}-l`} className="text-[13px] text-ink">{label}</div>
        {description && <div id={`${id}-d`} className="mt-0.5 text-[12px] text-muted">{description}</div>}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-labelledby={`${id}-l`}
        aria-describedby={description ? `${id}-d` : undefined}
        onClick={() => onChange(!checked)}
        className={cn(
          "relative mt-0.5 h-5 w-9 shrink-0 rounded-full border transition-colors",
          checked ? "border-accent/50 bg-accent/80" : "border-line bg-white/[0.06]",
        )}
      >
        <span
          className={cn(
            "absolute top-0.5 h-3.5 w-3.5 rounded-full bg-white transition-transform",
            checked ? "translate-x-[18px]" : "translate-x-0.5",
          )}
        />
      </button>
    </div>
  );
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  className,
  panelId,
}: {
  tabs: { value: T; label: string; count?: number }[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
  /** id of the <TabPanel> these tabs control; enables aria-controls / aria-labelledby. */
  panelId?: string;
}) {
  // WAI-ARIA tabs: one tab stop, arrow keys / Home / End move and select.
  function onKey(event: React.KeyboardEvent<HTMLDivElement>) {
    const i = tabs.findIndex((t) => t.value === value);
    const next =
      event.key === "ArrowRight" ? (i + 1) % tabs.length
      : event.key === "ArrowLeft" ? (i - 1 + tabs.length) % tabs.length
      : event.key === "Home" ? 0
      : event.key === "End" ? tabs.length - 1
      : -1;
    if (next < 0) return;
    event.preventDefault();
    onChange(tabs[next].value);
    (event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next])?.focus();
  }
  return (
    <div role="tablist" onKeyDown={onKey} className={cn("flex items-center gap-x-5 overflow-x-auto border-b border-line-soft [scrollbar-width:none]", className)}>
      {tabs.map((tab) => (
        <button
          key={tab.value}
          type="button"
          role="tab"
          id={panelId ? `${panelId}-tab-${tab.value}` : undefined}
          aria-controls={panelId}
          aria-selected={value === tab.value}
          tabIndex={value === tab.value ? 0 : -1}
          onClick={() => onChange(tab.value)}
          className={cn(
            "-mb-px shrink-0 whitespace-nowrap border-b-2 pb-2 pt-1 text-[13px] font-medium transition-colors",
            value === tab.value ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink",
          )}
        >
          {tab.label}
          {tab.count !== undefined && <span className="ml-1.5 text-faint">{tab.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function TabPanel({ id, value, children }: { id: string; value: string; children: ReactNode }) {
  return <div role="tabpanel" id={id} aria-labelledby={`${id}-tab-${value}`} tabIndex={-1} className="outline-none">{children}</div>;
}

export function LoadingBlock({ rows = 4, className }: { rows?: number; className?: string }) {
  return (
    <div role="status" aria-label="Loading" className={cn("space-y-2.5 p-4", className)}>
      {Array.from({ length: rows }).map((_, index) => (
        <div key={index} className="skeleton h-9 rounded-md" />
      ))}
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div role="status" className="flex items-center justify-center gap-3 py-16 text-muted">
      <Loader2 size={18} className="animate-spin text-accent" />
      <span className="text-[13px]">{label ?? "Loading…"}</span>
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-center justify-center gap-3 px-6 py-16 text-center">
      <div className="rounded-full border border-neg/30 bg-neg/10 p-2.5 text-neg">
        <AlertTriangle size={18} />
      </div>
      <div>
        <div className="text-[13px] font-medium text-ink">Something went wrong</div>
        <div className="mt-1 max-w-md text-[12px] text-muted">{message}</div>
      </div>
      {onRetry && (
        <Button size="sm" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}

export function EmptyState({
  title,
  message,
  action,
  icon,
}: {
  title: string;
  message?: string;
  action?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 px-6 py-14 text-center">
      <div className="rounded-full border border-line bg-white/[0.02] p-3 text-faint">{icon ?? <Inbox size={18} />}</div>
      <div>
        <div className="text-[13px] font-medium text-ink">{title}</div>
        {message && <div className="mt-1 max-w-md text-[12px] leading-relaxed text-muted">{message}</div>}
      </div>
      {action}
    </div>
  );
}

export function LinkArrow({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 text-[12px] font-medium text-accent hover:text-accent/80">
      {children}
      <ChevronRight size={13} />
    </span>
  );
}

export function KeyValue({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line-soft py-2.5 last:border-0">
      <span className="text-[12px] text-muted">{label}</span>
      <span className="num text-[12.5px] text-ink">{value}</span>
    </div>
  );
}

// Collapsed methodology notes: present for whoever wants them, out of the way for everyone else.
export function HowItWorks({ steps }: { steps: string[] }) {
  return (
    <details className="group text-[13px]">
      <summary className="inline-flex cursor-pointer list-none items-center gap-1 font-medium text-muted hover:text-ink [&::-webkit-details-marker]:hidden">
        <ChevronRight size={14} className="transition-transform group-open:rotate-90" aria-hidden />
        How this works
      </summary>
      <ol className="mt-2 max-w-[75ch] list-decimal space-y-1 pl-9 leading-relaxed text-muted">
        {steps.map((step) => <li key={step}>{step}</li>)}
      </ol>
    </details>
  );
}
