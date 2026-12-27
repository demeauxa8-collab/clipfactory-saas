// What the product does today, for the pages that talk about it.
//
// In the texts (content/*.json), a sentence written between {{#name}} and {{/name}}
// is published only while its line below is true. A whole block can carry
// `"if": "name"` instead. Turn a line to false and every sentence about that feature
// leaves the site at the next build, in both languages.

import { SITE } from "@/lib/site";

export const LIVE = {
  /** Every clip arrives in two versions, and the customer picks one. */
  twoVersions: true,
  /** Each video gets its own sheet: who speaks, who the clips are for. */
  autoCampaign: true,
  /** The three caption looks: Brut, Étiquettes, Surligné. */
  threeStyles: true,
  /** Titles for the top of the clip, proposed and ready to copy. */
  topTexts: true,
  /** Whether a Twitch replay can be pasted as it is. Today only YouTube links are read. */
  twitchLinks: false,
  /** The free trial. Same switch as the trial card of the pricing page. */
  trial: SITE.trialEnabled,
  /** Whether a plan can be paid for. False: the button of a paid plan leads to the free clip first. */
  payments: SITE.paymentsOpen,
  /** How the comparisons say our price: per clip (true), or what a month contains (false). */
  pricePerClip: true,
  /** The page « alternative à OpusClip ». False: its address answers 404, and its links and its lines in the sitemap and llms.txt go with it. */
  opusclipPage: true,
} as const;
