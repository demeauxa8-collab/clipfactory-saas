import Link from "next/link";
import type { Route } from "next";
import { cn } from "@/lib/utils";

/** The same things seen another way, each view with how much it holds. */
export function ViewTabs({
  label,
  items,
}: {
  label: string;
  items: Array<{ label: string; count: number; href: string; active: boolean }>;
}) {
  return (
    <nav aria-label={label} className="flex gap-6 overflow-x-auto border-b border-border [scrollbar-width:none]">
      {items.map((item) => (
        <Link
          key={item.label}
          href={item.href as Route}
          scroll={false}
          aria-current={item.active ? "page" : undefined}
          className={cn(
            "-mb-px flex h-11 shrink-0 items-center gap-2 rounded-t-sm border-b-2 text-[15px] outline-none transition-colors duration-150 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
            item.active
              ? "border-primary font-semibold"
              : "border-transparent text-muted-foreground hover:text-foreground",
          )}
        >
          {item.label}
          <span className="font-normal text-muted-foreground tabular-nums">{item.count}</span>
        </Link>
      ))}
    </nav>
  );
}
