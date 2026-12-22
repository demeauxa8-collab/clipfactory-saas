"use client";

import * as React from "react";
import { FIRST_REASONS, type ReasonCode } from "@/components/agency/reasons";
import { CLIPS, type JudgeClip } from "../_data/clips";

export type Verdict = { state: "kept" } | { state: "refused"; reason: ReasonCode; left?: number };
type State = {
  cursor: number;
  /** Which opening each clip plays: 0 is the one the pipeline would post. */
  starts: Record<string, number>;
  verdicts: Record<string, Verdict>;
  /** Decided last, first to be undone. */
  trail: string[];
};
type Action =
  | { type: "go"; index: number }
  | { type: "step"; by: number }
  | { type: "decide"; id: string; verdict: Verdict; stay?: boolean }
  | { type: "undo"; id?: string }
  | { type: "start"; id: string; index: number };

const nextOpen = (verdicts: State["verdicts"], from: number) => {
  for (let i = 1; i <= CLIPS.length; i++) {
    const index = (from + i) % CLIPS.length;
    if (!verdicts[CLIPS[index]!.id]) return index;
  }
  return from;
};

function reduce(state: State, action: Action): State {
  switch (action.type) {
    case "go":
      return { ...state, cursor: action.index };
    case "step":
      return { ...state, cursor: Math.min(CLIPS.length - 1, Math.max(0, state.cursor + action.by)) };
    case "decide": {
      const verdicts = { ...state.verdicts, [action.id]: action.verdict };
      const trail = [...state.trail.filter((id) => id !== action.id), action.id];
      return { ...state, verdicts, trail, cursor: action.stay ? state.cursor : nextOpen(verdicts, state.cursor) };
    }
    case "undo": {
      const id = action.id ?? state.trail.at(-1);
      if (!id) return state;
      const verdicts = { ...state.verdicts };
      delete verdicts[id];
      return {
        ...state,
        verdicts,
        trail: state.trail.filter((other) => other !== id),
        cursor: CLIPS.findIndex((clip) => clip.id === id),
      };
    }
    case "start":
      return { ...state, starts: { ...state.starts, [action.id]: action.index } };
  }
}

export type Judge = ReturnType<typeof useJudge>;

/** The batch, one cursor, and the four gestures the three screens share. */
export function useJudge(initial?: Partial<State>) {
  const [state, dispatch] = React.useReducer(reduce, { cursor: 0, starts: {}, verdicts: {}, trail: [], ...initial });
  const clip = CLIPS[state.cursor]!;
  const startOf = (one: JudgeClip) => state.starts[one.id] ?? 0;
  return {
    clips: CLIPS,
    clip,
    cursor: state.cursor,
    verdicts: state.verdicts,
    last: state.trail.at(-1),
    kept: CLIPS.filter((one) => state.verdicts[one.id]?.state === "kept"),
    open: CLIPS.filter((one) => !state.verdicts[one.id]),
    startOf,
    go: (index: number) => dispatch({ type: "go", index }),
    step: (by: number) => dispatch({ type: "step", by }),
    keep: (id = clip.id) => dispatch({ type: "decide", id, verdict: { state: "kept" } }),
    refuse: (reason: ReasonCode, id = clip.id, left?: number) =>
      dispatch({ type: "decide", id, verdict: { state: "refused", reason, left } }),
    undo: (id?: string) => dispatch({ type: "undo", id }),
    /** The next opening of a clip, or the one asked for. The rest of the clip does not move. */
    other: (one: JudgeClip = clip, index = (startOf(one) + 1) % one.starts.length) =>
      dispatch({ type: "start", id: one.id, index }),
  };
}

/**
 * One key per gesture, on every screen: G keeps, 1 to 7 refuse and say why, D plays
 * another opening, Z takes the last answer back. Letters typed in a field stay letters.
 */
export function useKeys(judge: Judge, more: Record<string, () => void> = {}) {
  const latest = React.useRef({ judge, more });
  latest.current = { judge, more };
  React.useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
      if ((event.target as HTMLElement).closest?.("input,textarea,[data-own-keys]")) return;
      const { judge: j, more: extra } = latest.current;
      const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
      const digit = Number(key);
      const act =
        extra[key] ??
        (key === "g"
          ? () => j.keep()
          : key === "d"
            ? () => j.other()
            : key === "z"
              ? () => j.undo()
              : digit >= 1 && digit <= FIRST_REASONS.length
                ? () => j.refuse(FIRST_REASONS[digit - 1]!)
                : undefined);
      if (!act) return;
      event.preventDefault();
      act();
    };
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);
}

/** What leaving now says about a clip: the start did not hook, it drags, or the payoff never came. */
export const reasonAt = (seconds: number, total: number): ReasonCode =>
  seconds < 3 ? "accroche_faible" : seconds > total - 4 ? "chute_absente" : "trop_long";
