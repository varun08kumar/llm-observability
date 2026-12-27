export const SURFACE = "rounded-xl border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900";

export function Stats({ items }: { items: Array<{ label: string; value: string; sub: string; alert?: boolean }> }) {
  return (
    <dl className={`${SURFACE} grid grid-cols-2 gap-px overflow-hidden !bg-zinc-200 md:grid-cols-4 dark:!bg-zinc-800`}>
      {items.map((item) => (
        <div key={item.label} className="min-w-0 bg-white px-5 py-4 dark:bg-zinc-900">
          <dt className="text-xs text-zinc-500 dark:text-zinc-400">{item.label}</dt>
          <dd className={`mt-1 truncate text-3xl font-semibold tracking-tight ${item.alert ? "text-red-600 dark:text-red-400" : ""}`}>
            {item.value}
          </dd>
          <dd className="mt-1 truncate text-xs text-zinc-500 dark:text-zinc-400">{item.sub}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className={`${SURFACE} min-w-0 p-5`}>
      <h2 className="mb-3 text-sm font-medium">{title}</h2>
      {children}
    </section>
  );
}
