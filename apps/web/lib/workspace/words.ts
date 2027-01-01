// The words a clip writes on its pictures, as its owner wants them. The worker numbers them when it
// delivers the clip (pipeline/v4/respell.py) and makes the film again when they change.
import { clipTimeOf, type ClipSegment } from "@/lib/workspace/clip";

/** What the server takes (services/corrections.py). */
export const WORD_MAX = 40;
export const CORRECTIONS_MAX = 20;

type Texts = Record<string, string>;
export type StoredWords = {
  clip_id: string;
  version: number;
  words: Array<{ kind: "title" | "said" | "added"; at: number; text: string }>;
  /** What some of them become, by number; nothing for a word that goes. */
  asked: Texts;
  /** The same, in the film as it is now. */
  made: Texts;
  corrections: number;
  /** Times the film was made again. */
  renders: number;
  failed_at: string | null;
  kept_until: string;
};

export type FilmWord = {
  /** Its number in the film. */
  n: number;
  kind: "title" | "said" | "added";
  /** When it is written, in milliseconds of the clip. */
  at: number;
  /** As its owner wants it; nothing once they took it away. */
  text: string;
  /** The film does not say it yet. */
  coming: boolean;
  /** Taken away, and not joined to the word before: it is still shown, to be put back. */
  gone: string | null;
};

export type FilmWords = {
  clipId: string;
  version: number;
  words: FilmWord[];
  waiting: boolean;
  failed: boolean;
  renders: number;
  /** Why its words cannot be changed any more. */
  closed: "expired" | "ceiling" | null;
};

export type Edit = { clip_id: string; version: number; word: number; was: string; becomes: string };

export function readWords(row: StoredWords, now: number): FilmWords {
  const { words, asked, made } = row;
  const coming = words.map((_, n) => asked[n] !== made[n]);
  let joined = false; // to a word before, that was written otherwise
  return {
    clipId: row.clip_id,
    version: row.version,
    words: words.map(({ kind, at, text }, n) => {
      const wanted = asked[n] ?? text;
      if (wanted) joined = wanted !== text;
      return { n, kind, at, text: wanted, coming: coming[n]!, gone: wanted || joined ? null : text };
    }),
    waiting: coming.includes(true),
    failed: row.failed_at !== null,
    renders: row.renders,
    closed:
      Date.parse(row.kept_until) <= now ? "expired" : row.corrections >= CORRECTIONS_MAX ? "ceiling" : null,
  };
}

/** The films once these edits are taken: what the page shows before it is read again. */
export function withEdits(rows: StoredWords[], edits: Edit[]): StoredWords[] {
  return rows.map((row) => {
    const mine = edits.filter((edit) => edit.clip_id === row.clip_id && edit.version === row.version);
    if (mine.length === 0) return row;
    const asked = { ...row.asked, ...Object.fromEntries(mine.map(({ word, becomes }) => [word, becomes])) };
    return { ...row, asked, failed_at: null };
  });
}

/** A word may begin one picture before its passage does. */
const FRAME_MS = 40;

/** What is said, passage by passage. */
export function byPassage(words: FilmWord[], segments: ClipSegment[], seconds: number): FilmWord[][] {
  const starts = segments.map((_, index) => clipTimeOf(segments, index, seconds) * 1000);
  const passages: FilmWord[][] = segments.map(() => []);
  for (const word of words) {
    if (word.kind !== "said") continue;
    const index = starts.findLastIndex((start) => start <= word.at + FRAME_MS);
    passages[Math.max(0, index)]?.push(word);
  }
  return passages;
}

/** Notes nobody says, one list of words each. */
export function notesOf(words: FilmWord[]): FilmWord[][] {
  const notes = new Map<number, FilmWord[]>();
  for (const word of words)
    if (word.kind === "added") notes.set(word.at, [...(notes.get(word.at) ?? []), word]);
  return [...notes.values()];
}

