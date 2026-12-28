/** Where our links are posted. Each one ends with its own word, "/?de=tiktok", and no other word is ever read. */
const ORIGINS = ["tiktok", "discord", "createur", "agence"] as const;

export type Origin = (typeof ORIGINS)[number];

/** The word at the end of an address, if it is one of ours. Nothing written there can make a page fail. */
export function originIn(address?: string | null): Origin | null {
  const word = new URLSearchParams(address?.split("?")[1]).get("de");
  return ORIGINS.find((origin) => origin === word) ?? null;
}

/** What is noted when a page of the app opens: which one, and the link that led there the first time. */
export function pageview(path: string, search: string): { path: string; de?: Origin } {
  const de = originIn(search);
  return de ? { path, de } : { path };
}
