/**
 * The lab's clips have no sound: their captions follow this clock instead.
 * Read by the page and by ops/agency-lab/openings.mjs, so a picture and its words end together.
 */
const WORDS_PER_SECOND = 2.6;
const HEAD = 0.15;
const TAIL = 0.45;

export type Word = { text: string; from: number; to: number };

/** French punctuation stays with the word before it, an opening quote with the word after. */
const split = (text: string) => text.replace(/([«:;?!»])/g, "$1").split(/ +/).filter(Boolean);

export function timeWords(text: string, start = HEAD): Word[] {
  let at = start;
  return split(text).map((word) => {
    const from = at;
    at += 1 / WORDS_PER_SECOND + (/[.!?…](?:\s?»)?$/.test(word) ? 0.24 : /[,:;]$/.test(word) ? 0.1 : 0);
    return { text: word, from, to: at };
  });
}

export const secondsOf = (text: string) => (timeWords(text).at(-1)?.to ?? 0) + TAIL;

/** Two or three words at a time, as a vertical clip shows them. */
export function captionLines(words: Word[]): Word[][] {
  const lines: Word[][] = [];
  for (const word of words) {
    const line = lines.at(-1);
    const last = line?.at(-1);
    const fits =
      line && last && line.length < 3 && !/[.:,!?»]$/.test(last.text) && [...line, word].map((w) => w.text).join(" ").length <= 15;
    if (fits) line.push(word);
    else lines.push([word]);
  }
  return lines;
}
