"use client";

import * as React from "react";
import { useRouter } from "next/navigation";

import {
  ProductCheck,
  ProductCheckList,
  ProductStatus,
} from "@/components/product/product-primitives";
import { useBillingRedirect } from "@/components/product/use-billing-redirect";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import type { PaywallReason } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { formatEuros } from "@/lib/i18n/format";

import styles from "./paywall-dialog.module.css";

export type { PaywallReason };

/** The plan the dialog offers, read from plan_definitions by the page. */
export type PaywallPlan = {
  code: "starter" | "pro";
  name: string;
  price_eur_cents: number;
  credits_per_period: number;
  max_video_minutes: number;
  max_clips_per_video: number;
};

export type PaywallSourceContext =
  | string
  | {
      title: string;
      detail?: string;
    };

export interface PaywallDialogProps {
  reason: PaywallReason;
  plan: PaywallPlan;
  /** Either a trigger element, or open/onOpenChange to open it from code. */
  trigger?: React.ReactElement;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  sourceContext?: PaywallSourceContext;
  availableCredits?: number;
  requiredCredits?: number;
}

const TONES: Record<PaywallReason, "action" | "warning" | "danger"> = {
  no_subscription: "action",
  trial_used: "action",
  upgrade_required: "action",
  insufficient_credits: "warning",
  past_due: "danger",
};

// Billing problems go to the billing page (portal); everything else to Checkout.
const OPENS_BILLING: ReadonlySet<PaywallReason> = new Set(["insufficient_credits", "past_due"]);

export function PaywallDialog({
  reason,
  plan,
  trigger,
  open,
  onOpenChange,
  sourceContext,
  availableCredits,
  requiredCredits,
}: PaywallDialogProps) {
  const { locale, t } = useI18n();
  const router = useRouter();
  const billing = useBillingRedirect();
  const actionRef = React.useRef<HTMLButtonElement>(null);
  const copy = `paywall.reasons.${reason}` as const;
  const source =
    typeof sourceContext === "string" ? { title: sourceContext } : sourceContext;
  const numbers = new Intl.NumberFormat(locale);
  const hasCreditContext =
    typeof availableCredits === "number" || typeof requiredCredits === "number";

  function continueToPlan() {
    if (OPENS_BILLING.has(reason)) {
      router.push("/app/billing");
      return;
    }
    void billing.checkout(plan.code);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {trigger ? <DialogTrigger asChild>{trigger}</DialogTrigger> : null}
      <DialogContent
        className={styles.dialog}
        closeLabel={t("common.close")}
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          actionRef.current?.focus();
        }}
      >
        <div className={styles.layout}>
          <section className={styles.main}>
            <div className={styles.status}>
              <ProductStatus tone={TONES[reason]}>{t(`${copy}.status`)}</ProductStatus>
            </div>

            <DialogTitle className={styles.title}>{t(`${copy}.title`)}</DialogTitle>
            <DialogDescription className={styles.description}>
              {t(`${copy}.description`, { clips: plan.max_clips_per_video })}
            </DialogDescription>

            {source || hasCreditContext ? (
              <div className={styles.source}>
                {source ? (
                  <>
                    <p className={styles.sourceLabel}>{t("paywall.readyLabel")}</p>
                    <p className={styles.sourceTitle}>{source.title}</p>
                    {source.detail ? (
                      <p className={styles.sourceDetail}>{source.detail}</p>
                    ) : null}
                  </>
                ) : null}
                {hasCreditContext ? (
                  <div className={styles.creditGrid} aria-label={t("paywall.creditsLabel")}>
                    <div>
                      <span>{t("paywall.available")}</span>
                      <strong>
                        {typeof availableCredits === "number"
                          ? numbers.format(availableCredits)
                          : "—"}
                      </strong>
                    </div>
                    <div>
                      <span>{t("paywall.required")}</span>
                      <strong>
                        {typeof requiredCredits === "number"
                          ? numbers.format(requiredCredits)
                          : "—"}
                      </strong>
                    </div>
                  </div>
                ) : null}
              </div>
            ) : null}
          </section>

          <aside className={styles.plan} aria-label={t("paywall.planAria", { plan: plan.name })}>
            <div>
              <p className={styles.planLabel}>{t("paywall.planLabel")}</p>
              <div className={styles.planHead}>
                <p className={styles.planName}>{plan.name}</p>
                <p className={styles.price}>
                  {formatEuros(plan.price_eur_cents, locale)} <span>{t("common.perMonth")}</span>
                </p>
              </div>

              <div className={styles.checks}>
                <ProductCheckList>
                  <ProductCheck>
                    {t("billing.plans.credits", { credits: plan.credits_per_period })}
                  </ProductCheck>
                  <ProductCheck>
                    {t("billing.plans.minutes", { minutes: plan.max_video_minutes })}
                  </ProductCheck>
                  <ProductCheck>
                    {t("billing.plans.clips", { clips: plan.max_clips_per_video })}
                  </ProductCheck>
                  <ProductCheck>{t("billing.plans.download")}</ProductCheck>
                </ProductCheckList>
              </div>
            </div>

            <div className={styles.actions}>
              <Button
                ref={actionRef}
                size="lg"
                type="button"
                onClick={continueToPlan}
                disabled={billing.busy !== null}
              >
                {billing.busy ? t("billing.plans.busy") : t(`${copy}.action`)}
              </Button>
              <DialogClose asChild>
                <Button variant="ghost" type="button">
                  {t("common.notNow")}
                </Button>
              </DialogClose>
              {billing.error ? (
                <p className={styles.error} role="alert">
                  {billing.error}
                </p>
              ) : null}
              <p className={styles.support}>{t(`${copy}.support`)}</p>
            </div>
          </aside>
        </div>
      </DialogContent>
    </Dialog>
  );
}
