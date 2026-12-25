"use client";

import { useBillingRedirect } from "@/components/product/use-billing-redirect";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/lib/i18n/client";
import styles from "./billing.module.css";

export function CheckoutButton({
  planCode,
  label,
  portal = false,
  variant = "primary",
}: {
  planCode?: "starter" | "pro";
  label: string;
  portal?: boolean;
  variant?: "primary" | "secondary";
}) {
  const { t } = useI18n();
  const billing = useBillingRedirect();

  return (
    <div className={styles.checkoutButton}>
      <Button
        variant={variant}
        onClick={() => void (portal ? billing.portal() : billing.checkout(planCode ?? "starter"))}
        disabled={billing.busy !== null}
      >
        {billing.busy
          ? t(portal ? "billing.account.portalBusy" : "billing.plans.busy")
          : label}
      </Button>
      {billing.error ? (
        <p role="alert" className={styles.checkoutError}>
          {billing.error}
        </p>
      ) : null}
    </div>
  );
}
