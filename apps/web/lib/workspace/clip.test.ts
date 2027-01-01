import assert from "node:assert/strict";
import { test } from "node:test";
import { clipTimeOf, openingWords, readClip, sourcePosition } from "./clip";

test("the first words of a clip read like a sentence, without the marks the editor writes for its judge", () => {
  assert.equal(
    openingWords("Un matin la porte était ouverte. | Ma grand-mère vivait seule."),
    "Un matin la porte était ouverte. Ma grand-mère vivait seule.",
  );
  assert.equal(openingWords("Non. (1,2 s de silence) | Jamais. | Et pourtant."), "Non. Jamais. Et pourtant.");
  assert.equal(openingWords("Il gagne (vraiment) 1,2 s de moins."), "Il gagne (vraiment) 1,2 s de moins.");
});

test("cut between two words, a clip never ends on a mark", () => {
  assert.equal(openingWords("Il a tout vendu. | Sa maison aussi", 18), "Il a tout vendu…");
  assert.equal(openingWords("Il a tout vendu."), "Il a tout vendu.");
});

/** Two passages of 10 seconds, the first one cut down to 6 in the edit. */
const TIGHT = [
  { start: 100, end: 110, at: 0 },
  { start: 40, end: 50, at: 6 },
];

test("a passage starts where the edit put it, whatever was cut out of the ones before", () => {
  assert.equal(clipTimeOf(TIGHT, 0, 16), 0);
  assert.equal(clipTimeOf(TIGHT, 1, 16), 6);
  assert.deepEqual(sourcePosition(TIGHT, 3, 16), { index: 0, seconds: 105 });
  assert.deepEqual(sourcePosition(TIGHT, 6, 16), { index: 1, seconds: 40 });
  assert.deepEqual(sourcePosition(TIGHT, 11, 16), { index: 1, seconds: 45 });
  assert.deepEqual(sourcePosition(TIGHT, 99, 16), { index: 1, seconds: 50 });
});

test("a clip made before its edit was written down is stretched evenly onto its passages", () => {
  const older = TIGHT.map(({ start, end }) => ({ start, end }));
  assert.equal(clipTimeOf(older, 1, 16), 8);
  assert.deepEqual(sourcePosition(older, 4, 16), { index: 0, seconds: 105 });
  assert.deepEqual(sourcePosition(older, 12, 16), { index: 1, seconds: 45 });
  // the length of the film is not known yet
  assert.deepEqual(sourcePosition(older, 4, 0), { index: 0, seconds: 100 });
});

test("the start of a passage is read as stored, and never made up", () => {
  const passages = (...at: unknown[]) =>
    readClip({ segments: at.map((value, n) => ({ start: n * 20, end: n * 20 + 10, at: value })) }).segments;
  assert.deepEqual(passages(0, 6)?.map((passage) => passage.at), [0, 6]);
  assert.deepEqual(passages(0, null)?.map((passage) => passage.at), [0, undefined]);
  // two shots of one passage: it starts with the first
  const one = readClip({ segments: [{ start: 0, end: 5, at: 2 }, { start: 5.2, end: 9, at: 6.5 }] }).segments;
  assert.deepEqual(one, [{ start: 0, end: 9, at: 2, transcript_excerpt: undefined }]);
});
