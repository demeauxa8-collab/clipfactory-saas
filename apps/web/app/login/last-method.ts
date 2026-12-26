export type SignInMethod = "google" | "email";

/**
 * How someone came in last time: the method, never the address. Whoever used Google
 * and types an e-mail today could open a second account, and look for their clips in it.
 * Listed with the other cookies in the privacy policy (content/legal.*.json).
 */
export const LAST_METHOD_COOKIE = "cf_last_sign_in";

export const readLastMethod = (value: string | undefined): SignInMethod | null =>
  value === "google" || value === "email" ? value : null;

/** Sent to this page only. A year, like the theme. */
export function rememberMethod(method: SignInMethod) {
  const secure = window.location.protocol === "https:" ? "; secure" : "";
  document.cookie = `${LAST_METHOD_COOKIE}=${method}; path=/login; max-age=${60 * 60 * 24 * 365}; samesite=lax${secure}`;
}
