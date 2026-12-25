import assert from "node:assert/strict";
import { test } from "node:test";
import { linksIn, withScheme } from "./links";

test("the link is taken out of the sentence it was sent in", () => {
  assert.deepEqual(linksIn("Regarde ça (https://youtu.be/abcdefghijk), c'est fou."), [
    "https://youtu.be/abcdefghijk",
  ]);
});

test("a list gives every link once, whatever separates them", () => {
  assert.deepEqual(
    linksIn("https://youtu.be/aaaaaaaaaaa\nyoutube.com/watch?v=bbbbbbbbbbb  https://youtu.be/aaaaaaaaaaa"),
    ["https://youtu.be/aaaaaaaaaaa", "https://youtube.com/watch?v=bbbbbbbbbbb"],
  );
});

test("a text without a link gives nothing", () => {
  assert.deepEqual(linksIn("la vidéo d'hier et/ou celle de lundi"), []);
});

test("only a known site gets its scheme back", () => {
  assert.equal(withScheme(" m.youtube.com/live/abcdefghijk "), "https://m.youtube.com/live/abcdefghijk");
  assert.equal(withScheme("un titre"), "un titre");
});
