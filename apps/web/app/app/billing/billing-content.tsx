import type { ReactNode } from "react";
import { StripeRefresh } from "@/components/product/stripe-refresh";
import { Badge, ButtonLink, Notice, PageTitle } from "@/components/workspace/parts";
import { LIVE } from "@/content/launch";
import type { Locale } from "@/lib/i18n/config";
import { formatDate, formatEuros, formatLength } from "@/lib/i18n/format";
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
  // a second one, and the trial's plan and clips would deny the first.
  const activating = checkoutStatus === "success" && (state.kind === "trial" || state.kind === "none");
  const page = activating || state.kind === "paid" || state.kind === "past_due" ? "active" : pageOf(state);
  // After a failed read, "no plan" may be wrong: never sell a second subscription on it.
  const sells = !loadError && page !== "active" && offers.length > 0;

  return (
    <div className="space-y-8">
      <PageTitle
        title={t(loadError ? "billing.metaTitle" : `billing.${page}.title`)}
        status={loadError || activating ? null : <StateBadge state={state} t={t} locale={locale} />}
        meta={loadError || page === "active" ? null : t(`billing.${page}.lead`)}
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
          title={t("ws.notice.past_due.title")}
          action={canOpenPortal ? <CheckoutButton portal label={t("ws.notice.past_due.action")} /> : null}
        >
          {t("ws.notice.past_due.body")}
        </Notice>
      ) : null}

      {!activating && (page === "active" || page === "trial") && state.kind !== "none" ? (
        <CurrentPlan state={state} balance={balance} t={t} locale={locale} />
      ) : null}
      {sells ? <Plans offers={offers} heading={page === "trial"} t={t} locale={locale} /> : null}
      {canOpenPortal ? (
        <Manage state={state} pro={offers.find((plan) => plan.code === "pro")} t={t} locale={locale} />
      ) : null}
    </div>
  );
}

/** Without a paid plan, what the page is for: the free video, or choosing a plan. */
function pageOf(state: Extract<BillingState, { kind: "trial" | "none" }>) {
  if (state.kind === "none") return state.ended ? "ended" : "none";
  return state.used ? "trialUsed" : "trial";
}

function StateBadge({ state, t, locale }: { state: BillingState; t: Translator; locale: Locale }) {
  if (state.kind === "past_due") return <Badge tone="bad">{t("billing.status.past_due")}</Badge>;
  if (state.kind !== "paid") return null;
  const { cancel_at_period_end, current_period_end } = state.subscription;
  return cancel_at_period_end && current_period_end ? (
    <Badge tone="wait">
      {t("billing.status.canceling", { date: formatDate(current_period_end, locale) })}
    </Badge>
  ) : (
    <Badge tone="ok">{t("billing.status.active")}</Badge>
  );
}

