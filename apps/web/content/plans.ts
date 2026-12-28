// What each plan costs and gives, as the database sells it (table plan_definitions).
//
// The only place with these numbers. The pricing page, the articles, the share
// images, llms.txt and the data given to search engines all read them here, through
// content/fill.ts or directly; lib/plans.test.ts compares them with the migrations.

export const PLANS = {
  trial: { clips: 1, videoMinutes: 30 },
  starter: { name: "Starter", price: 29, clips: 12, videosAtOnce: 3, videoMinutes: 30, open: true },
  // Announced, not sold. Turn `open` to true the day the plan is active in the database.
  pro: { name: "Pro", price: 79, clips: 36, videosAtOnce: 5, videoMinutes: 60, open: false },
} as const satisfies Plans;

export type Plans = { trial: TrialPlan; starter: PaidPlan; pro: PaidPlan };
export type TrialPlan = { clips: number; videoMinutes: number };

/**
 * `price`: euros a month. `clips`: delivered clips included every month.
 * `videosAtOnce`: links one launch accepts; the videos are then made one after the other.
 * `videoMinutes`: the longest video a plan accepts, as in `max_video_minutes` in the database.
 */
export type PaidPlan = {
  name: string;
  price: number;
  clips: number;
  videosAtOnce: number;
  videoMinutes: number;
  open: boolean;
};

/** The plans anyone can buy today, cheapest first. */
export const openPlans = (plans: { starter: PaidPlan; pro: PaidPlan } = PLANS): PaidPlan[] =>
  [plans.starter, plans.pro].filter((plan) => plan.open);
