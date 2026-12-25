const TIGHT = "\u00a0";

/** Spacing for a text nobody typeset: a quote, a question mark or half a number never starts a line. */
export function typeset(text: string): string {
  return text
    .replace(/« /g, `«${TIGHT}`)
    .replace(/ (?=[»?!:;%€])/g, TIGHT)
    .replace(/(?<=\d) (?=\d{3}(?!\d))/g, TIGHT);
}
