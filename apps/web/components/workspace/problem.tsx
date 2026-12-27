"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { usePathname } from "next/navigation";
import type { DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";

/** Under this line of the window, the bar of the page no longer covers anything. */
const BELOW_THE_BAR = 72;

/** What went wrong, with the way out when it is on another page: the plans, or signing in again and coming back. */
export function Problem({ error, className }: { error: DescribedError; className?: string }) {
  const { t } = useI18n();
  const pathname = usePathname();
  const line = React.useRef<HTMLSpanElement>(null);
  // It is said in one place, and the page may have been scrolled past it: a button that seems to do nothing.
  React.useEffect(() => {
    const place = line.current?.getBoundingClientRect();
    if (place && (place.top < BELOW_THE_BAR || place.bottom > window.innerHeight))
      line.current?.scrollIntoView({ block: "center" });
  }, [error]);
  const out =
    error.paywall || error.plans
      ? { href: "/app/billing", label: t("common.seePlans") }
      : error.signIn
        ? { href: `/login?next=${encodeURIComponent(pathname)}`, label: t("common.signInAgain") }
        : null;
  return (
    <span ref={line} role="alert" className={cn("block text-[13px] [overflow-wrap:anywhere]", !error.plans && "text-destructive", className)}>
      {error.message}{" "}
      {out ? (
        <Link href={out.href as Route} className="font-medium underline underline-offset-4">
          {out.label}
        </Link>
      ) : null}
    </span>
  );
}
