"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { CheckIcon } from "lucide-react";
import { useBillingRedirect } from "@/components/product/use-billing-redirect";
import { Button } from "@/components/workspace/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/workspace/ui/dialog";
import type { PaywallReason } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { formatEuros } from "@/lib/i18n/format";
import { shortSource } from "@/lib/workspace/video";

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

// Billing problems go to the billing page (portal); everything else to Checkout.
const OPENS_BILLING: ReadonlySet<PaywallReason> = new Set(["insufficient_credits", "past_due"]);

export function PaywallDialog({
  reason,
  plan,
  open,
  onOpenChange,
  sourceContext,
  availableCredits,
}: {
  reason: PaywallReason;
  plan: PaywallPlan;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Link of the video the person was about to launch. */
  sourceContext?: string;
  availableCredits?: number;
}) {
  const { locale, t } = useI18n();
  const router = useRouter();
  const billing = useBillingRedirect();
  const actionRef = React.useRef<HTMLButtonElement>(null);
  const copy = `paywall.reasons.${reason}` as const;
  const opensBilling = OPENS_BILLING.has(reason);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        closeLabel={t("common.close")}
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          actionRef.current?.focus();
        }}
      >
        <DialogTitle className="text-[20px]">{t(`${copy}.title`)}</DialogTitle>
        <DialogDescription className="mt-2">
          {t(`${copy}.description`, { clips: plan.max_clips_per_video })}
        </DialogDescription>

        {sourceContext || availableCredits !== undefined ? (
          <dl className="mt-4 space-y-1 text-[14px]">
            {sourceContext ? (
              <div className="flex gap-2">
                <dt className="shrink-0 text-muted-foreground">{t("paywall.readyLabel")}</dt>
                <dd className="min-w-0 truncate font-medium">{shortSource(sourceContext)}</dd>
              </div>
            ) : null}
            {availableCredits !== undefined ? (
              <div className="flex gap-2">
                <dt className="text-muted-foreground">{t("billing.plan.creditsLabel")}</dt>
                <dd className="font-medium tabular-nums">{availableCredits}</dd>
              </div>
            ) : null}
          </dl>
        ) : null}

        {/* A plan is only shown when the button leads to buying it. */}
        {opensBilling ? null : (
          <section
            aria-label={t("paywall.planAria", { plan: plan.name })}
            className="mt-5 rounded-md border border-border bg-background p-4"
          >
            <p className="flex items-baseline justify-between gap-3">
              <span className="text-[15px] font-semibold">{plan.name}</span>
              <span>
                <span className="text-[20px] font-semibold tracking-[-0.01em]">
                  {formatEuros(plan.price_eur_cents, locale)}
                </span>{" "}
                <span className="text-muted-foreground">{t("common.perMonth")}</span>
              </span>
            </p>
            <ul className="mt-3 space-y-1.5 text-[14px]">
              {[
                t("billing.plans.credits", { credits: plan.credits_per_period }),
                t("billing.plans.minutes", { minutes: plan.max_video_minutes }),
                t("billing.plans.clips", { clips: plan.max_clips_per_video }),
                t("billing.plans.download"),
              ].map((line) => (
                <li key={line} className="flex gap-2">
                  <CheckIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" />
                  {line}
                </li>
              ))}
            </ul>
          </section>
        )}

        <div className="mt-5 flex flex-wrap gap-2 max-md:flex-col">
          <Button
            ref={actionRef}
            size="lg"
            onClick={() => {
              if (opensBilling) router.push("/app/billing");
              else void billing.checkout(plan.code);
            }}
            disabled={billing.busy !== null}
          >
            {billing.busy ? t("billing.plans.busy") : t(`${copy}.action`)}
          </Button>
          <DialogClose asChild>
            <Button variant="ghost" size="lg">
              {t("common.notNow")}
            </Button>
          </DialogClose>
        </div>
        {billing.error ? (
          <p className="mt-3 text-[14px] text-destructive" role="alert">
            {billing.error}
          </p>
        ) : null}
        <p className="mt-3 text-[13px] text-muted-foreground">{t(`${copy}.support`)}{" "}
          {opensBilling ? null : (
            <Link
              href="/app/billing"
              onClick={() => onOpenChange(false)}
              className="rounded-sm text-foreground underline underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {t("job.upgrade.secondary")}
            </Link>
          )}
        </p>
      </DialogContent>
    </Dialog>
  );
}
