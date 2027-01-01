// A source video as the app shows it. The API stores its link, not its title:
// the number in the campaign and the short link are what tells videos apart.

const YOUTUBE_HOSTS = ["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"];

/**
 * Null for a channel, a playlist, or another site: the rule of the API
 * (services/video_links.py), both checked on tests/video_links.json.
 */
export function youtubeId(source: string): string | null {
  if (!URL.canParse(source)) return null;
  const url = new URL(source);
  if (url.username || url.password) return null;
  const [first, second, ...more] = url.pathname.split("/").filter(Boolean);
  let id: string | null | undefined;
  if (url.hostname === "youtu.be") id = second ? null : first;
  // The address bar of whoever made the video: /video/<id>/edit, /video/<id>/analytics.
  else if (url.hostname === "studio.youtube.com") id = first === "video" ? second : null;
  else if (!YOUTUBE_HOSTS.includes(url.hostname)) return null;
  else if (url.pathname === "/watch") id = url.searchParams.get("v");
  else if (["shorts", "live", "embed"].includes(first ?? "") && more.length === 0) id = second;
  return id && /^[A-Za-z0-9_-]{11}$/.test(id) ? id : null;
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

/** A still of the video, as YouTube serves it: small, and there for every video. */
export function videoStill(source: string): string | null {
  const id = youtubeId(source);
  return id ? `https://i.ytimg.com/vi/${id}/mqdefault.jpg` : null;
}
