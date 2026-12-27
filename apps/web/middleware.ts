import { type NextRequest } from "next/server";
import { LOCALE_COOKIE, localeOfPage, resolveLocale, type Locale } from "@/lib/i18n/config";
import { updateSession } from "@/lib/supabase/middleware";

const YEAR_SECONDS = 60 * 60 * 24 * 365;

/** The language somebody was reading before they came to sign in, when the app would have guessed another. */
function languageRead(request: NextRequest): Locale | null {
  const from = request.headers.get("referer");
  if (request.nextUrl.pathname !== "/login" || !from || !URL.canParse(from)) return null;
  const { host, pathname } = new URL(from);
  const read = host === request.headers.get("host") ? localeOfPage(pathname) : null;
  const guessed = resolveLocale({
    cookie: request.cookies.get(LOCALE_COOKIE)?.value,
    acceptLanguage: request.headers.get("accept-language"),
  });
  return read === guessed ? null : read;
}

export async function middleware(request: NextRequest) {
  const language = languageRead(request);
  // On the request too: the sign-in page is already written in it.
  if (language) request.cookies.set(LOCALE_COOKIE, language);
  const response = await updateSession(request);
  if (language) {
    response.cookies.set(LOCALE_COOKIE, language, {
      path: "/",
      maxAge: YEAR_SECONDS,
      sameSite: "lax",
      secure: request.nextUrl.protocol === "https:",
    });
  }
  return response;
}

export const config = {
  // Only routes that actually need a session. Marketing pages must stay up even
  // when Supabase is down — running auth on them once took the whole site to 504.
  matcher: [
    "/app",
    "/app/:path*",
    "/admin",
    "/admin/:path*",
    // Every public page shows a link to it, and Next asks for it in advance: nobody signs in yet.
    { source: "/login", missing: [{ type: "header", key: "next-router-prefetch" }] },
    "/auth/:path*",
  ],
};
