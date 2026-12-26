import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { shortSource, sourceUrlAt, youtubeId } from "./video";

const LINKS: Array<{ link: string; video: string | null }> = JSON.parse(
  readFileSync(join(import.meta.dirname, "../../../../tests/video_links.json"), "utf8"),
);

test("the field and the API agree on what is one video", () => {
  assert.ok(LINKS.some(({ video }) => video) && LINKS.some(({ video }) => !video));
  for (const { link, video } of LINKS) assert.equal(youtubeId(link), video, link);
});

test("what is not an address is not a video", () => {
  for (const text of ["", "un titre", "youtu.be/dQw4w9WgXcQ", "https://"]) assert.equal(youtubeId(text), null, text);
});

test("a video of another site, sent before, keeps its address", () => {
  assert.equal(shortSource("https://vimeo.com/123456789"), "vimeo.com/123456789");
  assert.equal(sourceUrlAt("https://vimeo.com/123456789", 12), "https://vimeo.com/123456789");
  assert.equal(sourceUrlAt("https://youtube.com/live/dQw4w9WgXcQ", 12.7), "https://youtu.be/dQw4w9WgXcQ?t=12");
});
