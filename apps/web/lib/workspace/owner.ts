/** What GET /admin/space answers, and how the page of the service reads it. */

export const STOPS = ["signed", "sent", "received", "kept"] as const;
export type Stop = (typeof STOPS)[number];
/** The numbers about money that open on people. */
export const OWED = ["wanting", "unpaid", "ending"] as const;
export type Shown = Stop | (typeof OWED)[number];
export type Step = Stop | "paying";

export type PathStep = { step: Step; people: number; stopped: number };

export type LastVideo = {
  id: string;
  source_url: string;
  source_title: string | null;
  email: string;
  status: string;
  error_code: string | null;
  error_message: string | null;
  queued_at: string;
};

export type OwnerReport = { id: number; message: string; page: string; status: string; created_at: string; email: string };

export type OwnerPerson = {
  id: string;
  email: string;
  trade: string | null;
  joined_at: string;
  here_at: string | null;
  clips_left: number;
  plan: string | null;
  paid_status: string | null;
  ending: boolean | null;
  videos: number;
  clips: number;
  step: Stop;
  wants_plan: boolean;
};

export type OwnerVideo = LastVideo & {
  source_channel: string | null;
  current_step: string | null;
  finished_at: string | null;
  cost_cents: number | null;
  clips: number;
};

export type OwnerSpace = {
  path: PathStep[];
  signed_new: number;
  money: {
    monthly_cents: number;
    wanting: number;
    unpaid: number;
    ending: number;
    ai_cents: number;
    clips: number;
    clips_before: number;
  };
  stuck: { videos: number; since: string } | null;
  reports: OwnerReport[];
  left_empty: LastVideo[];
  people: OwnerPerson[];
  /** The people behind the number that was pressed. */
  among: OwnerPerson[] | null;
  videos: OwnerVideo[];
};

/** ?stop= of the address: which number is open. */
export function shownOf(value: string | string[] | undefined): Shown | null {
  return [...STOPS, ...OWED].find((one) => one === value) ?? null;
}

/** Where most people stand still: the first thing to work on. The earliest one when two are equal. */
export function worstStop(path: PathStep[]): (PathStep & { step: Stop }) | null {
  let worst: PathStep | null = null;
  for (const step of path) if (step.stopped > (worst?.stopped ?? 0)) worst = step;
  return worst as (PathStep & { step: Stop }) | null;
}

/** How long the bar of a step is, and how much of it went no further. In hundredths of the whole. */
export function barOf({ people, stopped }: PathStep, all: number): { on: number; here: number } {
  if (all === 0) return { on: 0, here: 0 };
  const here = (100 * stopped) / all;
  return { on: (100 * people) / all - here, here };
}

export type Letter = { subject: string; body: string };

/** What a letter to somebody is about: what they owe or wait for, else the place where they stopped. */
export function aboutOf(person: Pick<OwnerPerson, "step" | "plan" | "paid_status" | "ending" | "wants_plan">): Shown | null {
  if (person.paid_status === "past_due") return "unpaid";
  if (person.plan) return person.ending ? "ending" : person.step === "kept" ? null : person.step;
  return person.wants_plan ? "wanting" : person.step;
}

/** Their own words, above the answer: cut, a mail app refuses an address that is too long. */
export function quoted(message: string): string {
  const said = message.length > 600 ? `${message.slice(0, 600).trimEnd()}…` : message;
  return said
    .split("\n")
    .map((line) => `> ${line}`.trimEnd())
    .join("\n");
}

export function mailTo(email: string, letter?: Letter | null): string {
  // An address is somebody's own words: nothing in it may add a field to the letter.
  const to = `mailto:${encodeURIComponent(email).replaceAll("%40", "@")}`;
  if (!letter) return to;
  return `${to}?subject=${encodeURIComponent(letter.subject)}&body=${encodeURIComponent(letter.body.replaceAll("\n", "\r\n"))}`;
}
