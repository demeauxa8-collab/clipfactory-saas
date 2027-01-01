// Guides and search pages: long texts built around something the reader can try.
// Written as JSON (content/guides.*.json, content/seo.fr.json), completed with
// today's facts by content/fill.ts, rendered by components/site/article-page.tsx.

import type { DocBlock } from "./doc";

export type Source = { label: string; href: string; /** The day it was read, "2026-12-24". */ read?: string };

export type ArticleBlock =
  | DocBlock
  /** A paragraph with where its facts come from, shown in the margin. */
  | { p: string; src: Source[] }
  /** Example sentences, each with what makes it work. */
  | { lines: [string, string][] }
  /** One edited sentence. ~~words~~ are the words that were cut. */
  | { take: string; ok: boolean; verdict: string }
  /** A test and its outcomes: what you say, what comes back, what you do. */
  | { answers: { head: [string, string, string]; rows: { said: string; reply: string; todo: string; ok: boolean }[] } }
  /** Two of the page's own cuts on one scale, with where the strongest sentence falls. */
  | { cuts: { strong: number; rows: { preset: string; text: string }[] } }
  /** The photograph, with the part a vertical frame keeps. `at`: centre of the frame, in % of the width. */
  | { frame: { at: number; alt: string; caption: string } }
  /** A real screen of the app: public/media/app/<screen>-wide.webp, and <screen>-phone.webp under 700 px. */
  | { screen: { name: string; alt: string; caption: string } }
  /** Vertical frames side by side, each with what is wrong in it. */
  | { shots: Shot[] }
  /** The source itself: what the vertical frame keeps is lit, what it leaves out is dim. */
  | { scenes: Scene[] }
  /** Delays on one scale of days, shortest first. `wait`: days added before the money moves. */
  | { delays: { label: string; days: number; wait?: number; text: string }[] }
  /** What to check, ticked by the reader. `score`: one column per thing to compare, added up at the bottom. */
  | { checks: string[]; score?: { of: string[]; total: string } }
  /** A text to copy and send, with what each line is for. */
  | { message: MessageCopy }
  | { cta: { label: string; href: string } }
  /** The field where a video is pasted, right after the answer. It takes the place of the one that closes every page. */
  | { start: string }
  /** Facts side by side, one column per thing compared. */
  | { grid: GridCopy }
  /** The plans, with their price in big figures. A plan not on sale is dimmed. */
  | { offers: { plan: "starter" | "pro"; per: string; gives: string; note: string }[] };

export type Shot = {
  /** Centre of the frame on the photograph, in %. Left out: the whole image, small. */
  at?: number;
  /** Words burned in too low, under the buttons of the app. The picture then shows no one. */
  caption?: string;
  /** What happens outside the frame. */
  outside?: string;
  title: string;
  note: string;
};

export type Scene = { title: string; note: string } & (
  | {
      /** Which photograph, and the centre of the frame on it, in %. */
      photo: "stage" | "studio";
      at: number;
      /** What the frame leaves out, named where it stands, in %. */
      outside?: { text: string; at: number };
    }
  /** Burned-in words, and the one that is misspelt, underlined like in any editor. */
  | { said: string; wrong: string }
  /** A video where nothing is kept. */
  | { empty: string }
);

export type MessageCopy = {
  title: string;
  /** `why` stays on the page: the copy takes the lines alone. */
  lines: { text: string; why?: string }[];
  copy: { idle: string; done: string; failed: string };
};

export type GridCopy = {
  /** What is compared, said once for whoever cannot see the grid. */
  caption: string;
  /** `own`: the lit column. `dim`: the column to leave behind. */
  columns: { name: string; note?: string; href?: string; own?: boolean; dim?: boolean }[];
  /** `own`: the lit row. */
  rows: { label: string; cells: string[]; own?: boolean }[];
  /** What becomes a card on a phone: each column (tools), each row (examples), or nothing when every answer is short. */
  cards: "columns" | "rows" | "none";
  foot?: string;
};

export type ArticleSection = { id: string; title: string; blocks: ArticleBlock[] };

/* ── What the reader tries ── */

export type CutUnit = { text: string; from: number; to: number };
export type CutVerdict = { /** Last sentence this verdict covers. */ to: number; ok: boolean; text: string };
export type CutDemoCopy = {
  kind: "cut";
  title: string;
  label: string;
  presetsLabel: string;
  presets: { id: string; label: string; start: number; end: number }[];
  inLabel: string;
  outLabel: string;
  of: string;
  good: string;
  firstFrame: string;
  lastFrame: string;
  speakers: Record<string, string>;
  turns: { who: string; units: CutUnit[] }[];
  entries: CutVerdict[];
  exits: CutVerdict[];
};

