"use client";

import Link from "next/link";
import type { Route } from "next";
import { usePathname } from "next/navigation";
import type { DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";

/** What went wrong, with the way out when it is on another page: the plans, or signing in again and coming back. */
export function Problem({ error, className }: { error: DescribedError; className?: string }) {
  const { t } = useI18n();
  const pathname = usePathname();
  const out =
    error.paywall || error.plans
      ? { href: "/app/billing", label: t("common.seePlans") }
      : error.signIn
        ? { href: `/login?next=${encodeURIComponent(pathname)}`, label: t("common.signInAgain") }
        : null;
  return (
    <span role="alert" className={cn("block text-[13px]", !error.plans && "text-destructive", className)}>
      {error.message}{" "}
      {out ? (
        <Link href={out.href as Route} className="font-medium underline underline-offset-4">
          {out.label}
        </Link>
      ) : null}
    </span>
  );
}
