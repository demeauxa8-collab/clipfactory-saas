"use client";

import * as React from "react";
import { ApiError, apiFetch } from "@/lib/api";
import { track } from "@/lib/analytics";
import { describeApiError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";

type BillingUrls = { checkout_url?: string; portal_url?: string };

/**
 * Sends the browser to Stripe Checkout or to the customer portal. Navigation
 * uses location.assign after the request: unlike window.open after an await,
 * Safari (iOS included) never blocks it.
 */
export function useBillingRedirect() {
  const { locale, t } = useI18n();
  const [busy, setBusy] = React.useState<null | "checkout" | "portal">(null);
  const [error, setError] = React.useState<string | null>(null);

  async function go(kind: "checkout" | "portal", planCode?: "starter" | "pro") {
    setBusy(kind);
    setError(null);
    void track("upgrade_clicked", { plan_code: planCode, portal: kind === "portal" });
    try {
      const response = await apiFetch<BillingUrls>(
        kind === "portal" ? "/billing/portal" : "/billing/checkout",
        { method: "POST", ...(kind === "checkout" ? { json: { plan_code: planCode, locale } } : {}) },
      );
      const url = kind === "portal" ? response.portal_url : response.checkout_url;
      if (!url) throw new Error("missing_billing_url");
      window.location.assign(url);
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === "payment_received") {
        // Stripe already has this payment: the billing page activates it.
        window.location.assign("/app/billing?status=success");
        return;
      }
      setError(describeApiError(caught, t).message);
      setBusy(null);
    }
  }

  return {
    busy,
    error,
    checkout: (planCode: "starter" | "pro") => go("checkout", planCode),
    portal: () => go("portal"),
  };
}
