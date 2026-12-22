// A source video as the app shows it. The API stores its link, not its title:
// the number in the campaign and the short link are what tells videos apart.

const VIDEO_ID = /^[\w-]{6,}$/;

export function youtubeId(source: string): string | null {
  try {
    const url = new URL(source);
    const host = url.hostname.replace(/^(www|m)\./, "");
    const path = url.pathname.split("/").filter(Boolean);
    const id =
      host === "youtu.be"
        ? path[0]
        : host === "youtube.com"
          ? (url.searchParams.get("v") ??
            (["shorts", "live", "embed"].includes(path[0] ?? "") ? path[1] : undefined))
          : undefined;
    return id && VIDEO_ID.test(id) ? id : null;
  } catch {
    return null;
  }
}

/** "youtu.be/abc123", else the host and path. */
export function shortSource(source: string): string {
  const id = youtubeId(source);
  if (id) return `youtu.be/${id}`;
  try {
    const url = new URL(source);
    return `${url.hostname.replace(/^www\./, "")}${url.pathname === "/" ? "" : url.pathname}`;
  } catch {
    return source;
  }
}

/** Link to the source at a given second, or the source itself when it is not YouTube. */
export function sourceUrlAt(source: string, seconds?: number): string | null {
  const id = youtubeId(source);
  if (id) {
    const at = seconds ? `?t=${Math.floor(seconds)}` : "";
    return `https://youtu.be/${id}${at}`;
  }
  return /^https?:\/\//.test(source) ? source : null;
}
