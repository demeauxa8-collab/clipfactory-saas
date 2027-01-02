import { NextResponse, type NextRequest } from "next/server";
import { createSupabaseServerClient } from "@/lib/supabase/server";

/** Like the middleware: Supabase paused must not hold whoever leaves. */
const ANSWER_WITHIN_MS = 3000;

export async function POST(request: NextRequest) {
  const supabase = await createSupabaseServerClient();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const silence = new Promise<{ error: unknown }>((resolve) => {
    timer = setTimeout(() => resolve({ error: "timeout" }), ANSWER_WITHIN_MS);
  });
  const { error } = await Promise.race([supabase.auth.signOut().catch((reason) => ({ error: reason })), silence]);
  clearTimeout(timer);
  const { origin } = new URL(request.url);
  const response = NextResponse.redirect(`${origin}/`, { status: 303 });
  if (error) {
    // Supabase did not answer: this browser still forgets the session, as whoever left it expects.
    for (const { name } of request.cookies.getAll()) {
      if (name.startsWith("sb-")) response.cookies.set(name, "", { path: "/", maxAge: 0 });
    }
  }
  return response;
}
