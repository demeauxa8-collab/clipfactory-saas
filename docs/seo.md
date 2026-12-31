# Search

How the public pages are written, listed and checked. The address of the site is `https://www.clipsfactory.app`
(`NEXT_PUBLIC_SITE_URL` in production).

## One page, one reader, one search

Every article names its reader in its file (`reader.who`, `reader.query`, `reader.leaves`), and no two pages may
name the same search. The three readers, in order:

1. `creator`: a streamer or creator who wants to break through.
2. `agency`: a mid-size clipping agency that wants to run more campaigns.
3. `clipper`: a young clipper who wants to earn more.

One thread holds the site: the home names the three, each has a tab there, and an agency and a clipper have their own page
(`/agences`, `/clippeurs`). A guide sends its reader to that page first, from `reader.who`: nothing to write by hand.

A page exists only when it answers better than what is ranked today: something to try, a template to copy, an edited
example. A definition alone is a section of another page, not a page.

## A page an assistant can quote

ChatGPT, Claude, Perplexity and Google's AI answers read pages the way search engines do, and quote the ones that
answer first. Nothing special is needed for them: no markup of their own, no line in `robots.ts`, which lets everybody in.

- **`lead` is the answer.** Two or three sentences that stand alone, with the name ClipFactory in them when the page is
  about it. A test refuses a lead that speaks of paying or downloading: it is quoted for months, whatever the switches say.
- **A heading is the question people type**, and the first sentence under it answers it, before any story. In a guide,
  two or three headings stay plain advice: a page made only of questions reads like an FAQ.
- **A comparison is a real table** (`grid`), a figure carries its date, a source its address and the day it was read (`src`).
- **The date is printed** (`updatedIso`, and `PAGES_UPDATED` in `content/pages.ts` for the site pages). Change it when
  the text changes, never to look fresh.
- **Everything reads without JavaScript.** `/llms.txt` repeats each `lead`; what it says of the product is in
  `content/llms.ts`.

## A guide opens on something to move

`demo` in the guide's file, one kind each (`DemoCopy` in `content/article.ts`), drawn by `components/site/demos/<kind>-demo.tsx`
and loaded on its own. The answer stands beside the control and, on a phone, on the same screen; its room is kept, so nothing
moves. Every invented name, line or curve is said to be invented, on the demo itself. A new kind also needs its still in
`guides-index.tsx` and its line in `PICTURES` and `DRAWN` (share images).

**Someone else's study or price** is read on its own page, dated, and followed by what it does not say: who was counted,
over what period, for which accounts. A search result, a blog or another tool is never the source.

## Where things live

| What | Where |
| --- | --- |
| Prices, clips per month, longest video, which plans can be bought | `apps/web/content/plans.ts` |
| Features the texts may mention, pages that can be taken down | `apps/web/content/launch.ts` |
| Site pages (home, pricing, FAQ…) | `content/landing.*.json`, `content/pages.*.json` |
| Guides | `content/guides.*.json` |
| Pages written for one French search | `content/seo.fr.json`, `content/alternative-opusclip.fr.json` |
| What changed in the product | `content/changelog.fr.json` |
| The blocks an article is made of | `content/article.ts` |
| Facts put into the texts, French spacing | `content/fill.ts` |
| Titles, canonical, language links, share card | `lib/page-metadata.ts` |
| Structured data | `components/marketing/json-ld.tsx`, `lib/plan-offers.ts` |
| Sitemap | `app/sitemap.ts`, from `content/articles.ts` |
| `llms.txt` | `app/llms.txt/route.ts`, its words in `content/llms.ts` |
| Share images | `public/media/share/<name>.jpg`, drawn by `scripts/share-images.mjs` |
| IndexNow | `scripts/indexnow.mjs`, its key in `public/<key>.txt` |

No price, no number of clips and no length of video is written by hand: texts say `{{starterPrice}}`,
`{{starterClips}}`, `{{starterLongest}}`. A sentence about a feature sits between `{{#name}}` and `{{/name}}` and
leaves the site when its line in `launch.ts` turns to `false`; what replaces it sits between `{{^name}}` and `{{/name}}`.
Colours, corners and the font come from the tokens of `[data-site]`, the app's own: no page writes one by hand.

## Switches, before a release

One line each, then a build. Nothing else has to be edited: `npm test` reads every text with each switch off.

| Line | Off |
| --- | --- |
| `twoVersions`, `threeStyles`, `autoCampaign`, `topTexts` | every sentence about that feature leaves, in both languages, and a true one takes its place. All four off is the first editor: the demos show its captions. The picture of `/clipping-ia` shows two versions, so take its line out of `DRAWN`, and draw the two of the home again |
| `payments` | today's state, unless `NEXT_PUBLIC_PAYMENTS_OPEN` is `1`: no page says to pay or to download, plans are announced, and search engines get prices without an availability |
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

## The field that starts a clip

`<StartField>` takes the link of a video. One per page: at the end (`SiteClosing`), or, on a page that answers a buyer's
question, right after the answer, with a `start` block and `"start": true` on the page. Any other start button carries
`data-start`, so that the phone's bottom bar steps aside while it is on screen. No text ever writes an address to `/login`
with a video in it.

An app picture inside an article is a `screen` block. It says that its episode is invented.

## Share images

The home has one per language, the pages in `DRAWN` have their own, every other page is shared with the home's
(`SITE_IMAGE` and `DRAWN` in `lib/page-metadata.ts`). Each one is the title of the page and its one idea, drawn from what
the site already shows: `PICTURES`, in the script. After a change of title, start the site, then

```sh
cd apps/web
node scripts/share-images.mjs http://localhost:3100 /clipping-ia /guides/clipper-un-podcast   # or no address, for all
```

Look at them at 300 px wide, the size of a message. No price on them, and never an invented word beside a real face: a
picture that has been shared stays for weeks.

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
has no way back, a link leads nowhere, a price is written by hand, a closed plan is sold, a text still counts minutes, a
feature that is off is still described, a page says to pay while payments are closed, or a share picture is missing or
too heavy for a messenger.

## Never

Bought links, pages made in series, invented reviews, customers or figures, a competitor's price without its official
page and the date it was read, a promise of views or income.
