import assert from "node:assert/strict";
import { mock, test } from "node:test";
import { NextRequest } from "next/server";

process.env.NEXT_PUBLIC_SUPABASE_URL = "https://auth.example";
process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY = "public";
let user: object | null = null;
mock.module("@supabase/ssr", {
  namedExports: {
    createServerClient: () => ({ auth: { getUser: async () => ({ data: { user }, error: null }) } }),
  },
});
const { updateSession } = await import("./middleware");

const SITE = "https://www.example.com";
const sentTo = async (path: string) =>
  (await updateSession(new NextRequest(`${SITE}${path}`))).headers.get("location")?.replace(SITE, "") ?? null;

test("whoever is signed in goes past the sign-in page, unless a link waits for their answer", async () => {
  user = { id: "a" };
  assert.equal(await sentTo("/login?next=%2Fapp%2Fprospects"), "/app/prospects");
  assert.equal(await sentTo("/login?link=opened&next=%2Fapp"), null);
  assert.equal(await sentTo("/app"), null);
});

test("nobody signed in reaches the door, and only the door", async () => {
  user = null;
  assert.equal(await sentTo("/login?link=opened&next=%2Fapp"), null);
  assert.equal(await sentTo("/app/admin?link=opened"), `/login?next=${encodeURIComponent("/app/admin?link=opened")}`);
});
