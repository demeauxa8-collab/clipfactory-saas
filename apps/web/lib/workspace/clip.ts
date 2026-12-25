// Facts derived from a clip row: nothing here is estimated.

export type SegmentRole = (typeof SEGMENT_ROLES)[number];

export type ClipSegment = {
  /** null when the worker used a role this version does not know. */
  role: SegmentRole | null;
  start: number;
  end: number;
  transcript_excerpt?: string;
};

/** What the montage step writes with a clip, cut down to what a customer reads. */
export type ClipMontage = {
  structure: Structure | null;
  /** The question the clip opens and answers. */
  question: string | null;
  plans: Array<{ role: PlanRole | null; hold: number; speed: number }>;
};

export const STRUCTURES = [
  "fin_au_debut",
  "mot_cache",
  "question_suspendue",
  "plongee",
  "contraste",
  "escalade",
  "aveu_direct",
  "boucle",
] as const;
export type Structure = (typeof STRUCTURES)[number];

const SEGMENT_ROLES = ["setup", "transition", "payoff", "single"] as const;
const PLAN_ROLES = ["teaser", "hook", "setup", "tension", "proof", "answer", "reveal", "payoff", "ending"] as const;
export type PlanRole = (typeof PLAN_ROLES)[number];

/** Beyond this, passages are listed and drawn in a tighter form. */
export const MANY_PASSAGES = 4;

export type Vote = "good" | "bad";
export type ClipFeedback = { kind: Vote; note: string | null };

export type ClipRow = {
  id: string;
  job_id: string;
  idx: number;
  title: string | null;
  hook_text: string | null;
  start_seconds: number;
  end_seconds: number;
  duration_seconds: number;
  rendered_duration_seconds: number | null;
  segments: ClipSegment[] | null;
  /** Absent from clips made before the montage step. */
  montage: ClipMontage | null;
  campaign_feedback: ClipFeedback[] | null;
};

export type ClipDetail = ClipRow & {
  rationale: string | null;
  visual_summary: string | null;
  transcript_excerpt: string | null;
  score_total: number | null;
  score_breakdown: Record<string, number> | null;
};

const known = <T extends string>(list: readonly T[], value: unknown): T | null =>
  list.find((entry) => entry === value) ?? null;
const text = (value: unknown) => (typeof value === "string" && value.trim() ? value.trim() : null);
const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/**
 * A clip as stored: every segment row carries the clip's montage record and
 * internal reviews. Keep what the app shows; nothing here may break on a
 * missing or unexpected field.
 */
export function readClip<T extends { segments: unknown }>(
  row: T,
): Omit<T, "segments"> & Pick<ClipRow, "segments" | "montage"> {
  const rows = Array.isArray(row.segments) ? row.segments.filter(isObject) : [];
  const segments = rows
    .map((segment) => ({
      role: known(SEGMENT_ROLES, segment.role),
      start: Number(segment.start),
      end: Number(segment.end),
      transcript_excerpt: text(segment.transcript_excerpt) ?? undefined,
    }))
    .filter((segment) => segment.end > segment.start);
  return { ...row, segments: segments.length ? segments : null, montage: readMontage(rows[0]?.montage) };
}

function readMontage(record: unknown): ClipMontage | null {
  if (!isObject(record)) return null;
  const structure = known(STRUCTURES, record.structure);
  const question = isObject(record.reflection) ? text(record.reflection.question) : null;
  const plans = (Array.isArray(record.plans) ? record.plans.filter(isObject) : []).map((plan) => ({
    role: known(PLAN_ROLES, plan.role),
    hold: Math.max(0, Number(plan.hold_ms) || 0) / 1000,
    speed: Number(plan.speed) > 0 ? Number(plan.speed) : 1,
  }));
  return structure || question || plans.length ? { structure, question, plans } : null;
}

type Spans = Pick<ClipRow, "segments" | "start_seconds" | "end_seconds"> & {
  transcript_excerpt?: string | null;
};

/** Ordered source passages; older clips have none and are one continuous window. */
export function segmentsOf(clip: Spans): ClipSegment[] {
  if (clip.segments?.length) return clip.segments;
  return [
    {
      role: "single",
      start: Number(clip.start_seconds),
      end: Number(clip.end_seconds),
      transcript_excerpt: clip.transcript_excerpt ?? undefined,
    },
  ];
}

export function clipSeconds(clip: Pick<ClipRow, "rendered_duration_seconds" | "duration_seconds" | "segments">): number {
  if (clip.rendered_duration_seconds !== null) return Number(clip.rendered_duration_seconds);
  // duration_seconds spans first start to last end: wrong for a multi-passage montage.
  if (clip.segments?.length) return clip.segments.reduce((sum, s) => sum + (s.end - s.start), 0);
  return Number(clip.duration_seconds);
}

export function voteOf(clip: Pick<ClipRow, "campaign_feedback">): ClipFeedback | null {
  return clip.campaign_feedback?.[0] ?? null;
}

/** Seconds each passage lasts in the clip: its length, its speed and the freeze that ends it. */
export function playedSeconds(clip: Spans & Pick<ClipRow, "montage">): number[] {
  const segments = segmentsOf(clip);
  const plans = clip.montage?.plans.length === segments.length ? clip.montage.plans : null;
  return segments.map((segment, index) => {
    const plan = plans?.[index];
    return (segment.end - segment.start) / (plan?.speed ?? 1) + (plan?.hold ?? 0);
  });
}

/**
 * Where a moment of the rendered clip comes from in the source. Transitions make
 * the file slightly shorter than its passages, so the clip is stretched onto them.
 */
export function sourcePosition(
  segments: ClipSegment[],
  played: number[],
  clipTime: number,
  clipDuration: number,
): { index: number; seconds: number } {
  const total = played.reduce((sum, seconds) => sum + seconds, 0);
  let left = clipDuration > 0 ? (Math.min(clipTime, clipDuration) / clipDuration) * total : 0;
  for (const [index, segment] of segments.entries()) {
    const seconds = played[index] ?? 0;
    if (left <= seconds || index === segments.length - 1) {
      const share = seconds > 0 ? Math.min(1, left / seconds) : 0;
      return { index, seconds: segment.start + share * (segment.end - segment.start) };
    }
    left -= seconds;
  }
  return { index: 0, seconds: segments[0]?.start ?? 0 };
}

/** The reverse: when a passage starts in the rendered clip. */
export function clipTimeOf(played: number[], index: number, clipDuration: number): number {
  const sum = (list: number[]) => list.reduce((total, seconds) => total + seconds, 0);
  const total = sum(played);
  return total > 0 ? (sum(played.slice(0, index)) / total) * clipDuration : 0;
}

/** The earlier passage this one plays again (an ending shown first comes back), or null. */
export function repeats(segments: ClipSegment[], index: number): number | null {
  const segment = segments[index];
  if (!segment) return null;
  const earlier = segments.slice(0, index).findIndex((other) => {
    const shared = Math.min(other.end, segment.end) - Math.max(other.start, segment.start);
    return shared >= 0.6 * Math.min(other.end - other.start, segment.end - segment.start);
  });
  return earlier < 0 ? null : earlier;
}
