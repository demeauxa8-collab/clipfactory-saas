import assert from "node:assert/strict";
import { test } from "node:test";
import { pageAfterSignIn, safeProtectedPath, signInDestination, videoWaiting } from "./redirect";

const SITE = "https://www.example.com";

/** What Go's html/template writes for a value placed after the "?" of a link. */
const inLink = (value: string) => new URLSearchParams(`next=${encodeURIComponent(value)}`).get("next");

test("a path of the app is kept, with its search and its anchor", () => {
  for (const path of ["/app", "/app/campaigns/new", "/app/jobs/1?a=1&b=2#clips", "/app/admin?stop=kept"]) {
    assert.equal(safeProtectedPath(path), path);
    assert.equal(signInDestination(path), path);
  }
});

test("an e-mail link leads to the page the visitor asked for at sign-in", () => {
  for (const page of ["/app/campaigns/new", "/app/jobs/1?a=1&b=2#clips"]) {
    // The address the login page gives Supabase, which hands it back in {{ .RedirectTo }}.
    const redirectTo = `${SITE}/auth/callback?next=${encodeURIComponent(page)}`;
    assert.equal(signInDestination(inLink(redirectTo)), page);
  }
});

test("a link Supabase sent on its own, back to the bare site, leads to the app", () => {
  for (const redirectTo of [SITE, `${SITE}/`, `${SITE}/auth/callback`, "", null, undefined]) {
    assert.equal(signInDestination(redirectTo), "/app");
  }
});

test("no address leads out of the app", () => {
  const outside = [
    "https://evil.example",
    "https://evil.example/app/campaigns",
    "//evil.example/app",
    "/\\evil.example/app",
    "\\\\evil.example/app",
    "https:evil.example/app",
    "javascript:alert(1)",
    "data:text/html,/app",
    "/login",
    "/app/../login",
    "/application",
    "app",
    " /app",
  ];
  for (const address of outside) {
    assert.equal(signInDestination(address), "/app", address);
    // The same address, hidden one level down in a link.
    assert.equal(
      signInDestination(`https://evil.example/app?next=${encodeURIComponent(address)}`),
      "/app",
      `inside: ${address}`,
    );
  }
});

test("an address that names two pages, or two videos, still opens the sign-in page", () => {
  const twice = (value: string) => [value, value] as unknown as string;
  assert.equal(pageAfterSignIn({ next: twice("/app/billing") }), "/app");
  assert.equal(pageAfterSignIn({ next: "/app/billing", video: twice("abcdefghijk") }), "/app/billing");
});

test("the video pasted on the site is waiting in the app after sign-in", () => {
  const address = "https://www.youtube.com/watch?v=abcdefghijk&list=PL123";
  for (const video of ["abcdefghijk", address, `Regarde ${address}`, "youtu.be/abcdefghijk"]) {
    const page = pageAfterSignIn({ video });
    assert.equal(page, "/app?video=abcdefghijk", video);
    assert.equal(videoWaiting(page), "abcdefghijk");
    // By e-mail, or back from Google: the same page.
    assert.equal(signInDestination(`${SITE}/auth/callback?next=${encodeURIComponent(page)}`), page);
  }
});

test("anything else pasted there is dropped, and the page asked for is kept", () => {
  for (const video of ["", "un titre", "https://www.youtube.com/@chaine", "https://evil.example/app", null, undefined]) {
    assert.equal(pageAfterSignIn({ video, next: "/app/billing" }), "/app/billing");
  }
  assert.equal(pageAfterSignIn({ next: "https://evil.example" }), "/app");
  assert.equal(videoWaiting("/app/billing"), null);
});
