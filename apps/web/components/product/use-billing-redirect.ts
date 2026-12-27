"use client";

import * as React from "react";
import { useReport } from "@/components/workspace/use-report";
import { LIVE } from "@/content/launch";
import { PLANS } from "@/content/plans";
import { ApiError, apiFetch } from "@/lib/api";
import { track } from "@/lib/analytics";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";

type BillingUrls = { checkout_url?: string; portal_url?: string };
type PlanCode = "starter" | "pro";

/** Nobody can pay for this plan yet: no payment account, no price, or a Stripe that refuses us. */
const NOT_OPEN: ReadonlySet<string | undefined> = new Set([
  "billing_unavailable",
  "plan_unavailable",
  "billing_provider_unavailable",
]);

/**
 * Sends the browser to Stripe Checkout or to the customer portal. Navigation
 * uses location.assign after the request: unlike window.open after an await,
 * Safari (iOS included) never blocks it.
 *
 * Before payments open, the same button says "tell me when": it leaves us a line,
 * so that whoever wanted to pay is written to. It still asks for the checkout first,
 * which is how the first purchase is tried on the real site.
 */
export function useBillingRedirect() {
  const { locale, t } = useI18n();
  const report = useReport();
  const [busy, setBusy] = React.useState<null | "checkout" | "portal">(null);
  const [error, setError] = React.useState<DescribedError | null>(null);
  const [noted, setNoted] = React.useState(false);
  const off = busy !== null || noted;

  async function open(kind: "checkout" | "portal", planCode?: PlanCode) {
    const response = await apiFetch<BillingUrls>(
      kind === "portal" ? "/billing/portal" : "/billing/checkout",
      { method: "POST", ...(kind === "checkout" ? { json: { plan_code: planCode, locale } } : {}) },
    );
    const url = kind === "portal" ? response.portal_url : response.checkout_url;
    if (!url) throw new Error("missing_billing_url");
    window.location.assign(url);
  }

  async function go(kind: "checkout" | "portal", planCode?: PlanCode) {
    if (off) return;
    setBusy(kind);
    setError(null);
    void track("upgrade_clicked", { plan_code: planCode, portal: kind === "portal" });
    try {
      await open(kind, planCode);
    } catch (caught) {
      const code = caught instanceof ApiError ? caught.code : undefined;
      if (code === "payment_received") {
        // Stripe already has this payment: the billing page activates it.
        window.location.assign("/app/billing?status=success");
        return;
      }
      const closed = !LIVE.payments && NOT_OPEN.has(code);
      setError(closed && planCode ? await leaveWish(planCode) : describeApiError(caught, t));
      setBusy(null);
    }
  }

  /** What went wrong, or null: the line has reached us. */
  async function leaveWish(planCode: PlanCode): Promise<DescribedError | null> {
    try {
      await report(t("billing.plans.wish", { plan: PLANS[planCode].name }));
      setNoted(true);
      return null;
    } catch (caught) {
      return describeApiError(caught, t);
    }
  }

  return {
    busy,
    /** Nothing more to press. For `aria-disabled`: a button turned off for good would drop the keyboard. */
    off,
    error,
    /** The line of whoever wants to be told has reached us. */
    noted,
    checkout: (planCode: PlanCode) => go("checkout", planCode),
    portal: () => go("portal"),
  };
}
