import assert from "node:assert/strict";
import { beforeEach, mock, test } from "node:test";
import { NextRequest } from "next/server";

type Answer = { error: { code?: string } | null };
const auth = {
  verifyOtp: mock.fn<(proof: object) => Promise<Answer>>(),
  exchangeCodeForSession: mock.fn<(code: string) => Promise<Answer>>(),
};
mock.module("@/lib/supabase/server", {
  namedExports: { createSupabaseServerClient: async () => ({ auth }) },
});
const { GET, HEAD, POST } = await import("./route");

const SITE = "https://www.example.com";
const PAGE = "/app/campaigns/new";
const ASKED_FROM = encodeURIComponent(`${SITE}/auth/callback?next=${encodeURIComponent(PAGE)}`);
const EMAIL_LINK = `/auth/callback?token_hash=pkce_1f&next=${ASKED_FROM}`;

const ASKED = "cf_link_asked=1";

/** In the browser that asked for a link, unless it says otherwise. */
async function open(address: string, cookie = ASKED) {
  const response = await GET(new NextRequest(`${SITE}${address}`, { headers: { cookie } }));
  assert.equal(response.status, 307);
  return response.headers.get("location")?.replace(SITE, "");
}

/** The button of the sign-in page, or whoever imitates it. */
async function click(cookie: string, origin: string | null = SITE) {
  const headers = new Headers({ cookie, host: new URL(SITE).host });
  if (origin) headers.set("origin", origin);
  const response = await POST(
    new NextRequest(`${SITE}/auth/callback?next=${encodeURIComponent(PAGE)}`, { method: "POST", headers }),
  );
  assert.equal(response.status, 303);
  return response.headers.get("location")?.replace(SITE, "");
}
const calls = (method: { mock: { calls: { arguments: unknown[] }[] } }) =>
  method.mock.calls.map((call) => call.arguments);

beforeEach(() => {
  for (const method of Object.values(auth)) {
    method.mock.resetCalls();
    method.mock.mockImplementation(async () => ({ error: null }));
  }
});

test("an e-mail link signs in with the proof it carries, then opens the page asked for", async () => {
  assert.equal(await open(EMAIL_LINK), PAGE);
  assert.deepEqual(calls(auth.verifyOtp), [[{ type: "email", token_hash: "pkce_1f" }]]);
  assert.deepEqual(calls(auth.exchangeCodeForSession), []);
});

test("nothing in the address chooses another kind of proof", async () => {
  for (const type of ["recovery", "invite", "email_change", "signup", "sms", ""]) {
    await open(`${EMAIL_LINK}&type=${type}&code=c`);
  }
  assert.deepEqual(
    calls(auth.verifyOtp),
    Array(6).fill([{ type: "email", token_hash: "pkce_1f" }]),
  );
  assert.deepEqual(calls(auth.exchangeCodeForSession), []);
});

test("Google's code is exchanged as before", async () => {
  assert.equal(await open(`/auth/callback?code=c&next=${encodeURIComponent(PAGE)}`), PAGE);
  assert.deepEqual(calls(auth.exchangeCodeForSession), [["c"]]);
  assert.deepEqual(calls(auth.verifyOtp), []);
});

test("a sign-in never leads out of the app", async () => {
  for (const next of ["https://evil.example/app", "//evil.example", "/\\evil.example"]) {
    assert.equal(await open(`/auth/callback?token_hash=h&next=${encodeURIComponent(next)}`), "/app");
    assert.equal(await open(`/auth/callback?code=c&next=${encodeURIComponent(next)}`), "/app");
  }
});

test("a link already used or too old says so, and keeps the page asked for", async () => {
  const again = `/login?error=link_expired&next=${encodeURIComponent(PAGE)}`;
  auth.verifyOtp.mock.mockImplementation(async () => ({ error: { code: "otp_expired" } }));
  assert.equal(await open(EMAIL_LINK), again);
  // The same refusal, from a link that Supabase checks before it sends the visitor here.
  assert.equal(
    await open(`/auth/callback?error=access_denied&error_code=otp_expired&next=${encodeURIComponent(PAGE)}`),
    again,
  );
});

test("any other failure does not blame the link", async () => {
  const failed = `/login?error=auth_callback_failed&next=${encodeURIComponent(PAGE)}`;
  const page = encodeURIComponent(PAGE);
  auth.verifyOtp.mock.mockImplementation(async () => ({ error: {} }));
  assert.equal(await open(EMAIL_LINK), failed);
  auth.exchangeCodeForSession.mock.mockImplementation(async () => ({
    error: { code: "pkce_code_verifier_not_found" },
  }));
  assert.equal(await open(`/auth/callback?code=c&next=${page}`), failed);
  assert.equal(await open(`/auth/callback?error=access_denied&next=${page}`), failed);
  assert.equal(await open("/auth/callback"), "/login?error=auth_callback_failed&next=%2Fapp");
});

test("a mail scanner that asks for the headers leaves the link unused", () => {
  assert.equal(HEAD().status, 200);
  assert.deepEqual(calls(auth.verifyOtp), []);
});

test("a link opened where nobody asked for one signs nobody in before a click", async () => {
  const response = await GET(new NextRequest(`${SITE}${EMAIL_LINK}`));
  assert.equal(response.headers.get("location"), `${SITE}/login?link=opened&next=${encodeURIComponent(PAGE)}`);
  assert.deepEqual(calls(auth.verifyOtp), []);
  const kept = response.headers.get("set-cookie") ?? "";
  for (const part of ["cf_link_opened=pkce_1f", "Path=/auth/callback", "HttpOnly", "Secure", "SameSite=lax"]) {
    assert.ok(kept.includes(part), part);
  }

  assert.equal(await click("cf_link_opened=pkce_1f"), PAGE);
  assert.deepEqual(calls(auth.verifyOtp), [[{ type: "email", token_hash: "pkce_1f" }]]);
});

test("the click counts only from our own page, and with a link", async () => {
  const failed = `/login?error=auth_callback_failed&next=${encodeURIComponent(PAGE)}`;
  for (const origin of ["https://evil.example", "null", null]) {
    assert.equal(await click("cf_link_opened=pkce_1f", origin), failed);
  }
  assert.equal(await click(""), failed);
  assert.deepEqual(calls(auth.verifyOtp), []);
});

test("an old link that fails leaves the browser ready for the one it asked for since", async () => {
  auth.verifyOtp.mock.mockImplementation(async () => ({ error: { code: "otp_expired" } }));
  const response = await GET(new NextRequest(`${SITE}${EMAIL_LINK}`, { headers: { cookie: ASKED } }));
  assert.equal(response.headers.get("set-cookie"), null);
});

test("what a browser asked for serves once, whichever way it signs in", async () => {
  for (const address of [EMAIL_LINK, "/auth/callback?code=c"]) {
    const response = await GET(new NextRequest(`${SITE}${address}`, { headers: { cookie: ASKED } }));
    assert.match(response.headers.get("set-cookie") ?? "", /cf_link_asked=;[^,]*Max-Age=0/);
  }
});
