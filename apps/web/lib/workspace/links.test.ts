import assert from "node:assert/strict";
import { test } from "node:test";
import { isTwitch, linksIn, pastedVideo, withScheme } from "./links";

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
  // Part of the address bar, without what the browser adds to a whole one.
  assert.deepEqual(linksIn("studio.youtube.com/video/abcdefghijk/edit"), ["https://studio.youtube.com/video/abcdefghijk/edit"]);
});

test("one video is taken out of what was pasted, a channel or a list of videos is not", () => {
  assert.equal(pastedVideo(" abcdefghijk "), "abcdefghijk");
  assert.equal(pastedVideo("https://youtu.be/abcdefghijk?t=12"), "abcdefghijk");
  for (const other of ["https://www.youtube.com/@chaine", "https://www.youtube.com/playlist?list=PL123", "bonjour", ["a", "b"], undefined]) {
    assert.equal(pastedVideo(other), null);
  }
});

test("a Twitch address is told apart from the others, with or without its scheme", () => {
  assert.ok(isTwitch("https://www.twitch.tv/videos/123"));
  assert.ok(isTwitch(" twitch.tv/quelquun "));
  assert.ok(!isTwitch("https://youtu.be/abcdefghijk"));
  assert.ok(!isTwitch("https://example.com/twitch.tv/"));
});

test("a long row of dots is read at once, on our server too", () => {
  const from = performance.now();
  assert.deepEqual(linksIn(`https://youtu.be/${".".repeat(100_000)}a`).length, 1);
  assert.deepEqual(linksIn("voilà (https://youtu.be/abcdefghijk)...!"), ["https://youtu.be/abcdefghijk"]);
  assert.ok(performance.now() - from < 1000);
});
