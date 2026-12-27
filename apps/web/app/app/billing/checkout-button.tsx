"use client";

import type * as React from "react";
import { BillingAnswer } from "@/components/product/billing-answer";
import { useBillingRedirect } from "@/components/product/use-billing-redirect";
import { Button } from "@/components/workspace/ui/button";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";

export function CheckoutButton({
  planCode,
  label,
  portal = false,
  variant = "default",
}: {
  planCode?: "starter" | "pro";
  label: React.ReactNode;
  portal?: boolean;
  variant?: "default" | "outline";
}) {
  const { t } = useI18n();
  const billing = useBillingRedirect();

  return (
    <div>
      <Button
        size="lg"
        variant={variant}
        className={cn("aria-disabled:opacity-50", portal ? "max-md:w-full" : "w-full")}
        onClick={() => void (portal ? billing.portal() : billing.checkout(planCode ?? "starter"))}
        aria-disabled={billing.off}
      >
        {billing.busy ? t(portal ? "billing.manage.busy" : "billing.plans.busy") : label}
      </Button>
      <BillingAnswer billing={billing} narrow={!portal} className="mt-2" />
    </div>
  );
}