/** What is left, when more comes, and what the plan allows. After @uiarc/usage-meter. */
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
  const { plan } = state;
  const clips = plan?.credits_per_period ?? 0;
  const subscription = state.kind === "trial" ? null : state.subscription;
  const date = subscription?.current_period_end ? formatDate(subscription.current_period_end, locale) : null;
  const ending = subscription?.cancel_at_period_end ?? false;
  // A payment is late: its date is behind us, and the notice says what to do.
  const next =
    state.kind !== "paid"
      ? null
      : !date
        ? t("billing.plan.syncing")
        : t(ending ? "billing.plan.ends" : "billing.plan.renews", { count: clips, date });
  const facts = plan
    ? [
        subscription && {
          label: t("billing.plan.name"),
          value: `${plan.name}, ${formatEuros(plan.price_eur_cents, locale)} ${t("common.perMonth")}`,
        },
        state.kind === "paid" && date !== null && !ending && { label: t("billing.plan.nextPayment"), value: date },
        {
          label: t("billing.plans.rows.length"),
          value: t("common.atMost", { length: formatLength(plan.max_video_minutes * 60) }),
        },
        {
          label: t("billing.plan.perVideo"),
          // A trial has fewer clips than one video may give.
          value: t("billing.plan.perVideoValue", { count: Math.min(plan.max_clips_per_video, clips) }),
        },
        plan.max_series_sources > 1 && {
          label: t("billing.plans.rows.inTurn"),
          value: plan.max_series_sources,
        },
      ].filter((fact) => fact !== null && fact !== false)
    : [];

  return (
    <section aria-label={t("billing.plan.label")} className="rounded-xl border border-border bg-surface">
      <div className="p-5 max-md:p-4">
        {balance !== null ? (
          <>
            <p className="text-[28px] leading-tight font-semibold tracking-[-0.02em]">
              {t("ws.shell.left", { count: balance })}{" "}
              {balance < clips ? (
                <span className="text-[17px] font-normal tracking-normal text-muted-foreground">
                  {t("billing.plan.outOf", { total: clips })}
                </span>
              ) : null}
            </p>
            <ClipFrames left={balance} total={Math.max(balance, clips)} />
          </>
        ) : null}
        {next ? (
          <p className="mt-3 text-[14px]">
            {next} {state.kind === "paid" && date && !ending && balance ? t("billing.plan.kept") : null}
          </p>
        ) : null}
        {state.kind === "trial" ? (
          <ButtonLink href="/app" size="lg" className="mt-4">
            {t("billing.trial.action")}
          </ButtonLink>
        ) : null}
      </div>
      {facts.length ? (
        <dl className="divide-y divide-border border-t border-border text-[14px]">
          {facts.map((fact) => (
            <div key={fact.label} className="flex justify-between gap-4 px-5 py-2.5 max-md:px-4">
              <dt className="text-muted-foreground">{fact.label}</dt>
              <dd className="text-right font-medium">{fact.value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </section>
  );
}

/** The clips of a month one by one, each in the shape of a clip: twelve can be counted. */
function ClipFrames({ left, total }: { left: number; total: number }) {
  // One needs no drawing, and past five rows nobody counts: the number above is enough.
  if (total < 2 || total > 60) return null;
  return (
    <div aria-hidden="true" className="mt-4 grid w-fit grid-cols-12 gap-1.5">
      {Array.from({ length: total }, (_, index) => (
        <span
          key={index}
          className={cn("aspect-[9/16] w-4 rounded-[5px]", index < left ? "bg-primary" : "border border-input")}
        />
      ))}
    </div>
  );
}

/** Only what changes from one plan to the next, line against line. After @7ovr/comparison-1. */
function Plans({
  offers,
  heading,
  t,
  locale,
}: {
  offers: ReturnType<typeof purchasablePlans>;
  /** The page is about something else: this part says its name. */
  heading: boolean;
  t: Translator;
  locale: Locale;
}) {
  const rows: Array<{ label: string; value: (plan: PlanRow) => ReactNode }> = [
    { label: t("billing.plans.rows.clips"), value: (plan) => <strong>{plan.credits_per_period}</strong> },
    { label: t("billing.plans.rows.pace"), value: (plan) => t(`billing.plans.pace.${plan.code}`) },
    {
      label: t("billing.plans.rows.length"),
      value: (plan) => t("common.atMost", { length: formatLength(plan.max_video_minutes * 60) }),
    },
    { label: t("billing.plans.rows.inTurn"), value: (plan) => plan.max_series_sources },
  ];
  const cell = "px-5 py-3 max-md:px-3";
  return (
    <section aria-label={t("billing.plans.title")}>
      {heading ? (
        <h2 className="mb-3 text-[17px] font-semibold tracking-[-0.01em]">{t("billing.plans.title")}</h2>
      ) : null}
      <div className="overflow-hidden rounded-xl border border-border bg-surface">
        <table className="w-full table-fixed text-left text-[14px]">
          <thead>
            <tr className="align-top">
              <td className="w-[36%]" />
              {offers.map((plan) => (
                <th
                  key={plan.code}
                  scope="col"
                  className={cn(cell, "pt-5 font-normal max-md:pt-4")}
                >
                  <span className="block text-[15px] font-semibold">{plan.name}</span>
                  <span className="mt-1 block text-[28px] leading-tight font-semibold tracking-[-0.02em] tabular-nums">
                    {formatEuros(plan.price_eur_cents, locale)}
                  </span>
                  <span className="text-muted-foreground">{t("billing.plans.perMonth")}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.label} className="border-t border-border align-top">
                <th scope="row" className={cn(cell, "font-normal text-muted-foreground")}>
                  {row.label}
                </th>
                {offers.map((plan) => (
                  <td key={plan.code} className={cell}>
                    {row.value(plan)}
                  </td>
                ))}
              </tr>
            ))}
            <tr className="border-t border-border align-top">
              <td />
              {offers.map((plan, index) => (
                <td key={plan.code} className={cn(cell, "py-4 max-md:px-1")}>
                  <CheckoutButton
                    planCode={plan.code as "starter" | "pro"}
                    label={
                      <span>
                        {t("billing.plans.choose")} <span className={LIVE.payments ? "max-md:sr-only" : "sr-only"}>{plan.name}</span>
                      </span>
                    }
                    variant={index === 0 && !heading ? "default" : "outline"}
                  />
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="mt-4 text-[14px] leading-relaxed text-pretty">{t("billing.plans.both")}</p>
      <p className="mt-2 text-[13px] leading-relaxed text-pretty text-muted-foreground">
        {t("billing.plans.terms")}
      </p>
    </section>
  );
}

/** Changing, paying, stopping: each on its own line, all of it at Stripe's. */
function Manage({
  state,
  pro,
  t,
  locale,
}: {
  state: BillingState;
  pro: PlanRow | undefined;
  t: Translator;
  locale: Locale;
}) {
  const subscription = state.kind === "paid" ? state.subscription : null;
  const date = subscription?.current_period_end ? formatDate(subscription.current_period_end, locale) : null;
  const ending = subscription?.cancel_at_period_end ?? false;
  const current = state.kind === "paid" ? state.plan : undefined;
  const offered = subscription?.plan_code === "starter" && !ending ? pro : undefined;
  return (
    <ul className="divide-y divide-border border-y border-border text-[14px]">
      {offered ? (
        <ManageRow title={t("billing.manage.pro.title")} action={t("billing.manage.pro.action")}>
          {t("billing.manage.pro.body", {
            count: offered.credits_per_period,
            length: formatLength(offered.max_video_minutes * 60),
            price: formatEuros(offered.price_eur_cents, locale),
          })}{" "}
          {current && date
            ? t("billing.manage.pro.now", { count: offered.credits_per_period - current.credits_per_period, date })
            : null}
        </ManageRow>
      ) : null}
      <ManageRow title={t("billing.manage.invoices.title")} action={t("billing.manage.invoices.action")}>
        {t("billing.manage.invoices.body")}
      </ManageRow>
      {subscription && ending ? (
        <ManageRow title={t("billing.manage.resume.title")} action={t("billing.manage.resume.action")}>
          {t("billing.manage.resume.body")}
        </ManageRow>
      ) : subscription ? (
        <ManageRow title={t("billing.manage.cancel.title")} action={t("billing.manage.cancel.action")}>
          {date ? t("billing.manage.cancel.body", { date }) : t("billing.manage.cancel.bodyNoDate")}
        </ManageRow>
      ) : null}
    </ul>
  );
}

function ManageRow({ title, action, children }: { title: string; action: string; children: ReactNode }) {
  return (
    <li className="flex flex-wrap items-center gap-x-8 gap-y-3 py-4">
      <div className="min-w-0 flex-1 basis-72">
        <h2 className="font-semibold">{title}</h2>
        <p className="mt-0.5 leading-relaxed text-pretty text-muted-foreground">{children}</p>
      </div>
      <CheckoutButton portal label={action} variant="outline" />
    </li>
  );
}