/** One or two words that follow each other, in one film. */
export type Place = { film: FilmWords; words: FilmWord[] };

/** The word to take with this one, when the machine heard one word as two: in the same text, before it stops. */
export function wordAfter(text: FilmWord[], word: FilmWord): FilmWord | null {
  if (!word.text || /[.!?…]$/.test(word.text)) return null;
  return text.slice(text.indexOf(word) + 1).find((other) => other.text) ?? null;
}

const MARKS = "[\\s,.;:…«»\"“”!?()*]*";
const PARTS = new RegExp(`^(${MARKS})(.*?)(${MARKS})$`, "su");
const ELISION = /^(?:[cdjlmnst]|qu|jusqu|lorsqu|puisqu|quoiqu)['’]/iu;
const POSSESSIVE = /['’]s$/iu;

const partsOf = (text: string) => (PARTS.exec(text) ?? ["", "", text, ""]).slice(1) as [string, string, string];

/** A word without the marks of its sentence: what its owner corrects. */
export const plain = (text: string) => partsOf(text)[1];
export const textOf = (words: FilmWord[]) => words.map(({ text }) => text).join(" ");

/** « d'Adidace, » is « d' », « Adidace » and « , ». */
function nameIn(text: string): [string, string, string] {
  const [before, word, after] = partsOf(text);
  const start = ELISION.exec(word)?.[0] ?? "";
  const end = POSSESSIVE.exec(word)?.[0] ?? "";
  const name = word.slice(start.length, word.length - end.length);
  return name ? [before + start, name, end + after] : [before, word, after];
}
const sameName = (one: string, other: string) =>
  nameIn(one)[1].toLowerCase() === nameIn(other)[1].toLowerCase();

/** Everywhere else this video writes the same thing: in this film, the other version, the other clips. */
export function elsewhere(films: FilmWords[], place: Place): Place[] {
  const found: Place[] = [];
  for (const film of films) {
    if (film.closed) continue;
    const words = film.words.filter(({ text }) => text);
    for (let i = 0; i + place.words.length <= words.length; i++) {
      const here = words.slice(i, i + place.words.length);
      if (here.some((word) => film === place.film && place.words.includes(word))) continue;
      if (here.some((word, k) => word.kind !== here[0]!.kind || !sameName(word.text, place.words[k]!.text))) continue;
      found.push({ film, words: here });
      i += here.length - 1;
    }
  }
  return found;
}

/** A name is wrong everywhere; « un » is rarely wrong twice. */
export const likelyEverywhere = (text: string) => {
  const name = nameIn(text)[1];
  return name.length > 3 || name !== name.toLowerCase();
};

/** What is typed takes the place of the words, and of their marks when it brings its own. */
export function edits({ film, words }: Place, typed: string): Edit[] {
  const [before, , after] = partsOf(words.map(({ text, gone }) => text || (gone ?? "")).join(" "));
  const [ownBefore, word, ownAfter] = partsOf(typed.trim());
  return written(film, words, (ownBefore || before) + word + (ownAfter || after));
}

/** The same word somewhere else keeps what stands around it there: « d'Adidas », « Adidas ! ». */
export function editsElsewhere(places: Place[], from: Place, typed: string): Edit[] {
  const [, old] = nameIn(textOf(from.words));
  const [, name] = nameIn(typed.trim());
  return places.flatMap(({ film, words }) => {
    const [before, here, after] = nameIn(textOf(words));
    const capital = here[0] !== here[0]!.toLowerCase() && old[0] === old[0]!.toLowerCase();
    return written(film, words, before + (capital ? name[0]!.toUpperCase() + name.slice(1) : name) + after);
  });
}

export const removal = ({ film, words }: Place): Edit[] => written(film, words, "");

const written = (film: FilmWords, words: FilmWord[], text: string): Edit[] =>
  words.map((word, k) => ({
    clip_id: film.clipId,
    version: film.version,
    word: word.n,
    was: word.text,
    becomes: k === 0 ? text : "",
  }));
