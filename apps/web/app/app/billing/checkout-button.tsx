"use client";

import type * as React from "react";
import { useBillingRedirect } from "@/components/product/use-billing-redirect";
import { Button } from "@/components/workspace/ui/button";
import { useI18n } from "@/lib/i18n/client";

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
        className={portal ? "max-md:w-full" : "w-full"}
        onClick={() => void (portal ? billing.portal() : billing.checkout(planCode ?? "starter"))}
        disabled={billing.busy !== null}
      >
        {billing.busy ? t(portal ? "billing.manage.busy" : "billing.plans.busy") : label}
      </Button>
      {billing.error ? (
        <p role="alert" className="mt-2 text-[13px] text-destructive">
          {billing.error}
        </p>
      ) : null}
    </div>
  );
}
