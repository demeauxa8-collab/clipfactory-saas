import { originIn } from "@/lib/origin";
import { pastedVideo } from "@/lib/workspace/links";

const AUTH_REDIRECT_BASE = "https://clipfactory.local";

/**
 * Keep post-authentication redirects inside authenticated ClipFactory routes.
 * URL parsing also rejects protocol-relative and malformed destinations.
 */
export function safeProtectedPath(value?: unknown): string {
  // Written twice in the address, it is a list.
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//")) {
    return "/app";
  }

  try {
    const url = new URL(value, AUTH_REDIRECT_BASE);
    const isProtectedPath =
      url.pathname === "/app" ||
      url.pathname.startsWith("/app/") ||
      url.pathname === "/admin" ||
      url.pathname.startsWith("/admin/");

    if (url.origin !== AUTH_REDIRECT_BASE || !isProtectedPath) {
      return "/app";
    }

    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return "/app";
  }
}

/**
 * Where the sign-in page leads: the page that asked for it, or the form with the video pasted on the site.
 * When the page read just before was opened from one of our links, the word of that link goes along.
 */
export function pageAfterSignIn({
  next,
  video,
  from,
}: {
  next?: string | null;
  video?: string | null;
  from?: string | null;
}): string {
  const id = pastedVideo(video);
  const page = new URL(id ? `/app?video=${id}` : safeProtectedPath(next), AUTH_REDIRECT_BASE);
  const origin = originIn(from);
  if (origin) page.searchParams.set("de", origin);
  return `${page.pathname}${page.search}${page.hash}`;
}

/** The video waiting on that page, if there is one. */
export function videoWaiting(path: string): string | null {
  return pastedVideo(new URL(path, AUTH_REDIRECT_BASE).searchParams.get("video"));
}

/**
 * Where a finished sign-in leads. A link received by e-mail carries the whole address the
 * login page asked Supabase to come back to, "https://…/auth/callback?next=/app/…", or the
 * bare site when Supabase chose it: only the page named inside counts.
 */
export function signInDestination(next?: string | null): string {
  if (next && URL.canParse(next)) {
    return safeProtectedPath(new URL(next).searchParams.get("next"));
  }
  return safeProtectedPath(next);
}
