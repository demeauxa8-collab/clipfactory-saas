import Link from "next/link";
import { AlertTriangle, CreditCard, Play, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  ProductCheck,
  ProductCheckList,
  ProductPageIntro,
  ProductPanel,
  ProductSectionTitle,
  ProductStatus,
} from "@/components/product/product-primitives";
import { StripeRefresh } from "@/components/product/stripe-refresh";
import type { Locale } from "@/lib/i18n/config";
import { formatDate, formatEuros } from "@/lib/i18n/format";
import type { Translator } from "@/lib/i18n/translate";
import { SITE } from "@/lib/site";
import {
  billingState,
  purchasablePlans,
  type BillingState,
  type LiveSubscription,
  type PlanRow,
  type TrialRow,
} from "./billing-state";
import { CheckoutButton } from "./checkout-button";
import { CheckoutReturn } from "./checkout-return";
import styles from "./billing.module.css";

export type BillingContentProps = {
  t: Translator;
  locale: Locale;
  checkoutStatus?: string;
  subscription: LiveSubscription | null;
  trial: TrialRow | null;
  plans: PlanRow[];
  balance: number;
  hadSubscription: boolean;
  /** Opened Stripe Checkout at least once, whatever came of it. */
  openedCheckout: boolean;
  canOpenPortal: boolean;
  loadError: boolean;
};

export function BillingContent(props: BillingContentProps) {
  const { t, locale, checkoutStatus, balance, canOpenPortal, loadError } = props;
  const state = billingState(props);
  const offers = purchasablePlans(props.plans);
  const planNames = Object.fromEntries(props.plans.map((plan) => [plan.code, plan.name]));
  const planCredits = Object.fromEntries(
    props.plans.map((plan) => [plan.code, plan.credits_per_period]),
  );
  // Just back from a payment not applied here yet: offering the plans again would invite
  // a second one, and the trial's plan and credits would deny the first.
  const activating =
    checkoutStatus === "success" && (state.kind === "trial" || state.kind === "none");
  const showsOffers = !activating && (state.kind === "trial" || state.kind === "none");
  // Without a plan to use (trial spent, no plan, plan ended), buying is the
  // page's job: plans come first.
  const plansFirst = state.kind === "none" || (state.kind === "trial" && state.used);
  const offersSection = showsOffers ? (
    <section className={styles.plans} aria-labelledby="billing-plans">
      <h2 id="billing-plans" className={styles.plansTitle}>
        {t("billing.plans.title")}
      </h2>
      <div className={styles.planGrid}>
        {offers.map((plan) => (
          <PlanCard key={plan.code} plan={plan} t={t} locale={locale} />
        ))}
      </div>
      <div className={styles.planNotes}>
        <p>
          <ShieldCheck aria-hidden="true" /> {t("billing.plans.secure")}
        </p>
        <p>{t("billing.plans.invoice")}</p>
      </div>
    </section>
  ) : null;

  return (
    <div className="cf-page cf-page--narrow">
      <ProductPageIntro
        eyebrow={t("billing.eyebrow")}
        title={
          activating
            ? t("billing.titleActive")
            : state.kind === "trial"
              ? t("billing.titleTrial")
              : state.kind === "none"
                ? t("billing.titleNone")
                : t("billing.titleActive")
        }
        description={
          activating
            ? t("billing.descriptionActive")
            : state.kind === "trial"
              ? t("billing.descriptionTrial")
              : state.kind === "none"
                ? t("billing.descriptionNone")
                : t("billing.descriptionActive")
        }
        actions={activating ? undefined : <StateStatus state={state} t={t} locale={locale} />}
      />

      {checkoutStatus === "success" ? (
        <CheckoutReturn
          initiallyActive={
            state.kind === "paid" && balance >= (planCredits[state.subscription.plan_code] ?? 0)
          }
          planNames={planNames}
          planCredits={planCredits}
          hadTrial={props.trial !== null}
        />
      ) : props.openedCheckout ? (
        <StripeRefresh />
      ) : null}
      {checkoutStatus === "cancel" ? (
        <ProductPanel className={styles.notice}>
          <AlertTriangle aria-hidden="true" />
          <div>
            <strong>{t("billing.checkoutReturn.cancelTitle")}</strong>
            <p>{t("billing.checkoutReturn.cancelBody")}</p>
          </div>
        </ProductPanel>
      ) : null}
      {loadError ? (
        <ProductPanel tone="signal" className={styles.notice}>
          <AlertTriangle aria-hidden="true" />
          <div>
            <strong>{t("billing.loadError")}</strong>
          </div>
        </ProductPanel>
      ) : null}
      {state.kind === "past_due" ? (
        <ProductPanel tone="signal" className={styles.notice} as="div">
          <AlertTriangle aria-hidden="true" />
          <div>
            <strong>{t("billing.pastDue.title")}</strong>
            <p>{t("billing.pastDue.body")}</p>
          </div>
        </ProductPanel>
      ) : null}
      {state.kind === "none" && state.ended ? (
        <ProductPanel className={styles.notice} as="div">
          <AlertTriangle aria-hidden="true" />
          <div>
            <strong>{t("billing.ended.title")}</strong>
            <p>{t("billing.ended.body")}</p>
          </div>
        </ProductPanel>
      ) : null}

      {plansFirst ? offersSection : null}
      {activating ? null : state.kind !== "none" ? (
        <div className={styles.ledgerGrid}>
          <CurrentPlan state={state} balance={balance} t={t} locale={locale} />
          {state.kind === "trial" ? (
            <ProductPanel className={styles.accountPanel}>
              <Play aria-hidden="true" />
              <h2>{t("billing.trial.panelTitle")}</h2>
              <p>{state.used ? t("billing.trial.used") : t("billing.trial.unused")}</p>
              {state.used ? null : (
                <div className={styles.accountAction}>
                  <Button asChild variant="secondary">
                    <Link href="/app">{t("billing.trial.unusedAction")}</Link>
                  </Button>
                </div>
              )}
            </ProductPanel>
          ) : (
            <AccountPanel
              t={t}
              canOpenPortal={canOpenPortal}
              offersPro={
                state.subscription.plan_code === "starter" &&
                offers.some((plan) => plan.code === "pro" && plan.ready)
              }
            />
          )}
        </div>
      ) : canOpenPortal ? (
        <div className={styles.accountRow}>
          <AccountPanel t={t} canOpenPortal offersPro={false} />
        </div>
      ) : null}

      {plansFirst ? null : offersSection}
    </div>
  );
}

