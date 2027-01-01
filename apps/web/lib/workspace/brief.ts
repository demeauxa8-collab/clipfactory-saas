// The brief of the campaign a video is clipped for: pasted by its owner, read by the worker, which
// then holds every version against it (apps/worker/app/pipeline/v4/rules.py).

export const BRIEF_MAX = 6000;
/** What is left before the API refuses it. It counts characters: an emoji is one. */
export const briefLeft = (pasted: string) => BRIEF_MAX - Array.from(pasted.trim()).length;

/** Its length, what the post must carry, what the clip is made of, what its owner does around it. */
export type RuleKind = "length" | "tags" | "clip" | "yours";
export type Rule = {
  /** The words of the brief. */
  brief: string;
  kind: RuleKind;
};
export type Check = Rule & {
  /** "yours": nobody can know it by reading the clip. */
  verdict: "kept" | "broken" | "yours";
  /** Of the clip, that prove it; of the post, for its tags. */
  words: string[];
  seconds: number | null;
};

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const text = (value: unknown): string => (typeof value === "string" ? value.trim() : "");
const KINDS: readonly unknown[] = ["length", "tags", "clip"] satisfies RuleKind[];

const readRule = (row: Record<string, unknown>): Rule => ({
  brief: text(row.brief),
  kind: KINDS.includes(row.kind) ? (row.kind as RuleKind) : "yours",
});

/** Null when nobody has read the brief: not yet, or it could not be done. */
export const readRules = (value: unknown): Rule[] | null =>
  Array.isArray(value) ? value.filter(isObject).map(readRule).filter((rule) => rule.brief) : null;

/** What is not known to be kept or broken is for its owner to look at. */
export const readChecks = (value: unknown): Check[] =>
  (Array.isArray(value) ? value.filter(isObject) : [])
    .map((row) => ({
      ...readRule(row),
      verdict: row.verdict === "kept" || row.verdict === "broken" ? (row.verdict as Check["verdict"]) : "yours",
      words: Array.isArray(row.words) ? row.words.map(text).filter(Boolean) : [],
      seconds: typeof row.seconds === "number" ? row.seconds : null,
    }))
    .filter((check) => check.brief);

export const breaksItsBrief = (checks: Check[]) => checks.some((check) => check.verdict === "broken");

/** The rules of the clip, by what is known of each, then what its owner does around the post. */
export function byVerdict(checks: Check[]) {
  const posting = checks.filter(({ kind }) => kind === "tags" || kind === "yours");
  const ofTheClip = (verdict: Check["verdict"]) =>
    checks.filter((check) => check.verdict === verdict && !posting.includes(check));
  return { broken: ofTheClip("broken"), open: ofTheClip("yours"), kept: ofTheClip("kept"), posting };
}

/** What the campaign wants written in the post. */
export const tagsOf = (checks: Check[]) => [
  ...new Set(checks.filter((check) => check.kind === "tags").flatMap((check) => check.words)),
];

const isTag = (words: string) => /^[#@]\S+$/.test(words);

/** A text to post with what its campaign wants beside it: a sentence on its line, the tags together. */
export const withTags = (caption: string, wanted: string[]): string =>
  [caption, ...wanted.filter((words) => !isTag(words)), wanted.filter(isTag).join(" ")].filter(Boolean).join("\n\n");

/** What to paste under the clip that was kept. Null when its campaign asks for nothing there: any caption will do. */
export function captionOf({
  text: written,
  otherTexts,
  checks,
}: {
  text: string | null;
  otherTexts: string[];
  checks: Check[];
}): string | null {
  const wanted = tagsOf(checks);
  return wanted.length > 0 ? withTags(written ?? otherTexts[0] ?? "", wanted) : null;
}
