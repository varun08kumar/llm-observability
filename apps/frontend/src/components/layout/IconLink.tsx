import { NavLink } from "react-router-dom";

export function IconLink({ to, title, children }: { to: string; title: string; children: React.ReactNode }) {
  return (
    <NavLink
      to={to}
      end
      title={title}
      aria-label={title}
      className={({ isActive }) =>
        `grid h-8 w-8 place-items-center rounded-lg border transition-colors focus-visible:ring-2 focus-visible:ring-brand-600 ${
          isActive
            ? "border-zinc-900 bg-zinc-900 text-white dark:border-zinc-100 dark:bg-zinc-100 dark:text-zinc-900"
            : "border-zinc-200 text-zinc-500 hover:bg-zinc-100 dark:border-zinc-800 dark:text-zinc-400 dark:hover:bg-zinc-900"
        }`
      }
    >
      {children}
    </NavLink>
  );
}
