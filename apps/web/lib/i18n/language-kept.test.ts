import assert from "node:assert/strict";
import { test } from "node:test";
import { unstable_doesMiddlewareMatch as goesThrough } from "next/experimental/testing/server.js";
import { NextRequest } from "next/server";
import { listedPages } from "@/content/articles";
import { GUIDES_ROUTE, SITE_ROUTES } from "@/content/pages";
import { localeOfPage } from "@/lib/i18n/config";
import { config, middleware } from "@/middleware";

const HOST = "www.clipsfactory.app";

/** Opens an address from a page: what the page behind it reads, and what the browser is asked to keep. */
async function open(path: string, { from, browser = "fr", kept }: { from?: string; browser?: string; kept?: string }) {
  const headers = new Headers({ host: HOST, "accept-language": browser });
  if (from) headers.set("referer", from);
  if (kept) headers.set("cookie", `cf_locale=${kept}`);
  const response = await middleware(new NextRequest(`https://${HOST}${path}`, { headers }));
  return {
    read: response.headers.get("x-middleware-request-cookie")?.match(/cf_locale=(\w+)/)?.[1],
    left: response.cookies.get("cf_locale"),
  };
}

test("the address of every public page says its language, an English guide's too", () => {
  for (const { fr, en } of [...Object.values(SITE_ROUTES), GUIDES_ROUTE]) {
    assert.equal(localeOfPage(fr), "fr", fr);
    assert.equal(localeOfPage(en), "en", en);
  }
  for (const { path, locale } of listedPages()) assert.equal(localeOfPage(path), locale, path);
  for (const path of ["/app", "/app/billing", "/login", "/auth/callback", "/app/admin"]) assert.equal(localeOfPage(path), null, path);
});

test("somebody who signs in goes on in the language they were reading", async () => {
  for (const [from, browser, language] of [
    ["/tarifs", "en-US", "fr"],
    ["/en/pricing", "fr-FR", "en"],
    ["/guides/clipper-un-podcast", "en-US", "fr"],
    ["/guides/youtube-video-to-shorts", "fr-FR", "en"],
  ] as const) {
    const { read, left } = await open("/login?next=/app", { from: `https://${HOST}${from}`, browser });
    assert.equal(read, language, "the sign-in page itself");
    assert.deepEqual([left?.value, left?.path, left?.sameSite, left?.secure], [language, "/", "lax", true]);
  }
  const back = await open("/login", { from: `https://${HOST}/`, browser: "en", kept: "en" });
  assert.equal(back.left?.value, "fr", "the last page read wins over the one before");
});

test("nothing is kept when there is nothing to remember", async () => {
  for (const [why, path, visit] of [
    ["the browser says it already", "/login", { from: `https://${HOST}/` }],
    ["it is kept already", "/login", { from: `https://${HOST}/`, browser: "en", kept: "fr" }],
    ["nobody knows where they come from", "/login", { browser: "en" }],
    ["another site is not ours to read", "/login", { from: "https://www.example.com/en", browser: "fr" }],
    ["the app is not a public page", "/login", { from: `https://${HOST}/app`, browser: "en" }],
    ["only signing in counts", "/auth/callback", { from: `https://${HOST}/en`, browser: "fr" }],
    ["a broken address", "/login", { from: "not an address", browser: "en" }],
  ] as const)
    assert.equal((await open(path, visit)).left, undefined, why);
});

test("a page that only shows the link to the sign-in page leaves nothing", () => {
  const asked = (path: string, headers = {}) =>
    goesThrough({ config, nextConfig: {}, url: `https://${HOST}${path}`, headers });
  const ahead = { "next-router-prefetch": "1", rsc: "1" };
  assert.ok(asked("/login") && asked("/login?next=/app", { rsc: "1" }), "somebody goes there");
  assert.ok(!asked("/login", ahead) && !asked("/login?next=/app", ahead), "Next asks in advance");
  for (const path of ["/app", "/app/billing", "/app/admin", "/auth/callback"])
    assert.ok(asked(path) && asked(path, ahead), `${path} is checked either way`);
  for (const path of ["/", "/en/pricing", "/guides/x", "/tarifs"]) assert.ok(!asked(path), path);
});
