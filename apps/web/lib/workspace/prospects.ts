// Somebody to win, their clip and the messages for them: what a page has to say, worked out from the rows.

export const NETWORKS = ["instagram", "tiktok", "linkedin", "discord", "x", "email", "other"] as const;
export type Network = (typeof NETWORKS)[number];

/** The first message, the one that brings a clip to somebody who said yes, the second and last try, an answer. */
export type LetterKind = "first" | "clip" | "again" | "reply";

/** Where a stranger can only send words, and only once: the clip leaves after they answered. */
const WORDS_FIRST: ReadonlySet<Network> = new Set(["instagram", "tiktok", "linkedin"]);

export const clipGoesAlong = (network: Network, kind: LetterKind) =>
  kind !== "reply" && (kind !== "first" || !WORDS_FIRST.has(network));

/** Whether a second message arrives when the first one had no answer. */
export const canWriteAgain = (network: Network) => !WORDS_FIRST.has(network);

/** What a plain yes asks for: the clip, or the version they have not seen; past that, an answer. */
export const afterYes = ({ kind, network }: Pick<Letter, "kind" | "network">, versions: number): LetterKind =>
  kind === "first" && (WORDS_FIRST.has(network) || versions > 1) ? "clip" : "reply";

/** A free invitation on LinkedIn holds this many characters. */
export const mostCharacters = (network: Network, kind: LetterKind) =>
  network === "linkedin" && kind === "first" ? 200 : null;

export type Writing = { text: string; subject: string; edited: boolean; sent: boolean };
export type Letter = {
  id: string;
  kind: LetterKind;
  network: Network;
  status: "waiting" | "writing" | "ready" | "failed";
  /** The best one first; the ones after the second were good too. */
  letters: Writing[];
  /** What they said before it, pasted by the account. */
  answer: string;
  /** The clip it speaks of, and the version of it that goes with it. */
  clip_id: string | null;
  version: number | null;
  asked_at: string;
  sent_at: string | null;
};

export type Sender = { name: string; does: string; offers: string };

export type Prospect = {
  id: string;
  profile: string;
  name: string;
  close: boolean;
  alone: boolean;
  true_thing: string;
  network: Network;
  /** Their e-mail, found on their channel. */
  address: string;
  state: "open" | "sent" | "yes" | "no";
  clip_id: string | null;
  sent_at: string | null;
  sent_count: number;
  remind_on: string | null;
};

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const words = (value: unknown) => (typeof value === "string" ? value.trim() : "");

/** The writings of a message as stored: nothing here may break on a missing field. */
export function readLetter<T extends { letters: unknown }>(row: T): Omit<T, "letters"> & { letters: Writing[] } {
  const letters = (Array.isArray(row.letters) ? row.letters : [])
    .filter(isObject)
    .map((one) => ({
      text: words(one.text),
      subject: words(one.subject),
      edited: one.edited === true,
      sent: one.sent === true,
    }))
    .filter((one) => one.text);
  return { ...row, letters };
}

/** What is left to do about somebody, in the order a day is worked through. */
export const TURNS = ["send", "remind", "ask", "stopped", "yes", "making", "waiting", "no"] as const;
export type Turn = (typeof TURNS)[number];

/** The ones that wait for the account, and for nobody else. */
export const YOURS: ReadonlySet<Turn> = new Set(["send", "remind", "ask", "stopped"]);

type Stamp = Pick<Letter, "asked_at" | "sent_at">;

/**
 * What was written since the last message left, oldest first: the newest is the one to deal with,
 * and the others are there for whoever liked them better.
 */
export function draftsOf<T extends Stamp>(letters: T[]): T[] {
  const left = letters.reduce((last, { sent_at }) => (sent_at && sent_at > last ? sent_at : last), "");
  return letters.filter((letter) => !letter.sent_at && letter.asked_at > left);
}

export type Standing = {
  prospect: Pick<Prospect, "state" | "remind_on">;
  /** Oldest first. */
  letters: Array<Stamp & Pick<Letter, "status">>;
  /** The clip is there; false while the video is made, null when it will not come. */
  clip: boolean | null;
};

/** Whose turn it is. `today` is the day of whoever looks, as 2026-12-29. */
export function turnOf({ prospect, letters, clip }: Standing, today: string): Turn {
  if (prospect.state === "no") return "no";
  const draft = draftsOf(letters).at(-1);
  if (draft?.status === "ready") return "send";
  if (draft) return draft.status === "failed" || clip === null ? "stopped" : "making";
  if (clip === null && letters.length === 0) return "stopped";
  if (prospect.state === "yes") return "yes";
  if (prospect.state === "sent") return prospect.remind_on && prospect.remind_on <= today ? "remind" : "waiting";
  return letters.length > 0 ? "waiting" : "ask";
}

/** The people of a list under what is left to do about them, in the order of the day. */
export const byTurn = <T extends { turn: Turn }>(people: T[]): Array<{ turn: Turn; people: T[] }> =>
  TURNS.map((turn) => ({ turn, people: people.filter((one) => one.turn === turn) })).filter(
    (group) => group.people.length > 0,
  );

/** The day it is, as 2026-12-29: where the reader is, unless a zone is given. */
export function dayIn(now: Date, timeZone?: string): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

