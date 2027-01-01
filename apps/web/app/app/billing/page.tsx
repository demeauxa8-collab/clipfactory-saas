import { Page } from "@/components/workspace/page";
import { PageHeader } from "@/components/workspace/shell";
import { getI18n } from "@/lib/i18n/server";
import { createSupabaseServerClient } from "@/lib/supabase/server";
import { requireAccount } from "@/lib/workspace/account";
import { BillingContent } from "./billing-content";
import type { LiveSubscription, PlanRow, TrialRow } from "./billing-state";
import { Letters } from "./letters";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("billing.metaTitle") };
}

export default async function BillingPage({
  searchParams,
}: {
  searchParams: Promise<{ status?: string }>;
}) {
  const { status } = await searchParams;
  const supabase = await createSupabaseServerClient();
  const [i18n, account, live, history, plans, trial, balance, profile] = await Promise.all([
    getI18n(),
    requireAccount(),
    supabase
      .from("subscriptions")
      .select("plan_code, status, current_period_end, cancel_at_period_end")
      .in("status", ["trialing", "active", "past_due"])
      .order("current_period_end", { ascending: false, nullsFirst: false })
      .limit(1)
      .maybeSingle(),
    // Any subscription that got past its first payment: invoices to show.
    supabase
      .from("subscriptions")
      .select("id", { count: "exact", head: true })
      .not("status", "in", "(incomplete,incomplete_expired)"),
    supabase
      .from("plan_definitions")
      .select(
        "code, name, price_eur_cents, credits_per_period, max_video_minutes, max_clips_per_video, max_series_sources, stripe_price_id, is_active",
      )
      .in("code", ["starter", "pro", "trial"]),
    supabase.from("trial_entitlements").select("trial_used").maybeSingle(),
    supabase.from("credit_balances").select("balance").maybeSingle(),
    supabase.from("profiles").select("stripe_customer_id").maybeSingle(),
  ]);

  const hadSubscription = (history.count ?? 0) > 0;
  return (
    <>
      <PageHeader crumbs={[{ label: i18n.t("billing.metaTitle") }]} />
      <Page narrow>
    <BillingContent
      {...i18n}
      checkoutStatus={status}
      subscription={(live.data ?? null) as LiveSubscription | null}
      trial={(trial.data ?? null) as TrialRow | null}
      plans={(plans.data ?? []) as PlanRow[]}
      // No ledger row yet is a real zero; a failed read is not.
      balance={balance.error ? null : Number(balance.data?.balance ?? 0)}
      hadSubscription={hadSubscription}
      openedCheckout={Boolean(profile.data?.stripe_customer_id)}
      // The portal needs a Stripe customer with something to manage.
      canOpenPortal={Boolean(profile.data?.stripe_customer_id) && hadSubscription}
      loadError={Boolean(
        live.error || history.error || plans.error || trial.error || balance.error || profile.error,
      )}
    />
        {account.letters !== null && account.email ? (
          <Letters email={account.email} wanted={account.letters} />
        ) : null}
      </Page>
    </>
  );
}
