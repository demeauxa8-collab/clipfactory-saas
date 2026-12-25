// What the billing page shows, derived from rows the signed-in user can read
// under RLS. Pure: the page fetches, this decides.

export type PlanCode = "starter" | "pro" | "trial";

export type PlanRow = {
  code: PlanCode;
  name: string;
  price_eur_cents: number;
  credits_per_period: number;
  max_video_minutes: number;
  max_clips_per_video: number;
  max_series_sources: number;
  stripe_price_id: string | null;
  is_active: boolean;
};

export type LiveSubscription = {
  plan_code: string;
  status: "active" | "trialing" | "past_due";
  current_period_end: string | null;
  cancel_at_period_end: boolean;
};

export type TrialRow = { trial_used: boolean };

export type BillingState =
  | { kind: "paid"; subscription: LiveSubscription; plan: PlanRow | undefined }
  | { kind: "past_due"; subscription: LiveSubscription; plan: PlanRow | undefined }
  | { kind: "trial"; used: boolean; plan: PlanRow | undefined }
  | { kind: "none"; ended: boolean };

export function billingState({
  subscription,
  trial,
  plans,
  hadSubscription,
}: {
  subscription: LiveSubscription | null;
  trial: TrialRow | null;
  plans: PlanRow[];
  hadSubscription: boolean;
}): BillingState {
  const planFor = (code: string) => plans.find((plan) => plan.code === code);
  if (subscription) {
    return {
      kind: subscription.status === "past_due" ? "past_due" : "paid",
      subscription,
      plan: planFor(subscription.plan_code),
    };
  }
  // trial_entitlements only lists accounts that never had a paid plan.
  if (trial) return { kind: "trial", used: trial.trial_used, plan: planFor("trial") };
  return { kind: "none", ended: hadSubscription };
}

/** Plans someone can buy, Starter first. Starter may rely on the API's env price. */
export function purchasablePlans(plans: PlanRow[]) {
  return plans
    .filter((plan) => plan.code === "starter" || plan.code === "pro")
    .sort((a, b) => a.price_eur_cents - b.price_eur_cents)
    .map((plan) => ({
      ...plan,
      ready: plan.is_active && (plan.code === "starter" || Boolean(plan.stripe_price_id)),
    }));
}
