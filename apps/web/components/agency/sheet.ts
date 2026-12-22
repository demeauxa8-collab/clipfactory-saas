import type { ReasonCode } from "./reasons";

/**
 * The editing sheet the editor writes for each clip (the "fiche de montage" of the
 * loop contract): why this clip exists. Field names are the contract's; the screens
 * never show `cost_usd`, a score, or a view count.
 */
export type EditSheet = {
  clip_id: string;
  angle_ids: string[];
  /** Id of a form of the campaign file: "retournement", "chiffre", "aveu"… */
  form: string;
  /** Who a viewer would send this clip to. */
  sends_to: string;
  /** Every idea the editor had; the one it kept has `dropped_because: null`. */
  ideas: { title: string; form: string; dropped_because: string | null }[];
  seconds: number;
  pictures: number;
  longest_picture_s: number;
  /** Each time the editor watched its own cut as a stranger would. */
  watched: { round: number; leaves_at_s: number | null; because: string | null; fixed: string | null }[];
};

/** What the campaign file says of an angle or a form, in the words shown to the agency. */
export type Angle = { id: string; label: string; tension: string };
export type Form = { id: string; what: string };

/** What the campaign remembers of earlier verdicts, and what the editor did with it. */
export type Lesson = { reason: ReasonCode; clips: number; since: string; now: string };