function StateStatus({
  state,
  t,
  locale,
}: {
  state: BillingState;
  t: Translator;
  locale: Locale;
}) {
  if (state.kind === "trial") {
    return (
      <ProductStatus tone={state.used ? "warning" : "action"}>
        {state.used ? t("billing.status.trialUsed") : t("billing.status.trial")}
      </ProductStatus>
    );
  }
  if (state.kind === "past_due") {
    return <ProductStatus tone="danger">{t("billing.status.past_due")}</ProductStatus>;
  }
  if (state.kind === "paid") {
    const { subscription } = state;
    if (subscription.cancel_at_period_end && subscription.current_period_end) {
      return (
        <ProductStatus tone="warning">
          {t("billing.status.canceling", {
            date: formatDate(subscription.current_period_end, locale),
          })}
        </ProductStatus>
      );
    }
    return <ProductStatus tone="success">{t("billing.status.active")}</ProductStatus>;
  }
  return null;
}

function CurrentPlan({
  state,
  balance,
  t,
  locale,
}: {
  state: Exclude<BillingState, { kind: "none" }>;
  balance: number;
  t: Translator;
  locale: Locale;
}) {
  const plan = state.plan;
  const periodCredits = plan?.credits_per_period ?? 0;
  const ratio = periodCredits > 0 ? Math.max(0, Math.min(1, balance / periodCredits)) : 0;
  const subscription = state.kind === "trial" ? null : state.subscription;
  const name = state.kind === "trial" ? t("billing.plan.trialName") : (plan?.name ?? "—");
  const period = subscription
    ? subscription.current_period_end
      ? t(subscription.cancel_at_period_end ? "billing.plan.ends" : "billing.plan.renews", {
          date: formatDate(subscription.current_period_end, locale),
        })
      : t("billing.plan.syncing")
    : undefined;

  return (
    <ProductPanel className={styles.ledgerMain}>
      <ProductSectionTitle eyebrow={t("paywall.planLabel")} title={name} description={period} />
      <div className={styles.creditLedger}>
        <div className={styles.creditNumber}>
          <span>{t("billing.plan.creditsLabel")}</span>
          <strong>{new Intl.NumberFormat(locale).format(balance)}</strong>
          {periodCredits > 0 ? (
            <small>
              {t(state.kind === "trial" ? "billing.plan.creditsTrial" : "billing.plan.creditsOf", {
                credits: periodCredits,
              })}
            </small>
          ) : null}
        </div>
        <div className={styles.creditMeter} aria-hidden="true">
          <span style={{ transform: `scaleX(${ratio})` }} />
        </div>
      </div>
      {plan ? (
        <dl className={styles.planFacts}>
          <div>
            <dt>{t("billing.plan.factVideo")}</dt>
            <dd>{t("billing.plan.minutesValue", { count: plan.max_video_minutes })}</dd>
          </div>
          <div>
            <dt>{t("billing.plan.factClips")}</dt>
            <dd>{t("billing.plan.upTo", { count: plan.max_clips_per_video })}</dd>
          </div>
          <div>
            <dt>{t("billing.plan.factSeries")}</dt>
            <dd>
              {plan.max_series_sources > 1
                ? t("billing.plan.upTo", { count: plan.max_series_sources })
                : "1"}
            </dd>
          </div>
        </dl>
      ) : null}
    </ProductPanel>
  );
}

