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

/** Where the sign-in page leads: the page that asked for it, or the form with the video pasted on the site. */
export function pageAfterSignIn({ next, video }: { next?: string | null; video?: string | null }): string {
  const id = pastedVideo(video);
  return id ? `/app?video=${id}` : safeProtectedPath(next);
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
