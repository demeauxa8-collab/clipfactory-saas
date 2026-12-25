"use client";

import Link from "next/link";
import { Lock } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { ProductPanel, ProductStatus } from "@/components/product/product-primitives";
import { useBillingRedirect } from "@/components/product/use-billing-redirect";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/lib/i18n/client";
import { formatEuros } from "@/lib/i18n/format";
import styles from "./job-page.module.css";

/** Trial video delivered: the clips play here, the files come with Starter. */
export function UpgradeWall({ plan }: { plan: PaywallPlan }) {
  const { locale, t } = useI18n();
  const billing = useBillingRedirect();

  return (
    <ProductPanel tone="signal" className={styles.upgradeWall} as="div">
      <div className={styles.upgradeCopy}>
        <ProductStatus tone="action">{t("job.upgrade.status")}</ProductStatus>
        <h2>{t("job.upgrade.title")}</h2>
        <p>{t("job.upgrade.body")}</p>
        <p className={styles.upgradeFacts}>
          {t("job.upgrade.facts", {
            credits: plan.credits_per_period,
            minutes: plan.max_video_minutes,
            price: formatEuros(plan.price_eur_cents, locale),
            perMonth: t("common.perMonth"),
          })}
        </p>
      </div>
      <div className={styles.upgradeActions}>
        <Button onClick={() => void billing.checkout(plan.code)} disabled={billing.busy !== null}>
          <Lock aria-hidden="true" />
          {billing.busy ? t("billing.plans.busy") : t("job.upgrade.cta")}
        </Button>
        <Button asChild variant="ghost">
          <Link href="/app/billing">{t("job.upgrade.secondary")}</Link>
        </Button>
        {billing.error ? (
          <p role="alert" className={styles.upgradeError}>
            {billing.error}
          </p>
        ) : null}
      </div>
    </ProductPanel>
  );
}
