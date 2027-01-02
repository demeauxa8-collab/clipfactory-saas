import { redirect } from "next/navigation";
import { cache } from "react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { createSupabaseServerClient } from "@/lib/supabase/server";
import type { Admission } from "@/lib/workspace/admission";
import { openTo } from "@/lib/workspace/open-to";
import { isAppTheme, type StoredTheme } from "@/lib/workspace/theme";
import { isTrade, type Trade } from "@/lib/workspace/trade";

type Plan = PaywallPlan & { max_series_sources: number };
type Subscription = {
  plan_code: string;
  status: string;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
};
type Trial = {
  trial_used: boolean;
  max_video_minutes: number;
  max_clips_per_video: number;
  max_series_sources: number;
};

export type AccountState = "paid" | "past_due" | "trial" | "trial_used" | "none";

export type Account = {
  /** Tells two accounts of one browser apart; says nothing about the person. */
  key: string;
  theme: StoredTheme;
  email: string | null;
  /** null when it could not be read: never shown as zero. */
  balance: number | null;
  state: AccountState | null;
  planName: string | null;
  starter: PaywallPlan | null;
  /** The next clips of the plan. Null when none are coming, or when it is not known. */
  renewal: { on: string; clips: number } | null;
  admission: Admission;
  /** Trial accounts watch a marked copy of every clip; the files come with a paid plan. */
  downloadsLocked: boolean;
  /** Opened Stripe Checkout at least once, whatever came of it. */
  openedCheckout: boolean;
  /** Its owner can put a word right in a clip that is ready. */
  corrections: boolean;
  /** The tool that wins a client is open to this account. The API checks the same list. */
  prospects: boolean;
  /** What its owner said they do, and whether they were ever asked. */
  trade: { said: Trade | null; ask: boolean };
  /** Runs the service. Only opens the way to the page: the API asks the database again. */
  admin: boolean;
  /** The e-mail that says a video is over: wanted or not. Null while none leaves for this account. */
  letters: boolean | null;
};

/** Plan, trial and clips left of the signed-in account, read once per request under RLS. */
export const getAccount = cache(async (): Promise<Account | null> => {
  const supabase = await createSupabaseServerClient();
  const [auth, balanceResult, subscriptionResult, trialResult, plansResult, themeResult, profile, own] = await Promise.all([
    supabase.auth.getUser(),
    supabase.from("credit_balances").select("balance").maybeSingle(),
    supabase
      .from("subscriptions")
      .select("plan_code, status, current_period_end, cancel_at_period_end")
      .in("status", ["active", "trialing", "past_due"])
      .order("current_period_end", { ascending: false, nullsFirst: false })
      .limit(1)
      .maybeSingle(),
    supabase
      .from("trial_entitlements")
      .select("trial_used, max_video_minutes, max_clips_per_video, max_series_sources")
      .maybeSingle(),
    supabase
      .from("plan_definitions")
      .select(
        "code, name, price_eur_cents, credits_per_period, max_video_minutes, max_clips_per_video, max_series_sources",
      )
      .in("code", ["starter", "pro"]),
    supabase.from("profiles").select("app_theme").maybeSingle(),
    supabase.from("profiles").select("stripe_customer_id, is_admin").maybeSingle(),
    supabase.from("profiles").select("letters, trade").maybeSingle(),
  ]);
  if (!auth.data.user) return null;

  const plans = (plansResult.data ?? []) as Plan[];
  const subscription = subscriptionResult.data as Subscription | null;
  const trial = (trialResult.data ?? null) as Trial | null;
  const plan = plans.find((row) => row.code === subscription?.plan_code) ?? null;
  // Admission uses a paid plan first (past_due does not admit), then the trial.
  const paid = subscription && subscription.status !== "past_due" ? plan : null;
  const limits = paid ?? trial;
  // An account without ledger rows has no balance row: that is a real zero.
  const balance = balanceResult.error ? null : Number(balanceResult.data?.balance ?? 0);
  const unread = Boolean(subscriptionResult.error || trialResult.error);

  const stored: unknown = themeResult.data?.app_theme;
  // 42703: the app is ahead of its migration, nobody has chosen yet.
  const themeUnread = themeResult.error && themeResult.error.code !== "42703";

  return {
    key: auth.data.user.id.slice(0, 8),
    theme: themeUnread ? undefined : isAppTheme(stored) ? stored : null,
    email: auth.data.user.email ?? null,
    balance,
    state: unread
      ? null
      : subscription
        ? subscription.status === "past_due"
          ? "past_due"
          : "paid"
        : trial
          ? trial.trial_used
            ? "trial_used"
            : "trial"
          : "none",
    planName: plan?.name ?? null,
    starter: plans.find((row) => row.code === "starter") ?? null,
    renewal:
      paid && subscription?.current_period_end && !subscription.cancel_at_period_end
        ? { on: subscription.current_period_end, clips: paid.credits_per_period }
        : null,
    admission: {
      maxSources: Number(limits?.max_series_sources ?? 1),
      maxClips: Number(limits?.max_clips_per_video ?? 3),
      maxVideoMinutes: limits?.max_video_minutes ?? null,
      trial: !paid && trial ? { used: trial.trial_used } : null,
      subscriptionStatus: subscription?.status ?? null,
      balance,
    },
    downloadsLocked: trial !== null,
    openedCheckout: Boolean(profile.data?.stripe_customer_id),
    admin: profile.data?.is_admin === true,
    corrections: openTo(process.env.CORRECTIONS_FOR, auth.data.user.id),
    prospects: openTo(process.env.PROSPECTS_FOR, auth.data.user.id),
    trade: {
      said: isTrade(own.data?.trade) ? own.data.trade : null,
      ask: own.data !== null && own.data.trade === null,
    },
    letters:
      auth.data.user.email && openTo(process.env.LETTERS_FOR, auth.data.user.id) ? (own.data?.letters ?? null) : null,
  };
});

/** The layout redirects too, but it renders in parallel with the page. */
export async function requireAccount(): Promise<Account> {
  const account = await getAccount();
  if (!account) redirect("/login");
  return account;
}
