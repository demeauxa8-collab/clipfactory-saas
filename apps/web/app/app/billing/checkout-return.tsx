"use client";

import * as React from "react";
import { syncBilling } from "@/components/product/stripe-refresh";
import { ButtonLink, Notice } from "@/components/workspace/parts";
import { WayOut } from "@/components/workspace/problem";
import { useCatchUp } from "@/components/workspace/refresh";
import { Button } from "@/components/workspace/ui/button";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { SITE } from "@/lib/site";

// Stripe sends the buyer back before its webhooks have necessarily reached the
// API: ask the API to read the payment at Stripe now, then ask /me until the
// subscription is live, which it only is once paid and credited. After 45 seconds the page
// says it is late, and keeps asking: a server that restarts takes a few minutes.
const POLL_EVERY_MS = 2_500;
const LATE_AFTER_MS = 45_000;
const POLL_LATE_EVERY_MS = 10_000;

type Me = {
  subscription: { plan_code: string; status: string } | null;
  credits: { balance: number };
};

type ReturnState =
  | { kind: "pending" }
  | { kind: "active"; planCode: string; balance: number }
  | { kind: "timeout"; lastError: DescribedError | null };

export function CheckoutReturn({
  initiallyActive,
  planNames,
  hadTrial,
}: {
  initiallyActive: boolean;
  planNames: Record<string, string>;
  hadTrial: boolean;
}) {
  const { t } = useI18n();
  const [state, setState] = React.useState<ReturnState>({ kind: "pending" });
  // The refreshed page has no trial any more; the sentence about its clips stays.
  const [cameFromTrial] = React.useState(hadTrial);
  // The server already saw the plan when the page opened: Stripe need not be asked.
  const alreadyActive = React.useRef(initiallyActive);

  React.useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const deadline = Date.now() + LATE_AFTER_MS;
    let lastError: DescribedError | null = null;
    let synced = alreadyActive.current;

    async function check() {
      try {
        // Tried again at the next turn until Stripe has the plan; the webhook may win meanwhile.
        synced ||= await syncBilling(controller.signal).then(
          ({ active }) => active,
          () => false,
        );
        const me = await apiFetch<Me>("/me", { signal: controller.signal });
        const live = me.subscription;
        if (live && (live.status === "active" || live.status === "trialing")) {
          if (cancelled) return;
          setState({ kind: "active", planCode: live.plan_code, balance: me.credits.balance });
          return;
        }
        lastError = null;
      } catch (error) {
        // One failed poll is not an answer: keep asking, and past the deadline
        // say what went wrong last.
        if (controller.signal.aborted) return;
        lastError = describeApiError(error, t);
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
  }, [t]);

  // Paid, and the server's part of the page (plan, clips) still shows the account from before.
  useCatchUp(state.kind === "active" && !initiallyActive, "paid");

  // Done: a reload must not start over. Only once the page shows the plan, because a new
  // address cancels the refresh still on its way. The confirmation stays on screen.
  const done = state.kind === "active" && initiallyActive;
  React.useEffect(() => {
    if (done) window.history.replaceState(null, "", window.location.pathname);
  }, [done]);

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
        {t("billing.checkoutReturn.activeBody", { count: state.balance })}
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
        {state.lastError ? (
          <p>
            {state.lastError.message} <WayOut error={state.lastError} />
          </p>
        ) : null}
      </Notice>
    );
  }

  return (
    <Notice role="status" tone="busy" title={t("billing.checkoutReturn.pendingTitle")}>
      {t("billing.checkoutReturn.pendingBody")}
    </Notice>
  );
}
