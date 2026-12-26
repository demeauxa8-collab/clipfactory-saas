import type { PaywallReason } from "@/lib/api-errors";

/** What a launch is allowed, read by the page from the account's plan or trial. */
export type Admission = {
  maxSources: number;
  maxClips: number;
  /** Longest video accepted. Null when no plan says. */
  maxVideoMinutes: number | null;
  trial: { used: boolean } | null;
  subscriptionStatus: string | null;
  /** Clips left. Null when it could not be read. */
  balance: number | null;
};

export type Refusal = {
  copy: "trial_used" | "past_due" | "none" | "credits";
  paywall: PaywallReason;
};

/** A refusal the page already knows about: say it before anyone types a link. */
export function knownRefusal(admission: Admission): Refusal | null {
  if (admission.trial?.used) return { copy: "trial_used", paywall: "trial_used" };
  if (admission.subscriptionStatus === "past_due") return { copy: "past_due", paywall: "past_due" };
  if (!admission.trial && !admission.subscriptionStatus)
    return { copy: "none", paywall: "no_subscription" };
  if (admission.balance !== null && admission.balance <= 0)
    return { copy: "credits", paywall: "insufficient_credits" };
  return null;
}

/** Clips one video can give: what the plan allows, and never more than what is left. */
export function clipsPerVideo(admission: Admission): number {
  return Math.max(1, Math.min(3, admission.maxClips, admission.balance ?? 3));
}
