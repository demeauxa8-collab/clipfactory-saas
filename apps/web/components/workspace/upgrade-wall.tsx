"use client";

import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { useBillingRedirect } from "@/components/product/use-billing-redirect";
import { ButtonLink } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { useI18n } from "@/lib/i18n/client";
import { formatEuros } from "@/lib/i18n/format";

/** Trial video delivered: the clips play here, the files come with Starter. */
export function UpgradeWall({ plan }: { plan: PaywallPlan }) {
  const { locale, t } = useI18n();
  const billing = useBillingRedirect();

  return (
    <section
      aria-labelledby="upgrade-wall"
      className="flex flex-wrap items-center gap-x-8 gap-y-4 rounded-md border border-primary/25 bg-primary-soft p-5 max-md:p-4"
    >
      <div className="min-w-0 flex-1 basis-80">
        <h2 id="upgrade-wall" className="text-[17px] leading-snug font-semibold tracking-[-0.01em]">
          {t("job.upgrade.title")}
        </h2>
        <p className="mt-1 max-w-[68ch] text-[14px] leading-relaxed">{t("job.upgrade.body")}</p>
        <p className="mt-1 text-[13px] text-muted-foreground">
          {t("job.upgrade.facts", {
            credits: plan.credits_per_period,
            minutes: plan.max_video_minutes,
            price: formatEuros(plan.price_eur_cents, locale),
            perMonth: t("common.perMonth"),
          })}
        </p>
      </div>
      <div className="max-md:w-full">
        <div className="flex flex-wrap gap-2">
          <Button size="lg" className="max-md:flex-1" onClick={() => void billing.checkout(plan.code)} disabled={billing.busy !== null}>
            {billing.busy ? t("billing.plans.busy") : t("job.upgrade.cta")}
          </Button>
          <ButtonLink href="/app/billing" size="lg" variant="ghost">
            {t("job.upgrade.secondary")}
          </ButtonLink>
        </div>
        {billing.error ? (
          <p role="alert" className="mt-2 max-w-[40ch] text-[13px] text-destructive">
            {billing.error}
          </p>
        ) : null}
      </div>
    </section>
  );
}
