// What each plan costs and gives, as the database sells it (table plan_definitions).
//
// The only place with these numbers. The pricing page, the articles, the share
// images, llms.txt and the data given to search engines all read them here, through
// content/fill.ts or directly; lib/plans.test.ts compares them with the migrations.

export const PLANS = {
  trial: { clips: 1 },
  starter: { name: "Starter", price: 29, clips: 12, videosAtOnce: 3, open: true },
  // Announced, not sold. Turn `open` to true the day the plan is active in the database.
  pro: { name: "Pro", price: 79, clips: 36, videosAtOnce: 5, open: false },
} as const satisfies { trial: { clips: number }; starter: PaidPlan; pro: PaidPlan };

/**
 * `price`: euros a month. `clips`: delivered clips included every month.
 * `videosAtOnce`: links one launch accepts; the videos are then made one after the other.
 */
export type PaidPlan = { name: string; price: number; clips: number; videosAtOnce: number; open: boolean };

/** The plans anyone can buy today, cheapest first. */
export const openPlans = (plans: { starter: PaidPlan; pro: PaidPlan } = PLANS): PaidPlan[] =>
  [plans.starter, plans.pro].filter((plan) => plan.open);
