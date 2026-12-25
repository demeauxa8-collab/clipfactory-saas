import { NextResponse, type NextRequest } from "next/server";
import { createSupabaseServerClient } from "@/lib/supabase/server";
import { signInDestination } from "@/lib/auth/redirect";

export async function GET(request: NextRequest) {
  const { searchParams, origin } = new URL(request.url);
  const tokenHash = searchParams.get("token_hash");
  const code = searchParams.get("code");
  const next = signInDestination(searchParams.get("next"));
  // Set when Supabase checked the link itself, refused it, then sent the visitor here.
  let refusal = searchParams.get("error_code");

  if (tokenHash || code) {
    const supabase = await createSupabaseServerClient();
    // An e-mail link carries its own proof and opens in any browser, a mail app's included.
    // Google's code only works in the browser that asked for it.
    const { error } = tokenHash
      ? await supabase.auth.verifyOtp({ type: "email", token_hash: tokenHash })
      : await supabase.auth.exchangeCodeForSession(code!);
    if (!error) {
      return NextResponse.redirect(`${origin}${next}`);
    }
    refusal = error.code ?? null;
  }

  const login = new URL("/login", origin);
  login.searchParams.set(
    "error",
    refusal === "otp_expired" ? "link_expired" : "auth_callback_failed",
  );
  login.searchParams.set("next", next);
  return NextResponse.redirect(login);
}

/** Mail scanners ask for the headers first. Next would run GET, and use the link up. */
export function HEAD() {
  return new Response(null);
}
