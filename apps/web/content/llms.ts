// What /llms.txt says: the site in one page, for the assistants that read it.

import { SITE } from "@/lib/site";

import { listedPages } from "./articles";
import { fillText, type Facts } from "./fill";
import { getPages, LEGAL_ROUTE_KEYS, SITE_ROUTES, type PagesCopy } from "./pages";

const link = (title: string, path: string) => `[${title}](${SITE.url}${path})`;

type PageName = keyof PagesCopy["nav"];
const [fr, en] = [getPages("fr"), getPages("en")];

/** The answer a page opens on. The prices have their own part, the questions are too many. */
const LEADS: Partial<Record<PageName, string>> = { how: en.how.lead, who: en.who.lead, agencies: en.agencies.lead, clippers: en.clippers.meta.description, compare: en.compare.lead, about: en.about.lead };

/** A page in both languages: "- [Comparatif](…) · [Compare](…): ClipFactory gives you few clips…". */
const pair = (name: PageName) =>
  [`- ${link(fr.nav[name], SITE_ROUTES[name].fr)} · ${link(en.nav[name], SITE_ROUTES[name].en)}`, LEADS[name]].filter(Boolean).join(": ");

// Same facts, same switches as the pages: a line about a feature that is off disappears.
const LINES = [
  `# ${SITE.name}`,
  "",
  `> ${SITE.name} is an AI clipping tool made in France, for videos in French and in English. It turns the link of a YouTube video into three clips at most, vertical and captioned, for TikTok, Reels and Shorts.{{#twoVersions}} Each clip arrives in two versions, and the customer keeps one.{{/twoVersions}}`,
  "",
  "## What it does",
  "",
  "- The customer pastes the link of a public YouTube video they have the right to use.",
  "- {{#autoCampaign}}A sheet about the video fills itself in: who speaks, what is publicly known about the guests, who the video is for.{{/autoCampaign}}",
  "- {{^autoCampaign}}The customer can write a brief: who the clips are for, in what tone, what to avoid. The pick follows it.{{/autoCampaign}}",
  "- It listens to the whole video, keeps the stories that make sense on their own, puts a strong moment first and the answer last.",
  "- {{#twoVersions}}Each story is edited twice, with two different openings.{{/twoVersions}}{{#threeStyles}} There are three caption looks: Plain (Brut), Labels (Étiquettes), Highlighted (Surligné).{{/threeStyles}}",
  "- {{#topTexts}}Title ideas come with each clip, to copy into a caption.{{/topTexts}}",
  "- Files are vertical MP4, 1080 × 1920, with burned-in captions.",
  "",
  "## Price",
  "",
  "- A clip is counted once delivered{{#twoVersions}}, and its two versions count as one{{/twoVersions}}. A video that gives no clip costs nothing.",
  "- {{starterName}}: {{starterPrice}} a month, {{starterClips}} clips.",
  "- {{proName}}: {{proPrice}} a month, {{proClips}} clips.{{^proOpen}} Announced, not on sale yet.{{/proOpen}}",
  "- {{#trial}}Free trial: {{trialOffer}}. It is watched in full on the site, with the ClipFactory name on the picture. A file, without that name, needs a paid plan.{{/trial}}",
  "- Longest video: {{starterLongest}} on {{starterName}}, {{proLongest}} on {{proName}}{{#trial}}, {{trialLongest}} on the free trial{{/trial}}.",
  "- Monthly, paid by card through Stripe, cancelled by the customer from the Subscription page.{{^payments}} Payments are not open yet{{#trial}}: today every start button leads to the free clip{{/trial}}.{{/payments}}",
  "",
  "## What it does not do",
  "",
  "- No file upload and no other platform than YouTube, no built-in editor, no scheduling or automatic posting.",
  "- It promises neither views nor income.",
  "- It gives no right on a video: the customer needs the rights, or the permission of whoever holds them.",
  "",
  "## Pages",
  "",
  `- ${link("Accueil", SITE_ROUTES.home.fr)} · ${link("Home", SITE_ROUTES.home.en)}`,
  pair("how"),
  pair("who"),
  pair("agencies"),
  pair("clippers"),
  pair("pricing"),
  pair("compare"),
  pair("faq"),
  pair("about"),
  "",
  "## Guides",
  "",
  ...listedPages().map(({ path, locale, meta, lead }) => `- ${link(meta.title, path)} (${locale === "fr" ? "French" : "English"}): ${lead}`),
  "",
  "## Legal and contact",
  "",
  `- ${LEGAL_ROUTE_KEYS.map((key) => `${SITE.url}${SITE_ROUTES[key].en}`).join(" · ")}`,
  `- ${SITE.contactEmail}`,
  "",
];

export const llmsText = (facts: Facts): string =>
  LINES.map((line) => (line ? fillText(line, facts) : line))
    .filter((line) => line !== null && line !== "-")
    .join("\n");
