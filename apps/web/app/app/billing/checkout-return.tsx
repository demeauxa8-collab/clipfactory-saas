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
// API. Ask /me until the subscription is live and its credits have arrived
// (they come with the paid invoice, a separate webhook), for 45 seconds at most.
const POLL_EVERY_MS = 2_500;
const GIVE_UP_AFTER_MS = 45_000;

type Me = {
  subscription: { plan_code: string; status: string } | null;
  credits: { balance: number };
};

type ReturnState =
  | { kind: "pending" }
  | { kind: "active"; planCode: string; balance: number }
  | { kind: "timeout"; lastError: string | null };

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
  // The server already saw the plan: no refresh needed once /me agrees.
  const refreshOnActive = React.useRef(!initiallyActive);
  // A refresh sends a new (equal) object: depend on its content, not its identity.
  const creditsKey = JSON.stringify(planCredits);

  React.useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const deadline = Date.now() + GIVE_UP_AFTER_MS;
    const creditsOf = JSON.parse(creditsKey) as Record<string, number>;
    let lastError: string | null = null;

    async function check() {
      try {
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
          // Done: a reload must not start over. The confirmation stays on screen.
          window.history.replaceState(null, "", window.location.pathname);
          return;
        }
        lastError = null;
      } catch (error) {
        // One failed poll is not an answer: keep asking until the deadline,
        // then say what went wrong last.
        if (controller.signal.aborted) return;
        lastError = describeApiError(error, t).message;
      }
      if (cancelled) return;
      if (Date.now() >= deadline) {
        setState({ kind: "timeout", lastError });
        return;
      }
      timer = setTimeout(() => void check(), POLL_EVERY_MS);
    }

    void check();
    return () => {
      cancelled = true;
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [creditsKey, router, t]);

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
            {hadTrial ? ` ${t("billing.checkoutReturn.activeTrialClips")}` : null}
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
