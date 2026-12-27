# Search

How the public pages are written, listed and checked. The address of the site is `https://www.clipsfactory.app`
(`NEXT_PUBLIC_SITE_URL` in production).

## One page, one reader, one search

Every article names its reader in its file (`reader.who`, `reader.query`, `reader.leaves`), and no two pages may
name the same search. The three readers, in order:

1. `creator`: a streamer or creator who wants to break through.
2. `agency`: a mid-size clipping agency that wants to run more campaigns.
3. `clipper`: a young clipper who wants to earn more.

A page exists only when it answers better than what is ranked today: something to try, a template to copy, an edited
example. A definition alone is a section of another page, not a page.

## Where things live

| What | Where |
| --- | --- |
| Prices, clips per month, longest video, which plans can be bought | `apps/web/content/plans.ts` |
| Features the texts may mention, pages that can be taken down | `apps/web/content/launch.ts` |
| Site pages (home, pricing, FAQ…) | `content/landing.*.json`, `content/pages.*.json` |
| Guides | `content/guides.*.json` |
| Pages written for one French search | `content/seo.fr.json` |
| Facts put into the texts, French spacing | `content/fill.ts` |
| Titles, canonical, language links, share card | `lib/page-metadata.ts` |
| Structured data | `components/marketing/json-ld.tsx`, `lib/plan-offers.ts` |
| Sitemap, `llms.txt` | `app/sitemap.ts`, `app/llms.txt/route.ts`, both from `content/articles.ts` |
| Share images | `public/media/share/<slug>.jpg`, drawn by `scripts/share-images.mjs` |
| IndexNow | `scripts/indexnow.mjs`, its key in `public/<key>.txt` |

No price, no number of clips and no length of video is written by hand: texts say `{{starterPrice}}`,
`{{starterClips}}`, `{{starterLongest}}`. A sentence about a feature sits between `{{#name}}` and `{{/name}}` and
leaves the site when its line in `launch.ts` turns to `false`.

## Switches, before a release

One line each, then a build. Nothing else has to be edited: `npm test` reads every text with each switch off.

| Line | Off |
| --- | --- |
| `twoVersions`, `threeStyles`, `autoCampaign`, `topTexts` | every sentence about that feature leaves, in both languages |
| `twitchLinks` | today's state: a Twitch replay is exported to YouTube first. On: the pages say its link can be pasted |
| `pricePerClip` | the comparisons say what a month contains instead of a price per clip |
| `opusclipPage` | the page answers 404, its links, its line in the sitemap and in `llms.txt` leave with it |
| `open` of a plan, in `plans.ts` | the plan is announced, not sold: no price for search engines, dimmed on the pages |
| `videoMinutes`, in `plans.ts` | must equal `max_video_minutes` in the database, a test compares them |

The free trial follows `NEXT_PUBLIC_TRIAL_ENABLED`. What it gives, everywhere in the same words: one clip, watched in
full on the site with our name on the picture, no card; downloading needs a plan.

The rule for counting, in the same words everywhere: “A clip is counted once delivered, and its two versions count as
one.”

## Languages

French at the root, English under `/en`, guides of both languages under `/guides/<slug>`. A page declares its other
language only when it exists (`twin`). English pages are written in English for an English search.

## Share images

After a change of title or of the demo, start the built site, then
`node scripts/share-images.mjs http://localhost:3100 /clipping-ia /guides/clipper-un-podcast` (one or more addresses).
Each picture is the page's own title and demo, so two pages never share the same card.

## Telling search engines

Bing, Yandex, Naver, Seznam, Yep and Amazon read IndexNow: one message lists the pages that are new or have changed.
Google does not read it and goes through Search Console, by hand. The message is sent by a person, once the live site
has been checked:

```sh
cd apps/web
node scripts/indexnow.mjs                      # what would be sent, for every page
node scripts/indexnow.mjs --send               # sends it: after a redesign
node scripts/indexnow.mjs --send --since 2027-01-05    # only the guides dated from that day on
node scripts/indexnow.mjs --send /tarifs /faq          # only these
```

It refuses to send while the live site does not serve the key. The key is public by design. To replace it, rename the
file and its content together. Announce a page when it changes, not every day.

## What the tests hold

`npm test` in `apps/web` fails when a page has no title, two pages share a title, a description or a search, a language
has no way back, a link leads nowhere, a price is written by hand, a closed plan is sold, a text still counts minutes, or
a feature that is off is still described.

## Never

Bought links, pages made in series, invented reviews, customers or figures, a competitor's price without its official
page and the date it was read, a promise of views or income.
