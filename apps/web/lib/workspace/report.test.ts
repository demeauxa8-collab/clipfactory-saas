import assert from "node:assert/strict";
import { test } from "node:test";

import { REPORT_MAX, reportBody, saysSomething, type ReportScreen } from "./report";

const SCREEN: ReportScreen = { path: "/app/clips/42", width: 390.4, height: 844, locale: "fr", theme: "blanc" };
const sent = (...args: Parameters<typeof reportBody>) => JSON.parse(JSON.stringify(reportBody(...args)));

test("a report says where it comes from, and nothing the privacy page does not list", () => {
  assert.deepEqual(sent("  Le son manque.  ", { clipId: "c1" }, SCREEN), {
    message: "Le son manque.",
    page: "/app/clips/42",
    clip_id: "c1",
    seen: { width: 390, height: 844, locale: "fr", theme: "blanc" },
  });
});

test("what follows the path never leaves: it can open a session", () => {
  for (const path of ["/auth/callback?token_hash=secret", "/app#access_token=secret"])
    assert.ok(!JSON.stringify(sent("Rien ne bouge", {}, { ...SCREEN, path })).includes("secret"));
});

test("long texts are cut to what the API takes, instead of being refused", () => {
  const long = "x".repeat(5000);
  const body = sent(long, { jobId: "j1", error: long }, { ...SCREEN, path: `/${long}`, version: long });
  assert.deepEqual(
    [body.message.length, body.page.length, body.seen.error.length, body.seen.version.length],
    [REPORT_MAX, 200, 200, 40],
  );
});

test("a few letters are needed, spaces are not letters", () => {
  assert.ok(!saysSomething("     "));
  assert.ok(!saysSomething(" ok "));
  assert.ok(!saysSomething("😀😀"), "two for the API");
  assert.ok(saysSomething("bug"));
});
