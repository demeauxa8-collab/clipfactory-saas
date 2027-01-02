import assert from "node:assert/strict";
import { test } from "node:test";

import {
  byPassage,
  edits,
  editsElsewhere,
  elsewhere,
  likelyEverywhere,
  notesOf,
  readWords,
  removal,
  withEdits,
  wordAfter,
  type FilmWords,
  type StoredWords,
} from "./words";

const NOW = Date.parse("2027-01-10T12:00:00Z");

const stored = (said: string, more: Partial<StoredWords> = {}): StoredWords => ({
  clip_id: "clip",
  version: 1,
  words: said.split(" ").map((text, n) => ({ kind: "said", at: n * 200, text })),
  asked: {},
  made: {},
  corrections: 0,
  renders: 0,
  failed_at: null,
  kept_until: "2027-02-01T00:00:00Z",
  ...more,
});
const film = (said: string, more: Partial<StoredWords> = {}) => readWords(stored(said, more), NOW);
const at = (one: FilmWords, n: number, count = 1) => ({ film: one, words: one.words.slice(n, n + count) });
const shown = (one: FilmWords) => one.words.map(({ text, gone }) => text || (gone ? `-${gone}-` : "")).join(" ").trim();

test("the page shows the words as their owner wants them, and which are not in the film yet", () => {
  const one = film("chez Velo miro ce soir", { asked: { 1: "Vélomiro", 2: "", 3: "" }, made: { 3: "" } });
  assert.deepEqual(one.words.map(({ text }) => text), ["chez", "Vélomiro", "", "", "soir"]);
  assert.deepEqual(one.words.map(({ coming }) => coming), [false, true, true, false, false]);
  assert.equal(one.waiting, true);
  assert.equal(film("chez Velo", { asked: { 1: "x" }, made: { 1: "x" } }).waiting, false);
});

test("a word taken away is still shown to be put back, unless it was joined to the one before", () => {
  assert.equal(shown(film("chez Velo miro ce soir", { asked: { 3: "" } })), "chez Velo miro -ce- soir");
  assert.equal(shown(film("chez Velo miro", { asked: { 1: "Vélomiro", 2: "" } })), "chez Vélomiro");
  const [back] = edits(at(film("chez Velo", { asked: { 0: "" } }), 0), "chez");
  assert.deepEqual([back?.was, back?.becomes], ["", "chez"]);
});

test("a film is closed after its thirty days, and after twenty corrections", () => {
  assert.equal(film("a").closed, null);
  assert.equal(film("a", { kept_until: "2027-01-10T11:59:00Z" }).closed, "expired");
  assert.equal(film("a", { corrections: 20 }).closed, "ceiling");
});

test("what is typed keeps the marks around the word, or brings its own", () => {
  const one = film("«Velo, on roule !");
  const becomes = (n: number, typed: string, count = 1) => edits(at(one, n, count), typed).map((edit) => edit.becomes);
  assert.deepEqual(becomes(0, " Vélomiro "), ["«Vélomiro,"]);
  assert.deepEqual(becomes(0, "Vélomiro."), ["«Vélomiro."]);
  assert.deepEqual(becomes(0, "Vélomiro", 2), ["«Vélomiro", ""]);
  assert.deepEqual(removal(at(one, 1)), [{ clip_id: "clip", version: 1, word: 1, was: "on", becomes: "" }]);
});

test("the same name is found in the other films, whatever stands around it", () => {
  const one = film("Adidace livre, d'adidace à ADIDACE's et des adidas");
  const other = film("Les adidace! (Adidace)", { clip_id: "other", version: 2 });
  const closed = film("Adidace", { clip_id: "closed", corrections: 20 });
  const from = at(one, 0);
  const places = elsewhere([one, other, closed], from);
  assert.deepEqual(places.map(({ film, words }) => [film.clipId, words[0]!.n]), [["clip", 2], ["clip", 4], ["other", 1], ["other", 2]]);
  assert.deepEqual(
    editsElsewhere(places, from, "Adidas").map(({ becomes }) => becomes),
    ["d'Adidas", "Adidas's", "Adidas!", "(Adidas)"],
  );
});

test("corrected with its article, a name is corrected alone elsewhere", () => {
  const one = film("d'Adidace et Adidace");
  const from = at(one, 0);
  const places = elsewhere([one], from);
  assert.deepEqual(edits(from, "d'Adidas").map(({ becomes }) => becomes), ["d'Adidas"]);
  assert.deepEqual(editsElsewhere(places, from, "d'Adidas").map(({ becomes }) => becomes), ["Adidas"]);
});

test("a word heard as two is found as two, and becomes one", () => {
  const one = film("chez velo miro. Velo Miro livre, velo livre");
  const from = at(one, 1, 2);
  assert.equal(wordAfter(one.words, one.words[1]!)?.text, "miro.");
  assert.equal(wordAfter(one.words, one.words[2]!), null); // the sentence is over
  assert.equal(wordAfter(one.words, one.words.at(-1)!), null);
  const places = elsewhere([one], from);
  assert.deepEqual(
    [...edits(from, "Vélomiro"), ...editsElsewhere(places, from, "Vélomiro")].map(({ word, becomes }) => [word, becomes]),
    [[1, "Vélomiro."], [2, ""], [3, "Vélomiro"], [4, ""]],
  );
});

test("a word that opens a sentence elsewhere keeps its capital", () => {
  const one = film("il a ces chiens. Ces chiens");
  const from = at(one, 2);
  assert.deepEqual(editsElsewhere(elsewhere([one], from), from, "ses").map(({ becomes }) => becomes), ["Ses"]);
});

test("two words are not taken across the top of the picture and what is said", () => {
  const row = stored("Velo miro Velo miro");
  row.words[0]!.kind = "title";
  const one = readWords(row, NOW);
  assert.equal(elsewhere([one], at(one, 2, 2)).length, 0);
});

test("a name is offered everywhere, a small word is not", () => {
  for (const name of ["velo", "Léo", "d'Adidace", "EDF"]) assert.equal(likelyEverywhere(name), true, name);
  for (const word of ["un", "les,", "l'eau", "?"]) assert.equal(likelyEverywhere(word), false, word);
});

test("the page shows what was just asked before it is read again", () => {
  const rows = [stored("chez Velo", { failed_at: "2027-01-10T11:00:00Z" }), stored("Velo", { version: 2 })];
  const [first, second] = withEdits(rows, edits(at(readWords(rows[0]!, NOW), 1), "Vélomiro"));
  const film = readWords(first!, NOW);
  assert.equal(shown(film), "chez Vélomiro");
  assert.deepEqual([film.waiting, film.failed, second], [true, false, rows[1]]);
});

test("what is said is sorted by passage, and each note stands alone", () => {
  const row = stored("un deux trois quatre cinq");
  row.words[1]!.kind = "added";
  row.words[4]!.kind = "added";
  const { words } = readWords(row, NOW);
  const passages = byPassage(words, [{ start: 90, end: 95, at: 0 }, { start: 10, end: 12, at: 0.41 }], 7);
  assert.deepEqual(passages.map((list) => list.map(({ text }) => text)), [["un"], ["trois", "quatre"]]);
  assert.deepEqual(notesOf(words).map((list) => list.map(({ text }) => text)), [["deux"], ["cinq"]]);
});
