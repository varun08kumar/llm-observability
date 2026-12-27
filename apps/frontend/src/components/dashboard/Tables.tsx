import { fmt, fmtDuration } from "@/lib/format";
import type { ModelRow, ProviderRow } from "@/lib/types";

interface Row {
  key: string;
  name: string;
  detail?: string;
  requests: number;
  error_rate: number;
  avg_latency_ms: number;
  total_tokens: number;
}

export function ProviderTable({ rows }: { rows: ProviderRow[] }) {
  return <UsageTable heading="Provider" rows={rows.map((r) => ({ ...r, key: r.provider, name: r.provider }))} />;
}

export function ModelTable({ rows }: { rows: ModelRow[] }) {
  return (
    <UsageTable
      heading="Model"
      rows={rows.map((r) => ({ ...r, key: `${r.provider}/${r.model}`, name: r.model, detail: r.provider }))}
    />
  );
}

function UsageTable({ heading, rows }: { heading: string; rows: Row[] }) {
  if (rows.length === 0) {
    return <p className="py-6 text-center text-sm text-zinc-500">No requests in this time range.</p>;
  }
  const most = Math.max(...rows.map((r) => r.total_tokens), 1);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm tabular-nums">
        <thead className="text-xs text-zinc-500 dark:text-zinc-400">
          <tr className="text-right [&>th]:whitespace-nowrap [&>th]:pb-2 [&>th]:pl-4 [&>th]:font-normal">
            <th className="!pl-0 text-left">{heading}</th>
            <th>Requests</th>
            <th>Errors</th>
            <th>Avg time</th>
            <th>Tokens</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key} className="border-t border-zinc-100 text-right dark:border-zinc-800 [&>td]:whitespace-nowrap [&>td]:py-2.5 [&>td]:pl-4">
              <td className="!pl-0 text-left">
                <span translate="no" className="font-medium">{r.name}</span>
                {r.detail && <span className="ml-2 text-xs text-zinc-500">{r.detail}</span>}
                {/* Share of tokens, compared with the busiest row. */}
                <span aria-hidden="true" className="mt-1.5 block h-1 rounded-full" style={{ width: `${(r.total_tokens / most) * 100}%`, background: "var(--series-1)" }} />
              </td>
              <td>{fmt(r.requests)}</td>
              <td className={r.error_rate > 0 ? "text-red-600 dark:text-red-400" : ""}>{(r.error_rate * 100).toFixed(1)}%</td>
              <td>{fmtDuration(r.avg_latency_ms)}</td>
              <td>{fmt(r.total_tokens)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
