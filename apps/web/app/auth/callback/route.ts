import { NextResponse, type NextRequest } from "next/server";
import { LINK_ASKED_COOKIE, LINK_OPENED_COOKIE, LINK_PATH } from "@/lib/auth/link";
import { signInDestination } from "@/lib/auth/redirect";
import { createSupabaseServerClient } from "@/lib/supabase/server";

/** As long as the link itself: a late click still works. */
const LINK_WAITS_S = 60 * 60;

/** Where a sign-in ends: on the page asked for, or back at the door with the reason. */
async function signIn(
  request: NextRequest,
  { tokenHash, code }: { tokenHash?: string | null; code?: string | null },
  status: 303 | 307,
) {
  const { searchParams, origin } = new URL(request.url);
  const next = signInDestination(searchParams.get("next"));
  // Set when Supabase checked the link itself, refused it, then sent the visitor here.
  let refusal = searchParams.get("error_code");
  let to = new URL(next, origin);

  if (tokenHash || code) {
    const supabase = await createSupabaseServerClient();
    // An e-mail link carries its own proof and opens in any browser, a mail app's included.
    // Google's code only works in the browser that asked for it.
    const { error } = tokenHash
      ? await supabase.auth.verifyOtp({ type: "email", token_hash: tokenHash })
      : await supabase.auth.exchangeCodeForSession(code!);
    refusal = error ? (error.code ?? "failed") : null;
  } else {
    refusal ??= "failed";
  }

  if (refusal) {
    to = new URL("/login", origin);
    to.searchParams.set("error", refusal === "otp_expired" ? "link_expired" : "auth_callback_failed");
    to.searchParams.set("next", next);
  }
  const response = NextResponse.redirect(to, status);
  // An old link that no longer works leaves the next one, the good one, as it was asked for.
  for (const name of refusal ? [LINK_OPENED_COOKIE] : [LINK_ASKED_COOKIE, LINK_OPENED_COOKIE]) {
    if (request.cookies.has(name)) response.cookies.set(name, "", { path: LINK_PATH, maxAge: 0 });
  }
  return response;
}

/**
 * A link signs in at once in the browser that asked for it. Opened anywhere else, it may be the
 * link of somebody else's account: it waits for a click on the sign-in page (POST below).
 */
export async function GET(request: NextRequest) {
  const { searchParams, origin } = new URL(request.url);
  const tokenHash = searchParams.get("token_hash");
  if (!tokenHash || request.cookies.has(LINK_ASKED_COOKIE)) {
    return signIn(request, { tokenHash, code: searchParams.get("code") }, 307);
  }

  const door = new URL("/login", origin);
  door.searchParams.set("link", "opened");
  door.searchParams.set("next", signInDestination(searchParams.get("next")));
  const response = NextResponse.redirect(door);
  response.cookies.set(LINK_OPENED_COOKIE, tokenHash, {
    path: LINK_PATH,
    maxAge: LINK_WAITS_S,
    httpOnly: true,
    sameSite: "lax",
    secure: origin.startsWith("https:"),
  });
  return response;
}

/** The click on our own page. Another site can neither make it nor send its cookie. */
export async function POST(request: NextRequest) {
  const from = request.headers.get("origin");
  const ours = from && URL.canParse(from) && new URL(from).host === request.headers.get("host");
  const tokenHash = ours ? request.cookies.get(LINK_OPENED_COOKIE)?.value : null;
  return signIn(request, { tokenHash }, 303);
}

/** Mail scanners ask for the headers first. Next would run GET, and use the link up. */
export function HEAD() {
  return new Response(null);
}
