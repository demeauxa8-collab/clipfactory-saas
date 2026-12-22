"use client";

import * as React from "react";
import { ANSWERS, CLIPS, type JudgeClip } from "../_data/clips";
import { timeWords } from "../_data/timing";
import type { Cut } from "./trimmer";

/** What the editor changed on one clip after the client spoke. */
export type Fix = {
  cut: Cut;
  /** The caption being corrected, as it now reads. */
  line: string;
  /** The editor's own export, instead of the machine's. */
  file?: string;
  done: boolean;
};

/** The words on screen around the second the client named: the ones they are likely talking about. */
export function lineAt(clip: JudgeClip, start: number, at: number) {
  const opening = clip.starts[start]!;
  const words = [...timeWords(opening.say), ...timeWords(clip.rest, opening.seconds + 0.1)];
  const here = Math.max(0, words.findLastIndex((word) => word.from <= at));
  let from = here;
  while (from > 0 && !/[.!?…]$/.test(words[from - 1]!.text)) from--;
  let to = here;
  while (to < words.length - 1 && !/[.!?…]$/.test(words[to]!.text)) to++;
  return words
    .slice(from, to + 1)
    .map((word) => word.text)
    .join(" ");
}

export const lengthOf = (clip: JudgeClip, start = 0) => clip.starts[start]!.seconds + clip.bodySeconds;

/** The words that were retyped, before and after: "ninety-one" became "eighty-one". */
export function changedWords(was: string, now: string) {
  const [before, after] = [was.split(" "), now.split(" ")];
  if (before.length !== after.length) return was === now ? [] : [[was, now] as const];
  return before.flatMap((word, index) => (word === after[index] ? [] : [[word, after[index]!] as const]));
}

/** The clips the client sent back, one after the other, and what was done to each. */
export function useBack() {
  const sent = React.useMemo(
    () =>
      CLIPS.filter((clip) => ANSWERS[clip.id]).map((clip) => {
        const wrong = ANSWERS[clip.id]!.misheard;
        return wrong ? { ...clip, rest: clip.rest.replace(...wrong) } : clip;
      }),
    [],
  );
  const todo = sent.filter((clip) => ANSWERS[clip.id]!.state === "change");
  const [at, setAt] = React.useState(0);
  const [fixes, setFixes] = React.useState<Record<string, Fix>>(() =>
    Object.fromEntries(
      todo.map((clip) => [
        clip.id,
        { cut: { start: 0, end: lengthOf(clip) }, line: lineAt(clip, 0, ANSWERS[clip.id]!.at ?? 0), done: false },
      ]),
    ),
  );
  const clip = todo[at]!;
  /** The clip as it now reads, for the captions of the film. */
  const now = { ...clip, rest: clip.rest.replace(lineAt(clip, 0, ANSWERS[clip.id]!.at ?? 0), fixes[clip.id]!.line) };
  const change = (part: Partial<Fix>, id = clip.id) =>
    setFixes((all) => ({ ...all, [id]: { ...all[id]!, ...part } }));
  return {
    sent,
    todo,
    clip,
    now,
    at,
    go: setAt,
    answer: ANSWERS[clip.id]!,
    fix: fixes[clip.id]!,
    fixes,
    change,
    /** Fixed, or replaced: on to the next one that waits. */
    done: (part: Partial<Fix> = {}) => {
      change({ ...part, done: true });
      const next = todo.findIndex((one, index) => index !== at && !fixes[one.id]!.done);
      if (next >= 0) setAt(next);
    },
    ready: todo.filter((one) => fixes[one.id]!.done).length,
    count: {
      ok: sent.filter((one) => ANSWERS[one.id]!.state === "ok").length,
      change: todo.length,
      no: sent.filter((one) => ANSWERS[one.id]!.state === "no").length,
    },
  };
}
export type Back = ReturnType<typeof useBack>;

/** G says "fixed" here as it says "keep" when sorting; the arrows go from one change to the next. */
export function useDoneKey(back: Back) {
  const latest = React.useRef(back);
  latest.current = back;
  React.useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
      if ((event.target as HTMLElement).closest?.("input,textarea,[data-own-keys]")) return;
      const { at, todo, go, done } = latest.current;
      if (event.key.toLowerCase() === "g") done();
      else if (event.key === "ArrowDown" || event.key === "ArrowRight") go(Math.min(todo.length - 1, at + 1));
      else if (event.key === "ArrowUp" || event.key === "ArrowLeft") go(Math.max(0, at - 1));
      else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);
}
