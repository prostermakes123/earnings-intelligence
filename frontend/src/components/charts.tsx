import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fmtScore } from "../lib/format";

export interface TrendSeries {
  key: string;
  name: string;
  color: string;
}

const axisStyle = { fill: "#9BA0A6", fontSize: 11, fontFamily: "IBM Plex Sans, sans-serif" };

export function ChartTooltip({ active, payload, label, formatter }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-line bg-[#1A1C1F]/95 px-3 py-2 shadow-xl backdrop-blur">
      <div className="mb-1.5 text-[12px] font-medium text-muted">{label}</div>
      <div className="space-y-1">
        {payload.map((item: any) => (
          <div key={item.dataKey ?? item.name} className="flex items-center justify-between gap-4 text-[12px]">
            <span className="flex items-center gap-1.5 text-muted">
              <span className="h-1.5 w-1.5 rounded-full" style={{ background: item.color ?? item.fill }} />
              {item.name}
            </span>
            <span className="num font-medium text-ink">
              {formatter ? formatter(item.value, item) : fmtScore(item.value)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function TrendChart({
  data,
  series,
  xKey = "label",
  height = 260,
  yDomain = [-1, 1],
  formatter,
  showZero = true,
  tickFormatter,
}: {
  data: Record<string, any>[];
  series: TrendSeries[];
  xKey?: string;
  height?: number;
  yDomain?: [number | "auto", number | "auto"];
  formatter?: (value: any, item: any) => string;
  showZero?: boolean;
  tickFormatter?: (value: any) => string;
}) {
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
          <CartesianGrid stroke="#1A1C1F" strokeDasharray="3 4" vertical={false} />
          <XAxis
            dataKey={xKey}
            tick={axisStyle}
            axisLine={false}
            tickLine={false}
            interval="preserveStartEnd"
            minTickGap={18}
            tickFormatter={tickFormatter}
          />
          <YAxis tick={axisStyle} axisLine={false} tickLine={false} domain={yDomain} width={54} tickFormatter={(v) => Number(v).toFixed(1)} />
          <Tooltip content={<ChartTooltip formatter={formatter} />} cursor={{ stroke: "#2E3236", strokeDasharray: "3 3" }} />
          {showZero && <ReferenceLine y={0} stroke="#3A3E43" strokeDasharray="2 3" />}
          {series.map((item) => (
            <Line
              key={item.key}
              type="monotone"
              dataKey={item.key}
              name={item.name}
              stroke={item.color}
              strokeWidth={1.9}
              dot={{ r: 2.4, strokeWidth: 0, fill: item.color }}
              activeDot={{ r: 4, strokeWidth: 0, fill: item.color }}
              connectNulls
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function DistributionChart({
  positive,
  neutral,
  negative,
  height = 190,
}: {
  positive: number;
  neutral: number;
  negative: number;
  height?: number;
}) {
  const data = [
    { name: "Positive", value: positive, color: "#00C805" },
    { name: "Neutral", value: neutral, color: "#9EA3A8" },
    { name: "Negative", value: negative, color: "#FF5000" },
  ];
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, left: -22, bottom: 0 }}>
          <CartesianGrid stroke="#1A1C1F" strokeDasharray="3 4" vertical={false} />
          <XAxis dataKey="name" tick={axisStyle} axisLine={false} tickLine={false} />
          <YAxis tick={axisStyle} axisLine={false} tickLine={false} allowDecimals={false} width={46} />
          <Tooltip content={<ChartTooltip formatter={(value: any) => `${value} segments`} />} cursor={{ fill: "rgba(255,255,255,0.03)" }} />
          <Bar dataKey="value" name="Segments" radius={[4, 4, 0, 0]} maxBarSize={64}>
            {data.map((entry) => (
              <Cell key={entry.name} fill={entry.color} fillOpacity={0.85} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function PriceChart({
  prices,
  height = 220,
}: {
  prices: { date: string; close: number }[];
  height?: number;
}) {
  const data = prices.map((row) => ({ label: row.date.slice(0, 7), value: row.close, date: row.date }));
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
          <defs>
            <linearGradient id="priceFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#00C805" stopOpacity={0.22} />
              <stop offset="100%" stopColor="#00C805" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke="#1A1C1F" strokeDasharray="3 4" vertical={false} />
          <XAxis dataKey="label" tick={axisStyle} axisLine={false} tickLine={false} minTickGap={40} />
          <YAxis tick={axisStyle} axisLine={false} tickLine={false} width={58} domain={["auto", "auto"]} tickFormatter={(v) => `$${Number(v).toFixed(0)}`} />
          <Tooltip content={<ChartTooltip formatter={(value: any) => `$${Number(value).toFixed(2)}`} />} />
          <Area type="monotone" dataKey="value" name="Close" stroke="#00C805" strokeWidth={1.8} fill="url(#priceFill)" />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export function Sparkline({
  values,
  width = 108,
  height = 30,
  positive,
}: {
  values: number[];
  width?: number;
  height?: number;
  positive?: boolean;
}) {
  if (values.length < 2) {
    return <div style={{ width, height }} className="rounded bg-white/[0.02]" />;
  }
  const min = Math.min(...values, -0.01);
  const max = Math.max(...values, 0.01);
  const range = max - min || 1;
  const points = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * (width - 4) + 2;
      const y = height - 3 - ((value - min) / range) * (height - 6);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const rising = values[values.length - 1] >= values[0];
  const color = positive ?? rising ? "#00C805" : "#FF5000";
  return (
    <svg width={width} height={height} className="overflow-visible">
      <line x1="0" x2={width} y1={height - 3 - ((0 - min) / range) * (height - 6)} y2={height - 3 - ((0 - min) / range) * (height - 6)} stroke="#26292D" strokeDasharray="2 3" />
      <polyline points={points} fill="none" stroke={color} strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}
