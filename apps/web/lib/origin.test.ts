import assert from "node:assert/strict";
import { test } from "node:test";
import { pageAfterSignIn, signInDestination } from "@/lib/auth/redirect";
import { originIn, pageview } from "@/lib/origin";

const SITE = "https://www.example.com";

test("the word of a link we posted reaches the first page of the app", () => {
  for (const word of ["tiktok", "discord", "createur", "agence"]) {
    for (const from of [`${SITE}/?de=${word}`, `${SITE}/en?lang=en&de=${word}`]) {
      for (const [asked, video] of [[{ next: "/app" }, null], [{ video: "abcdefghijk" }, "abcdefghijk"], [{}, null]] as const) {
        const page = pageAfterSignIn({ ...asked, from });
        // By e-mail, or back from Google: the page asked for comes back inside this address.
        const opened = new URL(signInDestination(`${SITE}/auth/callback?next=${encodeURIComponent(page)}`), SITE);
        assert.deepEqual(pageview(opened.pathname, opened.search), { path: "/app", de: word });
        assert.equal(opened.searchParams.get("video"), video, "the video pasted on the site is still there");
      }
    }
  }
});

test("nothing else written in an address is noted, or carried any further", () => {
  for (const written of ["TikTok", "tiktok2", "tiktok,discord", "someone@example.com", "<b>", "%", "%E0%A4%A", "constructor", ""]) {
    assert.equal(originIn(`${SITE}/?de=${written}`), null, written);
    assert.deepEqual(pageview("/app", `?de=${written}`), { path: "/app" }, written);
    assert.equal(pageAfterSignIn({ next: "/app/billing", from: `${SITE}/?de=${written}` }), "/app/billing", written);
  }
});

test("a visitor who followed none of our links goes where they went before", () => {
  for (const from of [undefined, null, "", "not an address", `${SITE}/`, `${SITE}/tarifs`, `${SITE}/?source=tiktok`]) {
    assert.equal(pageAfterSignIn({ from }), "/app");
    assert.equal(pageAfterSignIn({ next: "/app/jobs/1?a=1&b=2#clips", from }), "/app/jobs/1?a=1&b=2#clips");
    assert.equal(pageAfterSignIn({ video: "abcdefghijk", from }), "/app?video=abcdefghijk");
  }
  assert.deepEqual(pageview("/app/billing", ""), { path: "/app/billing" });
});
