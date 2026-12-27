import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmtDuration } from "@/lib/format";
import { fillBuckets, WINDOWS, type WindowKey } from "@/lib/series";
import type { ErrorPoint, LatencyPoint } from "@/lib/types";

function timeFormat(window: WindowKey) {
  const long = WINDOWS[window].span > 86400;
  const format = new Intl.DateTimeFormat(
    undefined,
    long ? { day: "numeric", month: "short" } : { hour: "2-digit", minute: "2-digit" },
  );
  return (time: number) => format.format(time);
}

const axis = { tickLine: false, axisLine: false, tick: { fill: "var(--axis)", fontSize: 11 } } as const;
const tooltip = {
  contentStyle: { background: "var(--tooltip)", border: "1px solid var(--grid)", borderRadius: 8, fontSize: 12 },
  itemStyle: { color: "inherit", padding: 0 },
} as const;

export function RequestsChart({ data, window }: { data: ErrorPoint[]; window: WindowKey }) {
  const format = timeFormat(window);
  const points = fillBuckets(data, window).map(({ time, row }) => ({
    time,
    succeeded: row ? row.total - row.errors : 0,
    failed: row?.errors ?? 0,
  }));
  return (
    <Figure
      label="Requests over time, split into succeeded and failed"
      columns={["Succeeded", "Failed"]}
      rows={points.filter((p) => p.succeeded || p.failed).map((p) => [format(p.time), p.succeeded, p.failed])}
      legend={[["Succeeded", "var(--series-1)"], ["Failed", "var(--critical)"]]}
    >
      <BarChart data={points} margin={{ top: 8, right: 4, bottom: 0, left: 0 }} barCategoryGap={2}>
        <CartesianGrid vertical={false} stroke="var(--grid)" />
        <XAxis dataKey="time" tickFormatter={format} minTickGap={32} {...axis} />
        <YAxis allowDecimals={false} width={32} {...axis} />
        <Tooltip labelFormatter={format} cursor={{ fill: "var(--grid)", opacity: 0.4 }} {...tooltip} />
        <Bar dataKey="succeeded" name="Succeeded" stackId="r" fill="var(--series-1)" maxBarSize={24} isAnimationActive={false} />
        <Bar dataKey="failed" name="Failed" stackId="r" fill="var(--critical)" maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
      </BarChart>
    </Figure>
  );
}

const LATENCY = [
  ["avg_ms", "Average", "var(--series-1)"],
  ["p95_ms", "p95", "var(--series-2)"],
  ["p99_ms", "p99", "var(--series-3)"],
] as const;

export function LatencyChart({ data, window }: { data: LatencyPoint[]; window: WindowKey }) {
  const format = timeFormat(window);
  // A quiet bucket has no latency at all, so it stays empty rather than zero.
  const points = fillBuckets(data, window).map(({ time, row }) => ({ time, ...row }));
  return (
    <Figure
      label="Response time over time: average, 95th and 99th percentile"
      columns={LATENCY.map(([, name]) => name)}
      rows={data.map((d) => [format(Date.parse(d.bucket)), ...LATENCY.map(([key]) => fmtDuration(d[key]))])}
      legend={LATENCY.map(([, name, color]) => [name, color])}
    >
      <LineChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
        <CartesianGrid vertical={false} stroke="var(--grid)" />
        <XAxis dataKey="time" tickFormatter={format} minTickGap={32} {...axis} />
        <YAxis tickFormatter={fmtDuration} width={56} {...axis} />
        <Tooltip labelFormatter={format} formatter={(value) => fmtDuration(Number(value))} {...tooltip} />
        {/* Drawn last-to-first: when the three are equal, the average stays visible. */}
        {[...LATENCY].reverse().map(([key, name, color]) => (
          <Line key={key} dataKey={key} name={name} stroke={color} strokeWidth={2} dot={{ r: 4, fill: color, strokeWidth: 0 }} isAnimationActive={false} />
        ))}
      </LineChart>
    </Figure>
  );
}

function Figure({
  label,
  legend,
  columns,
  rows,
  children,
}: {
  label: string;
  legend: ReadonlyArray<readonly [string, string]>;
  columns: string[];
  rows: Array<Array<string | number>>;
  children: React.ReactElement;
}) {
  return (
    <figure aria-label={label}>
      <ul className="mb-2 flex flex-wrap gap-4 text-xs text-zinc-500 dark:text-zinc-400">
        {legend.map(([name, color]) => (
          <li key={name} className="flex items-center gap-1.5">
            <span aria-hidden="true" className="h-2 w-2 rounded-full" style={{ background: color }} />
            {name}
          </li>
        ))}
      </ul>
      <ResponsiveContainer width="100%" height={220}>
        {children}
      </ResponsiveContainer>
      <div className="sr-only">
        <table>
          <caption>{label}</caption>
          <thead>
            <tr>
              <th>Time</th>
              {columns.map((c) => <th key={c}>{c}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row[0]}>
                {row.map((cell, i) => <td key={i}>{cell}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}
