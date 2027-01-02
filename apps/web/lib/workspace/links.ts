import { youtubeId } from "./video";

// With its scheme any address will do; without one, only those people paste that way.
const LINK = /(?:https?:\/\/|(?:(?:www|m|music|studio)\.)?(?:youtube\.com|youtu\.be)\/)[^\s<>"«»]+/gi;

/** The links in what somebody pasted: an address, a list, a sentence somebody sent them. */
export function linksIn(text: string): string[] {
  const found = (text.match(LINK) ?? []).map((link) => withScheme(withoutPunctuation(link)));
  return [...new Set(found)];
}

/** The end of the sentence is not in the link. By hand: a pattern reads a long row of dots for seconds. */
function withoutPunctuation(link: string): string {
  let end = link.length;
  while (end > 0 && ".,;:!?)]".includes(link[end - 1]!)) end--;
  return link.slice(0, end);
}

/** Links are often typed without their scheme. */
export function withScheme(link: string): string {
  const value = link.trim();
  return /^((www|m|music|studio)\.)?(youtube\.com|youtu\.be)\//i.test(value) ? `https://${value}` : value;
}

/** The video in what somebody gave the site: its id, its address, or a sentence with the address in it. */
export function pastedVideo(text: unknown): string | null {
  const value = typeof text === "string" ? text.trim() : "";
  return /^[A-Za-z0-9_-]{11}$/.test(value) ? value : youtubeId(linksIn(value)[0] ?? "");
}

/** The site people stream on, and paste from: it deserves its own answer. */
export function isTwitch(link: string): boolean {
  return /^(https?:\/\/)?([a-z]+\.)?twitch\.tv\//i.test(link.trim());
}

/** Twitch sends a replay to YouTube by itself once both accounts know each other. The addresses are those of its own
 *  help page (help.twitch.tv, « Video on demand ») and of YouTube's, for what lasts more than 15 minutes. */
export const TWITCH_TO_YOUTUBE = [
  { step: "connect", href: "https://link.twitch.tv/myConnections" },
  { step: "verify", href: "https://www.youtube.com/verify" },
  { step: "send", href: "https://link.twitch.tv/VideoManager" },
] as const;
