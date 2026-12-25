import { StripeRefresh } from "@/components/product/stripe-refresh";
import { Badge, ButtonLink, Notice, PageTitle } from "@/components/workspace/parts";
import type { Locale } from "@/lib/i18n/config";
import { formatDate, formatEuros } from "@/lib/i18n/format";
import type { Translator } from "@/lib/i18n/translate";
import { cn } from "@/lib/utils";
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

export type BillingContentProps = {
  t: Translator;
  locale: Locale;
  checkoutStatus?: string;
  subscription: LiveSubscription | null;
  trial: TrialRow | null;
  plans: PlanRow[];
  /** null when it could not be read. */
  balance: number | null;
  hadSubscription: boolean;
  /** Opened Stripe Checkout at least once, whatever came of it. */
  openedCheckout: boolean;
  canOpenPortal: boolean;
  loadError: boolean;
};

export function BillingContent(props: BillingContentProps) {
  const { t, locale, checkoutStatus, balance, canOpenPortal, loadError } = props;
  const state = billingState(props);
  // A plan that cannot be bought yet is not shown.
  const offers = purchasablePlans(props.plans).filter((plan) => plan.ready);
  const planNames = Object.fromEntries(props.plans.map((plan) => [plan.code, plan.name]));
  // Just back from a payment not applied here yet: offering the plans again would invite
  // a second one, and the trial's plan and credits would deny the first.
  const activating =
    checkoutStatus === "success" && (state.kind === "trial" || state.kind === "none");
  const copy = activating || state.kind === "paid" || state.kind === "past_due"
    ? "Active"
    : state.kind === "trial"
      ? "Trial"
      : "None";
  // Without a plan to use (trial spent, no plan, plan ended), buying is the
  // page's job: plans come first.
  const plansFirst = state.kind === "none" || (state.kind === "trial" && state.used);
  // After a failed read, "no plan" may be wrong: never sell a second subscription on it.
  const plans =
    !loadError && !activating && (state.kind === "trial" || state.kind === "none") ? (
      <Plans offers={offers} t={t} locale={locale} />
    ) : null;

  return (
    <div className="space-y-6">
      <PageTitle
        title={t(loadError ? "billing.metaTitle" : `billing.title${copy}`)}
        status={loadError || activating ? null : <StateBadge state={state} t={t} locale={locale} />}
        meta={loadError ? null : t(`billing.description${copy}`)}
      />

      {checkoutStatus === "success" ? (
        <CheckoutReturn
          initiallyActive={state.kind === "paid"}
          planNames={planNames}
          hadTrial={props.trial !== null}
        />
      ) : props.openedCheckout ? (
        <StripeRefresh />
      ) : null}
      {checkoutStatus === "cancel" ? (
        <Notice title={t("billing.checkoutReturn.cancelTitle")}>{t("billing.checkoutReturn.cancelBody")}</Notice>
      ) : null}
      {loadError ? <Notice role="alert" tone="bad" title={t("billing.loadError")} /> : null}
      {state.kind === "past_due" ? (
        <Notice
          tone="bad"
          title={t("billing.pastDue.title")}
          action={canOpenPortal ? <CheckoutButton portal label={t("ws.notice.past_due.action")} /> : null}
        >
          {t("billing.pastDue.body")}
        </Notice>
      ) : null}
      {!loadError && state.kind === "none" && state.ended ? (
        <Notice title={t("billing.ended.title")}>{t("billing.ended.body")}</Notice>
      ) : null}

      {plansFirst ? plans : null}
      {state.kind !== "none" && !activating ? (
        <CurrentPlan state={state} balance={balance} t={t} locale={locale} />
      ) : null}
      {state.kind === "trial" && !state.used && !activating ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-surface p-5 max-md:p-4">
          <p className="min-w-0 flex-1 basis-60 text-[14px]">{t("billing.trial.unused")}</p>
          <ButtonLink href="/app" variant="outline" size="lg">
            {t("billing.trial.unusedAction")}
          </ButtonLink>
        </div>
      ) : null}
      {plansFirst ? null : plans}
      {canOpenPortal ? (
        <Portal
          t={t}
          active={state.kind === "paid"}
          offersPro={
            state.kind === "paid" &&
            state.subscription.plan_code === "starter" &&
            offers.some((plan) => plan.code === "pro")
          }
        />
      ) : null}
    </div>
  );
}

function StateBadge({ state, t, locale }: { state: BillingState; t: Translator; locale: Locale }) {
  if (state.kind === "trial")
    return state.used ? (
      <Badge tone="wait">{t("billing.status.trialUsed")}</Badge>
    ) : (
      <Badge tone="active">{t("billing.status.trial")}</Badge>
    );
  if (state.kind === "past_due") return <Badge tone="bad">{t("billing.status.past_due")}</Badge>;
  if (state.kind === "none") return null;
  const { cancel_at_period_end, current_period_end } = state.subscription;
  return cancel_at_period_end && current_period_end ? (
    <Badge tone="wait">
      {t("billing.status.canceling", { date: formatDate(current_period_end, locale) })}
    </Badge>
  ) : (
    <Badge tone="ok">{t("billing.status.active")}</Badge>
  );
}

