import Link from "next/link";
import type { Route } from "next";
import { cn } from "@/lib/utils";

export type Counter = {
  label: string;
  value: number;
  sub: string;
  href: string;
  /** Set on the ones that filter the clips. */
  active?: boolean;
};

/** The numbers of a campaign, each one leading to what it counts. */
export function Counters({ label, items }: { label: string; items: Counter[] }) {
  return (
    <nav
      aria-label={label}
      className="grid grid-cols-4 overflow-hidden rounded-md border border-border bg-surface max-md:grid-cols-2"
    >
      {items.map((item, index) => (
        <Link
          key={item.label}
          href={item.href as Route}
          scroll={item.href.includes("#")}
          aria-current={item.active ? "true" : undefined}
          className={cn(
            "min-w-0 border-border px-4 py-3 outline-none transition-colors duration-150 not-first:border-l hover:bg-background focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
            "max-md:nth-3:border-l-0 max-md:nth-[n+3]:border-t",
            item.active && "shadow-[inset_0_-2px_0_var(--color-primary)]",
          )}
        >
          <span className="block truncate text-[13px] text-muted-foreground">{item.label}</span>
          <span
            className={cn(
              "mt-0.5 block text-[20px] leading-tight font-semibold tracking-[-0.01em] tabular-nums",
              item.active && index > 0 && "text-primary",
            )}
          >
            {item.value}
          </span>
          <span className="block truncate text-[12px] text-muted-foreground">{item.sub}</span>
        </Link>
      ))}
    </nav>
  );
}