const HOSTS: Array<[host: string, network: Network]> = [
  ["instagram.com", "instagram"],
  ["tiktok.com", "tiktok"],
  ["linkedin.com", "linkedin"],
  ["x.com", "x"],
  ["twitter.com", "x"],
  ["discord.com", "discord"],
  ["discord.gg", "discord"],
  // Nobody can be written to on YouTube: their address is on the page of the channel.
  ["youtube.com", "email"],
];
const EMAIL = /^[^\s@/?&]+@[^\s@/?&]+\.[a-z]{2,}$/i;
const withScheme = (link: string) => (/^https?:\/\//i.test(link) ? link : `https://${link}`);

/** The network of a pasted profile, as the API will read it. Null: not a profile yet. */
export function networkOf(profile: string): Network | null {
  const said = profile.trim();
  if (EMAIL.test(said)) return "email";
  if (/\s/.test(said) || !URL.canParse(withScheme(said))) return null;
  const { hostname, pathname } = new URL(withScheme(said));
  if (!hostname.includes(".") || pathname.length < 2) return null;
  return HOSTS.find(([host]) => hostname === host || hostname.endsWith(`.${host}`))?.[1] ?? "other";
}

/** "@nolwa.live", "nolwa@example.com", "nolwa_live": the part of an address somebody recognises. */
export function handleOf(profile: string): string {
  if (!/^https?:\/\//.test(profile)) return profile;
  try {
    const { hostname, pathname } = new URL(profile);
    const last = decodeURIComponent(pathname).split("/").filter(Boolean).at(-1) ?? "";
    if (last.startsWith("@")) return last;
    return hostname === "instagram.com" || hostname === "x.com" ? `@${last}` : last || hostname;
  } catch {
    return profile;
  }
}

/** How somebody is called on the page: their name, or what is known of them. */
export const calledOf = ({ name, profile }: Pick<Prospect, "name" | "profile">) => name || handleOf(profile);

/** The messages of an account, for whoever is not reached from the profile we have. */
const INBOXES: Partial<Record<Network, string>> = {
  instagram: "https://www.instagram.com/direct/inbox/",
  tiktok: "https://www.tiktok.com/messages",
  linkedin: "https://www.linkedin.com/messaging/",
  discord: "https://discord.com/channels/@me",
  x: "https://x.com/messages",
};

/** What opens to send a message. */
export type Road = {
  /** Null: nothing we know of opens there. */
  href: string | null;
  place: "mail" | "address" | "profile" | "inbox";
};

/** Where a message is sent from. An e-mail opens already written, once the address is known. */
export function roadTo(
  { profile, address }: Pick<Prospect, "profile" | "address">,
  network: Network,
  { text, subject }: Pick<Writing, "text" | "subject">,
): Road {
  const link = /^https?:\/\//.test(profile);
  if (network === "email") {
    const to = link ? address : profile;
    if (!to) return { href: networkOf(profile) === "email" ? `${profile}/about` : profile, place: "address" };
    const words = `subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(text.replace(/\n/g, "\r\n"))}`;
    return { href: `mailto:${encodeURIComponent(to).replace("%40", "@")}?${words}`, place: "mail" };
  }
  if (link && (network === "other" || networkOf(profile) === network)) return { href: profile, place: "profile" };
  return { href: INBOXES[network] || null, place: "inbox" };
}

export const isEmail = (said: string) => EMAIL.test(said.trim());

/** The minutes a message speaks of, as seconds: each one can be checked in the video. */
export function minutesIn(text: string): Array<{ said: string; seconds: number }> {
  const found = [...text.matchAll(/(?<![\d:])(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?![\d:])/g)].map((match) => ({
    said: match[0],
    seconds: Number(match[1] ?? 0) * 3600 + Number(match[2]) * 60 + Number(match[3]),
  }));
  return found.filter((one, index) => found.findIndex((other) => other.seconds === one.seconds) === index);
}

/** The places left for the account to fill, "[ton prix]": what nobody told the one who wrote. */
export const holesIn = (text: string) =>
  [...text.matchAll(/\[[^[\]\n]{2,60}\]/g)].map((match) => ({ said: match[0], at: match.index }));

export const wordsIn = (text: string) => text.split(/\s+/).filter(Boolean).length;

/** Beside their words, in place of a face. */
export const initialOf = (called: string) => ([...called.replace(/^@/, "").trim()][0] ?? "").toLocaleUpperCase();

/** What fits in the notification of a phone, cut between two words. */
export function noticeOf(text: string, most = 88): string {
  const line = text.replace(/\s+/g, " ").trim();
  if (line.length <= most) return line;
  const cut = line.lastIndexOf(" ", most);
  return `${line.slice(0, cut > 0 ? cut : most).replace(/[\s,;:.!?…]+$/, "")}…`;
}

const LINK = /(?:https?:\/\/)?(?:[a-z0-9-]+\.)+[a-z]{2,}\/[^\s<>"«»]+/gi;

/**
 * Two links pasted at once, in whichever field: the video is the one that leads to a film,
 * the profile is the other.
 */
export function sortLinks(pasted: string, isVideo: (link: string) => boolean): { profile?: string; video?: string } {
  const links = (pasted.match(LINK) ?? []).map((link) => link.replace(/[.,;:!?)\]]+$/, ""));
  const video = links.find((link) => isVideo(withScheme(link)));
  const profile = links.find((link) => link !== video);
  return { ...(profile ? { profile } : {}), ...(video ? { video } : {}) };
}
