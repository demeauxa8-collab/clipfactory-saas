// Facts derived from a clip row: nothing here is estimated.

export type SegmentRole = "setup" | "transition" | "payoff" | "single";

export type ClipSegment = {
  role: SegmentRole;
  start: number;
  end: number;
  transcript_excerpt?: string;
};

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
  campaign_feedback: ClipFeedback[] | null;
};

export type ClipDetail = ClipRow & {
  rationale: string | null;
  visual_summary: string | null;
  transcript_excerpt: string | null;
  score_total: number | null;
  score_breakdown: Record<string, number> | null;
};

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

/**
 * Where a moment of the rendered clip comes from in the source. Crossfades make
 * the file slightly shorter than its passages, so the clip is stretched onto them.
 */
export function sourcePosition(
  segments: ClipSegment[],
  clipTime: number,
  clipDuration: number,
): { index: number; seconds: number } {
  const total = segments.reduce((sum, s) => sum + (s.end - s.start), 0);
  let left = clipDuration > 0 ? (Math.min(clipTime, clipDuration) / clipDuration) * total : 0;
  for (const [index, segment] of segments.entries()) {
    const length = segment.end - segment.start;
    if (left <= length || index === segments.length - 1)
      return { index, seconds: segment.start + Math.min(left, length) };
    left -= length;
  }
  return { index: 0, seconds: segments[0]?.start ?? 0 };
}

/** The reverse: when a passage starts in the rendered clip. */
export function clipTimeOf(segments: ClipSegment[], index: number, clipDuration: number): number {
  const length = (s: ClipSegment) => s.end - s.start;
  const total = segments.reduce((sum, s) => sum + length(s), 0);
  const before = segments.slice(0, index).reduce((sum, s) => sum + length(s), 0);
  return total > 0 ? (before / total) * clipDuration : 0;
}
