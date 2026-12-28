import { Link, useSearchParams } from "react-router-dom";
import { useDashboard } from "@/hooks/useDashboard";
import { LatencyChart, RequestsChart } from "@/components/Charts";
import { Panel, Stats } from "@/components/dashboard/Card";
import { ModelTable, ProviderTable } from "@/components/dashboard/Tables";
import { BackIcon } from "@/components/icons";
import { fmt, fmtDuration } from "@/lib/format";
import { WINDOWS, type WindowKey } from "@/lib/series";

const RANGES = Object.keys(WINDOWS) as WindowKey[];

export function DashboardPage() {
  // The time range lives in the URL, so it survives reload and can be shared.
  const [params, setParams] = useSearchParams();
  const window = RANGES.find((range) => range === params.get("window")) ?? "24h";
  const { data, isLoading, isError } = useDashboard(window);

  return (
    <div className="scroll-thin h-full overflow-y-auto bg-zinc-50 p-4 dark:bg-zinc-950">
      <main className="mx-auto max-w-6xl space-y-4">
        <header className="space-y-3">
          <div className="flex min-h-8 items-center gap-3 pr-28">
            <Link
              to="/"
              className="flex items-center gap-1.5 rounded text-sm text-zinc-500 hover:text-zinc-900 focus-visible:ring-2 focus-visible:ring-zinc-500 dark:text-zinc-400 dark:hover:text-zinc-100"
            >
              <BackIcon />
              Back to chat
            </Link>
          </div>
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h1 className="text-2xl font-semibold tracking-tight">LLM Overview</h1>
              <p className="text-sm text-zinc-500 dark:text-zinc-400">Your model calls · updates every 5&nbsp;seconds</p>
            </div>
            <div role="group" aria-label="Time range" className="flex rounded-lg border border-zinc-200 bg-white p-0.5 dark:border-zinc-800 dark:bg-zinc-900">
              {RANGES.map((range) => (
                <button
                  type="button"
                  aria-pressed={window === range}
                  key={range}
                  onClick={() => setParams({ window: range }, { replace: true })}
                  className={`touch-manipulation rounded-md px-3 py-1 text-sm focus-visible:ring-2 focus-visible:ring-zinc-500 ${
                    window === range
                      ? "bg-zinc-900 font-medium text-white dark:bg-zinc-100 dark:text-zinc-900"
                      : "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
                  }`}
                >
                  {range}
                </button>
              ))}
            </div>
          </div>
        </header>

        {isError && (
          <p role="alert" className="text-red-600 dark:text-red-400">
            Couldn’t load the numbers. Check that the metrics service is running, then reload.
          </p>
        )}
        {isLoading && !data && <p className="text-zinc-500">Loading metrics…</p>}

        {data && (
          <>
            <Stats
              items={[
                { label: "Requests", value: fmt(data.summary.total_requests), sub: `${fmt(data.summary.conversations)} conversations` },
                {
                  label: "Error rate",
                  value: `${(data.summary.error_rate * 100).toFixed(2)}%`,
                  sub: `${fmt(data.summary.total_errors)} failed`,
                  alert: data.summary.error_rate > 0.05,
                },
                { label: "p95 response time", value: fmtDuration(data.summary.p95_latency_ms), sub: `p99 ${fmtDuration(data.summary.p99_latency_ms)}` },
                { label: "Tokens", value: fmt(data.summary.total_tokens), sub: `${fmt(data.tokens?.totals.completion_tokens ?? 0)} in replies` },
              ]}
            />

            {data.summary.total_requests === 0 ? (
              <Panel title="No requests yet">
                <p className="text-sm text-zinc-500">
                  Nothing was sent in this time range. <Link to="/" className="underline">Start a chat</Link> or pick a longer range.
                </p>
              </Panel>
            ) : (
              <>
                <div className="grid gap-4 lg:grid-cols-2">
                  <Panel title="Requests">
                    <RequestsChart data={data.errors} window={window} />
                  </Panel>
                  <Panel title="Response Time">
                    <LatencyChart data={data.latency.series} window={window} />
                  </Panel>
                </div>
                <Panel title="Models">
                  <ModelTable rows={data.models} />
                </Panel>
                <Panel title="Providers">
                  <ProviderTable rows={data.providers} />
                </Panel>
              </>
            )}
          </>
        )}
      </main>
    </div>
  );
}
