import raw from "./clips.json";
import { secondsOf } from "./timing";

/**
 * One batch, in the order the pipeline believes in it: the first clip is the one it
 * would post. Invented client, people and stories; the photos are licensed ones and
 * nobody in them said any of this (public/media/podcast/CREDITS.md).
 */
const MEDIA = "/lab/agency/media/j-";
const LETTERS = ["a", "b", "c"] as const;

/** One of the openings the editor prepared: another first sentence, another first picture. */
export type Start = {
  say: string;
  /** Why this start could take off, or what stops it: one sentence, never a mark. */
  why: string;
  film: string;
  poster: string;
  seconds: number;
  /** Where the face is, 0 to 1 across and down the frame: a slice or a band keeps it in view. */
  focus: string;
};
export type JudgeClip = {
  id: string;
  episode: number;
  /** Second of the episode the clip comes from. */
  at: number;
  starts: Start[];
  /** What follows, whatever the opening. */
  rest: string;
  body: string;
  bodySeconds: number;
  /** Twelve pictures of the whole clip, side by side. */
  strip: string;
};

export const CLIPS: JudgeClip[] = raw.clips.map((clip) => ({
  id: clip.id,
  episode: clip.episode,
  at: clip.at,
  starts: clip.starts.map((start, index) => ({
    say: start.say,
    why: start.why,
    focus: start.focus.map((share) => `${share * 100}%`).join(" "),
    film: `${MEDIA}${clip.id}-${LETTERS[index]}.mp4`,
    poster: `${MEDIA}${clip.id}-${LETTERS[index]}.jpg`,
    seconds: secondsOf(start.say),
  })),
  rest: clip.rest,
  body: `${MEDIA}${clip.id}-r.mp4`,
  bodySeconds: secondsOf(clip.rest),
  strip: `${MEDIA}${clip.id}-strip.jpg`,
}));

export const CLIENT = { name: "Arrière-boutique", first: "Gaspard", full: "Gaspard Hoarau", channel: "WhatsApp" };

/** What Gaspard answered to the six clips he was sent. One person, one answer. */
export type Answer = {
  state: "ok" | "change" | "no";
  at?: number;
  note?: string;
  /** What was said, and what the captions wrote instead. */
  misheard?: [said: string, wrote: string];
};
export const ANSWERS: Record<string, Answer> = {
  serrure: { state: "ok" },
  gateau: { state: "change", at: 24, note: "La fin part trop vite. Laisse une seconde de silence." },
  enveloppe: {
    state: "change",
    at: 6.4,
    note: "Elle avait quatre-vingt-un ans, pas quatre-vingt-onze.",
    misheard: ["Quatre-vingt-un", "Quatre-vingt-onze"],
  },
  pere: { state: "ok" },
  pates: { state: "ok" },
  etoile: { state: "no", note: "Trop dur pour nous en ce moment." },
};

/** The second each clip lost one thumb, in the lab's own thumb test. `null`: watched to the end. */
export const LEFT_AT: Record<string, number | null> = {
  serrure: null,
  gateau: 1.4,
  enveloppe: null,
  pere: 15,
  pates: null,
  etoile: null,
  chaises: 2.1,
  manteau: 9,
  village: 5.2,
  prix: 0.9,
};
