/** The only address that reads the two cookies below. */
export const LINK_PATH = "/auth/callback";

/** This browser asked for a sign-in link: the one it opens next is its own. */
export const LINK_ASKED_COOKIE = "cf_link_asked";

/** A link opened in a browser that asked for none, until its owner says it is theirs. */
export const LINK_OPENED_COOKIE = "cf_link_opened";

/** As long as the link works. */
export function rememberLinkAsked() {
  const secure = window.location.protocol === "https:" ? "; secure" : "";
  document.cookie = `${LINK_ASKED_COOKIE}=1; path=${LINK_PATH}; max-age=3600; samesite=lax${secure}`;
}
