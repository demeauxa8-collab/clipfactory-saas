"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, CheckCircle2, LoaderCircle } from "lucide-react";
import { ProductPanel } from "@/components/product/product-primitives";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { SITE } from "@/lib/site";
import styles from "./billing.module.css";

// Stripe sends the buyer back before its webhooks have necessarily reached the
// API: ask the API to read the payment at Stripe now, then ask /me until the
// subscription is live and its credits have arrived. After 45 seconds the page says
// it is late, and keeps asking: a server that restarts takes a few minutes.
const POLL_EVERY_MS = 2_500;
const LATE_AFTER_MS = 45_000;
const POLL_LATE_EVERY_MS = 10_000;

/** Have the API apply what Stripe already knows of this account's payment. */
export function syncBilling(signal?: AbortSignal) {
  return apiFetch<{ active: boolean }>("/billing/sync", { method: "POST", signal });
}

type Me = {
  subscription: { plan_code: string; status: string } | null;
  credits: { balance: number };
};

type ReturnState =
  | { kind: "pending" }
  | { kind: "active"; planCode: string; balance: number }
  | { kind: "timeout"; lastError: string | null };

/**
 * For an account that opened Checkout and has no plan here. It may have paid and left before
 * the activation: without this the page would show it a buy button, as if nothing had happened.
 */
export function LatePayment() {
  const router = useRouter();
  React.useEffect(() => {
    const controller = new AbortController();
    syncBilling(controller.signal).then(
      ({ active }) => (active ? router.refresh() : undefined),
      () => undefined, // nothing to say: the buyer did not ask for anything
    );
    return () => controller.abort();
  }, [router]);
  return null;
}

export function CheckoutReturn({
  initiallyActive,
  planNames,
  planCredits,
  hadTrial,
}: {
  initiallyActive: boolean;
  planNames: Record<string, string>;
  planCredits: Record<string, number>;
  hadTrial: boolean;
}) {
  const { t } = useI18n();
  const router = useRouter();
  const [state, setState] = React.useState<ReturnState>({ kind: "pending" });
  // The refreshed page has no trial any more; the sentence about its clips stays.
  const [cameFromTrial] = React.useState(hadTrial);
  // The server already saw the plan: no refresh needed once /me agrees.
  const refreshOnActive = React.useRef(!initiallyActive);
  // A refresh sends a new (equal) object: depend on its content, not its identity.
  const creditsKey = JSON.stringify(planCredits);

  React.useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const deadline = Date.now() + LATE_AFTER_MS;
    const creditsOf = JSON.parse(creditsKey) as Record<string, number>;
    let lastError: string | null = null;
    let synced = !refreshOnActive.current;

    async function check() {
      try {
        // Tried again at the next turn until Stripe has the plan; the webhook may win meanwhile.
        synced ||= await syncBilling(controller.signal).then(
          ({ active }) => active,
          () => false,
        );
        const me = await apiFetch<Me>("/me", { signal: controller.signal });
        const live = me.subscription;
        const credited = live ? me.credits.balance >= (creditsOf[live.plan_code] ?? 0) : false;
        if (live && credited && (live.status === "active" || live.status === "trialing")) {
          if (cancelled) return;
          setState({ kind: "active", planCode: live.plan_code, balance: me.credits.balance });
          // Re-render the server parts (plan, credits, header chip) once.
          if (refreshOnActive.current) {
            refreshOnActive.current = false;
            router.refresh();
          }
          return;
        }
        lastError = null;
      } catch (error) {
        // One failed poll is not an answer: keep asking, and past the deadline
        // say what went wrong last.
        if (controller.signal.aborted) return;
        lastError = describeApiError(error, t).message;
      }
      if (cancelled) return;
      const late = Date.now() >= deadline;
      if (late) setState({ kind: "timeout", lastError });
      timer = setTimeout(() => void check(), late ? POLL_LATE_EVERY_MS : POLL_EVERY_MS);
    }

    void check();
    return () => {
      cancelled = true;
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [creditsKey, router, t]);

  // Done: a reload must not start over. Only once the page shows the plan, because a new
  // address cancels the refresh still on its way. The confirmation stays on screen.
  const done = state.kind === "active" && initiallyActive;
  React.useEffect(() => {
    if (done) window.history.replaceState(null, "", window.location.pathname);
  }, [done]);

  if (state.kind === "active") {
    return (
      <ProductPanel tone="signal" className={styles.notice} as="div">
        <CheckCircle2 aria-hidden="true" />
        <div role="status">
          <strong>
            {t("billing.checkoutReturn.activeTitle", {
              plan: planNames[state.planCode] ?? state.planCode,
            })}
          </strong>
          <p>
            {t("billing.checkoutReturn.activeBody", {
              credits: t("common.credits", { count: state.balance }),
            })}
            {cameFromTrial ? ` ${t("billing.checkoutReturn.activeTrialClips")}` : null}
          </p>
        </div>
      </ProductPanel>
    );
  }

  if (state.kind === "timeout") {
    return (
      <ProductPanel className={styles.notice} as="div">
        <AlertTriangle aria-hidden="true" />
        <div role="alert">
          <strong>{t("billing.checkoutReturn.timeoutTitle")}</strong>
          <p>{t("billing.checkoutReturn.timeoutBody")}</p>
          {state.lastError ? <p>{state.lastError}</p> : null}
          <div className={styles.noticeAction}>
            <Button size="sm" variant="secondary" onClick={() => window.location.reload()}>
              {t("billing.checkoutReturn.reload")}
            </Button>
            <Button asChild size="sm" variant="link">
              <a href={`mailto:${SITE.contactEmail}`}>
                {t("billing.checkoutReturn.contact", { email: SITE.contactEmail })}
              </a>
            </Button>
          </div>
        </div>
      </ProductPanel>
    );
  }

  return (
    <ProductPanel tone="signal" className={styles.notice} as="div">
      <LoaderCircle aria-hidden="true" className={styles.spinner} />
      <div role="status" aria-live="polite">
        <strong>{t("billing.checkoutReturn.pendingTitle")}</strong>
        <p>{t("billing.checkoutReturn.pendingBody")}</p>
      </div>
    </ProductPanel>
  );
}