/** A per-view campaign, as its public page states it. Dollars, before fees. */
export type CampaignSheet = {
  id: string;
  label: string;
  rate: number;
  min: number;
  max: number;
  paid: number;
  budget: number;
  clippers: number;
  href: string;
};
export type CampaignDemoCopy = {
  kind: "campaign";
  title: string;
  label: string;
  presetsLabel: string;
  presets: CampaignSheet[];
  fields: { rate: string; min: string; max: string };
  /** Views on one clip when the page opens. */
  views: number;
  viewsLabel: string;
  viewsUnit: string;
  from: string;
  until: string;
  zones: { under: string; paid: string; over: string };
  /** {views}, {missing}, {cap}, {amount}, {standardBudget} and {verifiedBudget} are replaced. */
  verdicts: { under: string; paid: string; over: string };
  spent: string;
  average: string;
  sheetLink: string;
  edited: string;
};

/** `to`: last position of the frame's centre this verdict covers, 0 to 1. */
export type CropVerdict = { to: number; ok: boolean; text: string };
export type CropDemoCopy = {
  kind: "crop";
  title: string;
  label: string;
  alt: string;
  presetsLabel: string;
  presets: { id: string; label: string; /** Left out: the whole image, small. */ at?: number }[];
  handle: string;
  screen: string;
  zones: CropVerdict[];
  whole: string;
};

export type BriefDemoCopy = {
  kind: "brief";
  title: string;
  label: string;
  briefTitle: string;
  lines: { id: string; label: string; text: string }[];
  takesTitle: string;
  takes: { text: string; line: string; ok: boolean; verdict: string }[];
  accepted: string;
  refused: string;
  copy: { idle: string; done: string; failed: string };
  /** The same brief, empty, as it lands in the clipboard. */
  blank: string;
};

export type CostDemoCopy = {
  kind: "cost";
  title: string;
  label: string;
  fields: { price: string; received: string; minutes: string; hourly: string };
  values: { price: number; received: number; posted: number; minutes: number; hourly: number };
  postedLabel: string;
  postedUnit: string;
  shown: string;
  real: string;
  /** {hours} is replaced. */
  time: string;
};

export type LookPhrase = {
  text: string;
  /** How long it lasts in the files. */
  seconds: number;
  /** The strongest sentence of the story: the same one in every version. */
  strong?: boolean;
};
export type LookDemoCopy = {
  kind: "look";
  title: string;
  label: string;
  looksLabel: string;
  looks: { id: "brut" | "etiquettes" | "surligne" | "karaoke"; label: string; text: string }[];
  /** Where the rendered clips are: <files>/<version>-<look>.mp4, and .webp for the first image. */
  files: string;
  versions: { id: string; label: string; text: string; phrases: LookPhrase[] }[];
  play: string;
  pause: string;
  scrub: string;
  /** What the blue blocks are. */
  strongLabel: string;
  keep: string;
  kept: string;
};

/** A month of a tool, as its price page states it. `left` and `over` replace {left} and {all}. */
type VersusTool = { name: string; plan: string; left: string; over: string };
/** Clips a video gives, as the tool's own help states it: up to `to` minutes, between `from` and `upto`. */
export type Given = { to: number; from: number; upto: number };
export type VersusDemoCopy = {
  kind: "versus";
  title: string;
  label: string;
  minutesLabel: string;
  minutesUnit: string;
  clipsLabel: string;
  /** The most clips one video gives with us. */
  most: number;
  values: { minutes: number; clips: number };
  /** Dollars for one euro, as published by the European Central Bank. */
  rate: number;
  /** Billed by the minute, in dollars. `clips` replaces {from} and {upto}. */
  theirs: VersusTool & { price: number; units: number; gives: Given[]; clips: string };
  /** Billed by the clip, in euros: today's facts, filled in as text. `clips` replaces {count}. */
  ours: VersusTool & { price: string; units: string; clips: { one: string; many: string } };
  /** Under the slider: the longest video the plan accepts, where the slider stops. */
  longer: string;
  /** Left out when the page says what a month gives and no price per clip: the two costs go with it. */
  cheaper?: { theirs: string; ours: string; even: string };
  /** The last line. {minutes} is replaced by the minutes of video per clip where both cost the same. */
  closing: string;
};

