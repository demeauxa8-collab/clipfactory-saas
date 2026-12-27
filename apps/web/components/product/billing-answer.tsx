"use client";

import type { useBillingRedirect } from "@/components/product/use-billing-redirect";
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
  if (error) {
    return (
      <p role="alert" className={cn("text-[13px] text-destructive", className)}>
        {error}
      </p>
    );
  }
  return (
    <p role="status" className={cn("text-[13px] empty:hidden", className)}>
      {noted ? t("billing.plans.noted") : null}
    </p>
  );
}
