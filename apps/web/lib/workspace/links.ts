// With its scheme any address will do; without one, only those people paste that way.
const LINK = /(?:https?:\/\/|(?:www\.|m\.)?(?:youtube\.com|youtu\.be)\/)[^\s<>"«»]+/gi;

/** The links in what somebody pasted: an address, a list, a sentence somebody sent them. */
export function linksIn(text: string): string[] {
  const found = (text.match(LINK) ?? []).map((link) => withScheme(link.replace(/[.,;:!?)\]]+$/, "")));
  return [...new Set(found)];
}

/** Links are often typed without their scheme. */
export function withScheme(link: string): string {
  const value = link.trim();
  return /^(www\.|m\.)?(youtube\.com|youtu\.be)\//i.test(value) ? `https://${value}` : value;
}
