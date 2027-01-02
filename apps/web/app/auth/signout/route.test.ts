import assert from "node:assert/strict";
import { mock, test } from "node:test";
import { NextRequest } from "next/server";

const signOut = mock.fn<() => Promise<{ error: unknown }>>();
mock.module("@/lib/supabase/server", {
  namedExports: { createSupabaseServerClient: async () => ({ auth: { signOut } }) },
});
const { POST } = await import("./route");

const leave = () =>
  POST(
    new NextRequest("https://www.example.com/auth/signout", {
      method: "POST",
      headers: { cookie: "sb-abc-auth-token.0=x; sb-abc-auth-token.1=y; cf_locale=fr" },
    }),
  );

test("leaving goes back to the site, and Supabase takes its own cookies away", async () => {
  signOut.mock.mockImplementation(async () => ({ error: null }));
  const response = await leave();
  assert.deepEqual([response.status, response.headers.get("location")], [303, "https://www.example.com/"]);
  assert.equal(response.headers.get("set-cookie"), null);
});

test("leaving works when Supabase refuses, breaks or says nothing", async (context) => {
  for (const answer of [
    async () => ({ error: { status: 500 } }),
    async () => Promise.reject(new Error("closed")),
    () => new Promise<never>(() => {}),
  ]) {
    signOut.mock.mockImplementation(answer);
    context.mock.timers.enable({ apis: ["setTimeout"] });
    const left = leave();
    await new Promise((resolve) => setImmediate(resolve));
    context.mock.timers.tick(3000);
    const gone = (await left).headers.getSetCookie();
    context.mock.timers.reset();
    assert.deepEqual(gone.map((cookie) => cookie.split("=")[0]), ["sb-abc-auth-token.0", "sb-abc-auth-token.1"]);
    assert.ok(gone.every((cookie) => cookie.includes("Max-Age=0") && cookie.includes("Path=/")));
  }
});