export type Currency = "EUR" | "USD" | "GBP";
/** What a page sells: so many clips for so much. */
export type Pack = { clips: number; amount: number; currency: Currency };
/** Somebody who sells clips. One price list for each page that was read: several make a range. */
export type Seller = { who: "agency" | "freelancer" | "tool"; name: string; trade: string; note: string; lists: Pack[][] };
export type QuoteDemoCopy = {
  kind: "quote";
  title: string;
  label: string;
  clipsLabel: string;
  clipsUnit: string;
  clips: { value: number; min: number; max: number; step: number };
  lengthLabel: string;
  lengths: { short: string; long: string };
  /** What one euro is worth, by the European Central Bank. Every total is given in `currency`. */
  rates: Record<Currency, number>;
  currency: Currency;
  /** {from} and {upto} are replaced. */
  range: string;
  sellers: Seller[];
  /** Our own tool. Its month is in euros: today's facts, filled in as text. */
  ours: {
    name: string;
    trade: string;
    amount: string;
    units: string;
    note: string;
    /** In place of the total, when the month asks for more clips or the episodes are too long. */
    many: string;
    long: string;
  };
  /** The answer, beside the settings. {freelancer} and {agency} are replaced by the lowest total of each. */
  answers: { fits: string; many: string; long: string };
};

export type OfferDemoCopy = {
  kind: "offer";
  title: string;
  label: string;
  priceLabel: string;
  priceUnit: string;
  /** Euros for one clip. */
  price: { value: number; min: number; max: number; step: number };
  /** How many people get the paid trial. {total} is replaced. */
  people: number;
  trial: string;
  /** What the listings ask for one clip, in euros. */
  asks: number[];
  asksLabel: string;
  /** One for each number of listings the offer beats, none to all. {price} is replaced. */
  verdicts: string[];
  messageTitle: string;
  presetsLabel: string;
  /** One message for each kind of person. {price} is replaced; [what is in brackets] is left for the reader to fill, and marked. */
  presets: { id: string; label: string; message: string[] }[];
  copy: { idle: string; done: string; failed: string };
};

/** One sentence of a clip, and how many of a hundred people are still there at the end of it. */
export type CurveLine = { text: string; seconds: number; left: number; /** The one to take out. */ cut?: boolean };
export type CurveDemoCopy = {
  kind: "curve";
  title: string;
  label: string;
  pickLabel: string;
  /** The same moment cut in several ways, each with its own curve. */
  shapes: { id: string; label: string; lines: CurveLine[]; answer: string }[];
  /** What the two parts of a bar are. */
  here: string;
  gone: string;
};

export type DemoCopy =
  | CutDemoCopy
  | CampaignDemoCopy
  | CropDemoCopy
  | BriefDemoCopy
  | CostDemoCopy
  | LookDemoCopy
  | VersusDemoCopy
  | QuoteDemoCopy
  | OfferDemoCopy
  | CurveDemoCopy;

/* ── Pages ── */

/** Who one page is written for. A page for everybody is for nobody. */
export type Reader = {
  /** A streamer or creator who wants to break through, an agency that wants more campaigns, a young clipper who wants to earn more. */
  who: "creator" | "agency" | "clipper";
  /** What they type, once in the whole site. */
  query: string;
  /** What they leave with. */
  leaves: string;
};

export type ArticleCopy = {
  /** Never shown: it keeps the page honest about whom it speaks to, and links it to the page written for them. */
  reader?: Reader;
  meta: { title: string; description: string };
  titleA: string;
  titleB: string;
  lead: string;
  /** The button under the lead, for pages about the tool itself. */
  /** The search asks for the tool itself: the field where a video is pasted is in the first screen. */
  start?: boolean;
  publishedIso: string;
  updatedIso: string;
  demo?: DemoCopy;
  sections: ArticleSection[];
};

export type GuideCopy = ArticleCopy & {
  slug: string;
  /** Slug of the same guide in the other language, when there is one. */
  twin?: string;
  category: string;
  /** Its row on the guides index. */
  card: { title: string; text: string };
  /** Slugs to read next. */
  next: string[];
};

/** A page about the tool, outside the guides. `next`: guides to read after it. */
export type SearchPageCopy = ArticleCopy & {
  /** How the other pages announce this one. */
  card: { title: string; text: string };
  next: string[];
};

export type GuidesIndexCopy = {
  meta: { title: string; description: string };
  titleA: string;
  titleB: string;
  lead: string;
  /** Words shared by every guide of this language. */
  labels: ArticleLabels;
};

export type ArticleLabels = {
  toc: string;
  /** "Mis à jour le" */
  updated: string;
  /** "de lecture" */
  reading: string;
  source: { one: string; many: string };
  /** "lue le", "lues le", and "lues les" when the days differ. */
  read: { one: string; many: string; days: string };
  next: string;
};
