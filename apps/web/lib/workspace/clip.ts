// Facts derived from a clip row: nothing here is estimated.
import type { Translator } from "@/lib/i18n/translate";

export type ClipSegment = {
  start: number;
  end: number;
  transcript_excerpt?: string;
};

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
  /** The version its owner keeps, from 1; null until they choose. */
  chosen_version: number | null;
  /** Where the second version starts in the video; null when the clip only has one. */
  second_version: number | null;
  campaign_feedback: ClipFeedback[] | null;
};

/** One way the clip was edited. The first one is the one we would post. */
export type ClipVersion = {
  number: number;
  /** The text at the top of the picture. */
  text: string | null;
  otherTexts: string[];
  /** What the clip makes people wonder, and answers at its end. */
  question: string | null;
  said: string | null;
  seconds: number;
  segments: ClipSegment[];
};

export type ClipDetail = Omit<ClipRow, "second_version"> & {
  versions: ClipVersion[];
  /** Made before there were versions: the API knows no number for its only one. */
  older: boolean;
};

const text = (value: unknown) => (typeof value === "string" && value.trim() ? value.trim() : null);
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Two passages that follow each other in the video this closely are one: only the shot changed. */
const SAME_PASSAGE_SECONDS = 0.5;

/** The passages of a clip as stored: nothing here may break on a missing field. */
function readSegments(value: unknown): ClipSegment[] {
  const passages: ClipSegment[] = [];
  for (const segment of list(value).filter(isObject)) {
    const [start, end] = [Number(segment.start), Number(segment.end)];
    const said = text(segment.transcript_excerpt) ?? undefined;
    if (!(end > start)) continue;
    const last = passages.at(-1);
    if (last && start >= last.end - 0.05 && start - last.end <= SAME_PASSAGE_SECONDS) {
      last.end = end;
      last.transcript_excerpt = [last.transcript_excerpt, said].filter(Boolean).join(" ") || undefined;
    } else passages.push({ start, end, transcript_excerpt: said });
  }
  return passages;
}

export function readClip<T extends { segments: unknown }>(
  row: T,
): Omit<T, "segments"> & Pick<ClipRow, "segments"> {
  const segments = readSegments(row.segments);
  return { ...row, segments: segments.length ? segments : null };
}

export type StoredClip = Omit<ClipDetail, "versions" | "older" | "segments"> & {
  segments: unknown;
  versions: unknown;
  rationale: string | null;
  transcript_excerpt: string | null;
};

/**
 * A clip with its versions, without what only the server may know (where the files are).
 * A clip made before there were versions has one: itself.
 */
export function readClipDetail({ versions, rationale, transcript_excerpt, ...row }: StoredClip): ClipDetail {
  const clip = readClip(row);
  const stored = list(versions).filter(isObject);
  return {
    ...clip,
    older: stored.length === 0,
    versions: stored.length
      ? stored.map((version, index) => ({
          number: index + 1,
          text: text(version.hook_text),
          otherTexts: list(version.other_texts).map(text).filter((other) => other !== null),
          question: text(version.rationale),
          said: text(version.transcript_excerpt),
          seconds: Number(version.rendered_duration_seconds) || 0,
          segments: segmentsOf({
            segments: readSegments(version.segments),
            start_seconds: Number(version.start_seconds),
            end_seconds: Number(version.end_seconds),
          }),
        }))
      : [
          {
            number: 1,
            text: text(clip.hook_text),
            otherTexts: [],
            question: null,
            said: text(transcript_excerpt),
            seconds: clipSeconds(clip),
            segments: segmentsOf({ ...clip, transcript_excerpt }),
          },
        ],
  };
}

type Spans = Pick<ClipRow, "segments" | "start_seconds" | "end_seconds"> & {
  transcript_excerpt?: string | null;
};

/** Ordered source passages; older clips have none and are one continuous window. */
export function segmentsOf(clip: Spans): ClipSegment[] {
  if (clip.segments?.length) return clip.segments;
  return [
    {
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

/** What the owner decided: the version they keep, none of them, or nothing yet. */
export type Decision = { kept: number | null; refused: boolean; note: string | null };

export function decisionOf(clip: Pick<ClipRow, "campaign_feedback" | "chosen_version">): Decision {
  const verdict = clip.campaign_feedback?.[0];
  if (verdict?.kind === "bad") return { kept: null, refused: true, note: verdict.note };
  const kept = clip.chosen_version ?? (verdict ? 1 : null);
  return { kept, refused: false, note: null };
}

/** Nothing decided yet: neither kept nor refused. */
export const isOpen = (decision: Decision) => decision.kept === null && !decision.refused;

/** What the clips of a video wait for: "3 clips prêts, deux versions chacun", then "1 gardé, 2 à choisir". */
export function clipsLeft(
  clips: Array<Pick<ClipRow, "campaign_feedback" | "chosen_version" | "second_version">>,
  t: Translator,
): string {
  const decisions = clips.map(decisionOf);
  const open = decisions.filter(isOpen).length;
  if (open === clips.length) {
    const twice = clips.every((clip) => clip.second_version !== null);
    return t(twice ? "ws.home.readyTwice" : "ws.home.ready", { count: open });
  }
  const kept = decisions.filter((decision) => decision.kept !== null).length;
  return [
    kept > 0 ? t("ws.bench.clipsKept", { count: kept }) : null,
    open > 0 ? t("ws.bench.clipsLeft", { count: open }) : null,
  ]
    .filter(Boolean)
    .join(", ");
}

/**
 * Where a moment of the rendered clip comes from in the source. Transitions make
 * the file slightly shorter than its passages, so the clip is stretched onto them.
 */
export function sourcePosition(
  segments: ClipSegment[],
  clipTime: number,
  clipDuration: number,
): { index: number; seconds: number } {
  const total = lengthOf(segments);
  let left = clipDuration > 0 ? (Math.min(clipTime, clipDuration) / clipDuration) * total : 0;
  for (const [index, segment] of segments.entries()) {
    const seconds = segment.end - segment.start;
    if (left <= seconds || index === segments.length - 1)
      return { index, seconds: segment.start + Math.min(left, seconds) };
    left -= seconds;
  }
  return { index: 0, seconds: segments[0]?.start ?? 0 };
}

/** The reverse: when a passage starts in the rendered clip. */
export function clipTimeOf(segments: ClipSegment[], index: number, clipDuration: number): number {
  const total = lengthOf(segments);
  return total > 0 ? (lengthOf(segments.slice(0, index)) / total) * clipDuration : 0;
}

export function lengthOf(segments: ClipSegment[]): number {
  return segments.reduce((sum, segment) => sum + (segment.end - segment.start), 0);
}

/** Written between the words for the judge of the editor (heard, in v4/voice.py): a cut, a silence. */
const EDITOR_MARKS = /\||\(\d+,\d s de silence\)/g;

/** The first words of a clip, cut between two of them. */
export function openingWords(said: string, most = 72): string {
  const words = said.replace(EDITOR_MARKS, " ").replace(/\s+/g, " ").trim();
  if (words.length <= most) return words;
  const cut = words.lastIndexOf(" ", most);
  return `${words.slice(0, cut > 0 ? cut : most).replace(/[\s,;:.!?…]+$/, "")}…`;
}