function CurrentPlan({
  state,
  balance,
  t,
  locale,
}: {
  state: Exclude<BillingState, { kind: "none" }>;
  balance: number | null;
  t: Translator;
  locale: Locale;
}) {
  const plan = state.plan;
  const credits = plan?.credits_per_period ?? 0;
  const subscription = state.kind === "trial" ? null : state.subscription;
  // A payment is late: its renewal date is behind us, and the notice says what to do.
  const period = subscription && state.kind !== "past_due"
    ? subscription.current_period_end
      ? t(subscription.cancel_at_period_end ? "billing.plan.ends" : "billing.plan.renews", {
          date: formatDate(subscription.current_period_end, locale),
        })
      : t("billing.plan.syncing")
    : null;
  const facts = plan
    ? [
        { label: t("billing.plan.factVideo"), value: t("billing.plan.minutesValue", { count: plan.max_video_minutes }) },
        { label: t("billing.plan.factClips"), value: t("billing.plan.upTo", { count: plan.max_clips_per_video }) },
        {
          label: t("billing.plan.factSeries"),
          value: plan.max_series_sources > 1 ? t("billing.plan.upTo", { count: plan.max_series_sources }) : "1",
        },
      ]
    : [];

  return (
    <section aria-labelledby="billing-current" className="rounded-md border border-border bg-surface">
      <div className="p-5 max-md:p-4">
        <h2 id="billing-current" className="text-[17px] font-semibold tracking-[-0.01em]">
          {state.kind === "trial" ? t("billing.plan.trialName") : (plan?.name ?? "–")}
        </h2>
        {period ? <p className="mt-0.5 text-[14px] text-muted-foreground">{period}</p> : null}
        {balance !== null ? (
          <div className="mt-4">
            <p className="text-[14px]">
              {t("billing.plan.creditsLabel")}{" "}
              <span className="font-semibold tabular-nums">{new Intl.NumberFormat(locale).format(balance)}</span>
              {credits > 0 && balance <= credits ? (
                <span className="text-muted-foreground">
                  {" "}
                  {t(state.kind === "trial" ? "billing.plan.creditsTrial" : "billing.plan.creditsOf", { credits })}
                </span>
              ) : null}
            </p>
            {credits > 0 ? (
              <div aria-hidden="true" className="mt-2 h-1.5 bg-track">
                <div
                  className="h-full bg-primary"
                  style={{ width: `${Math.max(0, Math.min(1, balance / credits)) * 100}%` }}
                />
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
      {facts.length ? (
        <dl className="divide-y divide-border border-t border-border text-[14px]">
          {facts.map((fact) => (
            <div key={fact.label} className="flex justify-between gap-4 px-5 py-2.5 max-md:px-4">
              <dt className="text-muted-foreground">{fact.label}</dt>
              <dd className="font-medium tabular-nums">{fact.value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </section>
  );
}

/** One column per plan; subgrid keeps the same fact on the same line. */
function Plans({
  offers,
  t,
  locale,
}: {
  offers: ReturnType<typeof purchasablePlans>;
  t: Translator;
  locale: Locale;
}) {
  if (offers.length === 0) return null;
  const several = offers.length > 1;
  return (
    <section aria-labelledby="billing-plans">
      <h2 id="billing-plans" className="mb-3 text-[17px] font-semibold tracking-[-0.01em]">
        {t("billing.plans.title")}
      </h2>
      <div className={cn("grid gap-4", several ? "md:grid-cols-2" : "max-w-[432px]")}>
        {offers.map((plan) => {
          const recommended = several && plan.code === "starter";
          return (
            <article
              key={plan.code}
              className={cn(
                "row-span-8 grid grid-rows-subgrid gap-0 rounded-md border bg-surface p-5 max-md:p-4",
                recommended ? "border-primary" : "border-border",
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-[15px] font-semibold">{plan.name}</h3>
                {recommended ? <Badge tone="active">{t("billing.plans.recommended")}</Badge> : null}
              </div>
              <p className="pt-1 pb-3">
                <span className="text-[28px] font-semibold tracking-[-0.02em]">
                  {formatEuros(plan.price_eur_cents, locale)}
                </span>{" "}
                <span className="text-[14px] text-muted-foreground">{t("common.perMonth")}</span>
              </p>
              {[
                t("billing.plans.credits", { credits: plan.credits_per_period }),
                t("billing.plans.minutes", { minutes: plan.max_video_minutes }),
                t("billing.plans.clips", { clips: plan.max_clips_per_video }),
                plan.max_series_sources > 1
                  ? t("billing.plans.series", { count: plan.max_series_sources })
                  : t("billing.plans.single"),
                t("billing.plans.download"),
              ].map((line) => (
                <p key={line} className="border-t border-border py-2.5 text-[14px]">
                  {line}
                </p>
              ))}
              <div className="pt-3">
                <CheckoutButton
                  planCode={plan.code as "starter" | "pro"}
                  label={t("billing.plans.choose", { plan: plan.name })}
                  variant={!several || recommended ? "default" : "outline"}
                />
              </div>
            </article>
          );
        })}
      </div>
      <p className="mt-3 max-w-[68ch] text-[13px] leading-relaxed text-muted-foreground">
        {t("billing.plans.secure")} {t("billing.plans.invoice")}
      </p>
    </section>
  );
}

function Portal({ t, active, offersPro }: { t: Translator; active: boolean; offersPro: boolean }) {
  return (
    <section
      aria-labelledby="billing-portal"
      className="flex flex-wrap items-start gap-x-8 gap-y-4 rounded-md border border-border bg-surface p-5 max-md:p-4"
    >
      <div className="min-w-0 flex-1 basis-72 space-y-1 text-[14px] leading-relaxed">
        <h2 id="billing-portal" className="text-[15px] font-semibold">
          {t("billing.account.title")}
        </h2>
        <p className="text-muted-foreground">{t("billing.account.body")}</p>
        {offersPro ? <p className="text-muted-foreground">{t("billing.account.upgradeHint")}</p> : null}
        {active ? <p className="text-muted-foreground">{t("billing.account.cancelHint")}</p> : null}
      </div>
      <CheckoutButton portal label={t("billing.account.portal")} variant="outline" />
    </section>
  );
}