function AccountPanel({
  t,
  canOpenPortal,
  offersPro,
}: {
  t: Translator;
  canOpenPortal: boolean;
  offersPro: boolean;
}) {
  return (
    <ProductPanel className={styles.accountPanel}>
      <CreditCard aria-hidden="true" />
      <h2>{t("billing.account.title")}</h2>
      <p>{t("billing.account.body")}</p>
      {offersPro ? <p>{t("billing.account.upgradeHint")}</p> : null}
      {canOpenPortal ? (
        <div className={styles.accountAction}>
          <CheckoutButton portal label={t("billing.account.portal")} variant="secondary" />
        </div>
      ) : null}
      <p className={styles.accountNote}>{t("billing.account.cancelHint")}</p>
    </ProductPanel>
  );
}

function PlanCard({
  plan,
  t,
  locale,
}: {
  plan: PlanRow & { ready: boolean };
  t: Translator;
  locale: Locale;
}) {
  const recommended = plan.code === "starter";
  return (
    <ProductPanel
      as="article"
      tone={recommended ? "paper" : "default"}
      className={styles.planCard}
    >
      <div className={styles.planCardHead}>
        <h3>{plan.name}</h3>
        {recommended ? <span className={styles.recommended}>{t("billing.plans.recommended")}</span> : null}
      </div>
      <p className={styles.planPrice}>
        <strong>{formatEuros(plan.price_eur_cents, locale)}</strong>
        <span>{t("common.perMonth")}</span>
      </p>
      <ProductCheckList>
        <ProductCheck>{t("billing.plans.credits", { credits: plan.credits_per_period })}</ProductCheck>
        <ProductCheck>{t("billing.plans.minutes", { minutes: plan.max_video_minutes })}</ProductCheck>
        <ProductCheck>{t("billing.plans.clips", { clips: plan.max_clips_per_video })}</ProductCheck>
        <ProductCheck>
          {plan.max_series_sources > 1
            ? t("billing.plans.series", { count: plan.max_series_sources })
            : t("billing.plans.single")}
        </ProductCheck>
        <ProductCheck>{t("billing.plans.download")}</ProductCheck>
      </ProductCheckList>
      <div className={styles.planAction}>
        {plan.ready ? (
          <CheckoutButton
            planCode={plan.code as "starter" | "pro"}
            label={t("billing.plans.choose", { plan: plan.name })}
            variant={recommended ? "primary" : "secondary"}
          />
        ) : (
          <p className={styles.planSoon}>
            {t("billing.plans.soon")} ·{" "}
            <a href={`mailto:${SITE.contactEmail}?subject=${encodeURIComponent(plan.name)}`}>
              {t("billing.plans.soonHint")}
            </a>
          </p>
        )}
      </div>
    </ProductPanel>
  );
}
