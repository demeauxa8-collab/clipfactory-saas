"use client";

import * as React from "react";
import { useRefresh } from "@/components/workspace/refresh";
import { apiFetch } from "@/lib/api";

/** Have the API apply what Stripe knows of this account. */
export function syncBilling(signal?: AbortSignal) {
  return apiFetch<{ active: boolean; changed: boolean }>("/billing/sync", {
    method: "POST",
    signal,
  });
}

/**
 * Reads the account at Stripe when the page opens. A payment, a new card or a cancellation made
 * there may not have reached us yet, and the page would show a buy button to someone who paid.
 */
export function StripeRefresh() {
  const refresh = useRefresh();
  React.useEffect(() => {
    const controller = new AbortController();
    syncBilling(controller.signal).then(
      ({ changed }) => (changed ? refresh() : undefined),
      () => undefined, // nothing to say: the visitor did not ask for anything
    );
    return () => controller.abort();
  }, [refresh]);
  return null;
}
