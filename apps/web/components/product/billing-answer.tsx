"use client";

import type { useBillingRedirect } from "@/components/product/use-billing-redirect";
import { Problem } from "@/components/workspace/problem";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";

/** What came of the button of a plan when the page did not leave for Stripe. */
export function BillingAnswer({
  billing: { error, noted },
  className,
}: {
  billing: Pick<ReturnType<typeof useBillingRedirect>, "error" | "noted">;
  className?: string;
}) {
  const { t } = useI18n();
  if (error) return <Problem error={error} className={className} />;
  return (
    // Always there, even empty: a screen reader only reads a line that was waiting for its words.
    <p role="status" className={cn("text-[13px]", className, !noted && "mt-0")}>
      {noted ? t("billing.plans.noted") : null}
    </p>
  );
}
