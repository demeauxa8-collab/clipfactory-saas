// What each plan costs and gives, as the database sells it (table plan_definitions).
//
// The only place with these numbers. The pricing page, the articles, the share
// images, llms.txt and the data given to search engines all read them here, through
// content/fill.ts or directly; lib/plans.test.ts compares them with the migrations.

export const PLANS = {
  trial: { clips: 1, videoMinutes: null },
  starter: { name: "Starter", price: 29, clips: 12, videosAtOnce: 3, videoMinutes: null, open: true },
  // Announced, not sold. Turn `open` to true the day the plan is active in the database.
  pro: { name: "Pro", price: 79, clips: 36, videosAtOnce: 5, videoMinutes: null, open: false },
} as const satisfies Plans;

export type Plans = { trial: TrialPlan; starter: PaidPlan; pro: PaidPlan };
export type TrialPlan = { clips: number; videoMinutes: number | null };

/**
 * `price`: euros a month. `clips`: delivered clips included every month.
 * `videosAtOnce`: links one launch accepts; the videos are then made one after the other.
 * `videoMinutes`: the longest video a plan accepts. While it is `null` (not decided), the pages say that
 * a limit exists, without a number. Write the number here and the cards, the questions and the rules give it.
 */
export type PaidPlan = {
  name: string;
  price: number;
  clips: number;
  videosAtOnce: number;
  videoMinutes: number | null;
  open: boolean;
};

/** The plans anyone can buy today, cheapest first. */
export const openPlans = (plans: { starter: PaidPlan; pro: PaidPlan } = PLANS): PaidPlan[] =>
  [plans.starter, plans.pro].filter((plan) => plan.open);
