import { NextResponse, type NextRequest } from "next/server";
import { updateSession } from "@/lib/supabase/middleware";
import { LANG_HEADER, localeForPath } from "@/lib/locale";

// Two jobs, kept apart on purpose:
//  1. Routes that need a session (app, admin, login, auth) go through Supabase.
//  2. Every other page only gets a request header telling the root layout which
//     language to write in <html lang>. No network call, so marketing pages
//     still stay up when Supabase is down — running auth on them once took the
//     whole site to 504.
const SESSION_PREFIXES = ["/app", "/admin", "/login", "/auth"];

function needsSession(pathname: string): boolean {
  return SESSION_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
}

export async function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (needsSession(pathname)) return updateSession(request);

  const headers = new Headers(request.headers);
  headers.set(LANG_HEADER, localeForPath(pathname));
  return NextResponse.next({ request: { headers } });
}

export const config = {
  // Everything except Next internals, the API proxy and files with an
  // extension (images, sitemap.xml, robots.txt, llms.txt…).
  matcher: ["/((?!_next/|api/|.*\\..*).*)"],
};
