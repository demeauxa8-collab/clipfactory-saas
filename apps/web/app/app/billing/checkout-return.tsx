"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { ButtonLink, Notice } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { apiFetch } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { SITE } from "@/lib/site";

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
  // The refresh below turns a trial account into a paid one: remember what it was.
  const [cameFromTrial] = React.useState(hadTrial);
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
          // The address keeps ?status=success: rewriting it here cancels the refresh, and
          // the page would go on offering plans to someone who just bought one.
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
      <Notice
        role="status"
        tone="ok"
        title={t("billing.checkoutReturn.activeTitle", {
          plan: planNames[state.planCode] ?? state.planCode,
        })}
        action={
          <ButtonLink href="/app" size="sm">
            {t(cameFromTrial ? "ws.billing.toClips" : "ws.fault.missingAction")}
          </ButtonLink>
        }
      >
        {t("billing.checkoutReturn.activeBody", {
          credits: t("common.credits", { count: state.balance }),
        })}
        {cameFromTrial ? ` ${t("billing.checkoutReturn.activeTrialClips")}` : null}
      </Notice>
    );
  }

  if (state.kind === "timeout") {
    return (
      <Notice
        role="alert"
        title={t("billing.checkoutReturn.timeoutTitle")}
        action={
          <>
            <Button size="sm" variant="outline" onClick={() => window.location.reload()}>
              {t("billing.checkoutReturn.reload")}
            </Button>
            <Button asChild size="sm" variant="link">
              <a href={`mailto:${SITE.contactEmail}`}>
                {t("billing.checkoutReturn.contact", { email: SITE.contactEmail })}
              </a>
            </Button>
          </>
        }
      >
        <p>{t("billing.checkoutReturn.timeoutBody")}</p>
        {state.lastError ? <p>{state.lastError}</p> : null}
      </Notice>
    );
  }

  return (
    <Notice role="status" tone="busy" title={t("billing.checkoutReturn.pendingTitle")}>
      {t("billing.checkoutReturn.pendingBody")}
    </Notice>
  );
}
