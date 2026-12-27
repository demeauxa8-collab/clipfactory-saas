"use client";

import type { useBillingRedirect } from "@/components/product/use-billing-redirect";
import { Problem } from "@/components/workspace/problem";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";

/** What came of the button of a plan when the page did not leave for Stripe. */
export function BillingAnswer({
  billing: { error, noted },
  narrow = false,
  className,
}: {
  billing: Pick<ReturnType<typeof useBillingRedirect>, "error" | "noted">;
  /** Under a button of the table of plans: a column holds a few words, not a sentence. */
  narrow?: boolean;
  className?: string;
}) {
  const { t } = useI18n();
  if (error) return <Problem error={error} className={className} />;
  return (
    // Always there, even empty: a screen reader only reads a line that was waiting for its words.
    <p role="status" className={cn("text-[13px]", className, !noted && "mt-0")}>
      {noted ? (
        <>
          {t("billing.plans.noted")}{" "}
          <span className={narrow ? "max-lg:sr-only" : undefined}>{t("billing.plans.notedHow")}</span>
        </>
      ) : null}
    </p>
  );
}
