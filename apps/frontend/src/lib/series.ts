// Bucket width for each time range, matching metrics-service/app/window.py.
export const WINDOWS = {
  "15m": { span: 15 * 60, bucket: 60 },
  "1h": { span: 3600, bucket: 120 },
  "6h": { span: 6 * 3600, bucket: 900 },
  "24h": { span: 86400, bucket: 3600 },
  "7d": { span: 7 * 86400, bucket: 6 * 3600 },
  "30d": { span: 30 * 86400, bucket: 86400 },
} as const;

export type WindowKey = keyof typeof WINDOWS;

/**
 * The server only returns buckets that had requests. This returns every bucket
 * in the range, so quiet periods show as empty instead of being joined over.
 */
export function fillBuckets<T extends { bucket: string }>(
  rows: T[],
  window: WindowKey,
  now = Date.now(),
): Array<{ time: number; row?: T }> {
  const { span, bucket } = WINDOWS[window];
  const width = bucket * 1000;
  const byTime = new Map(rows.map((row) => [new Date(row.bucket).getTime(), row]));
  const last = Math.floor(now / width) * width;
  const first = Math.floor((now - span * 1000) / width) * width;
  const filled = [];
  for (let time = first; time <= last; time += width) {
    filled.push({ time, row: byTime.get(time) });
  }
  return filled;
}
