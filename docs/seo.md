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
| Prices, clips per month, which plans can be bought | `apps/web/content/plans.ts` |
| Features the texts may mention | `apps/web/content/launch.ts` |
| Site pages (home, pricing, FAQ…) | `content/landing.*.json`, `content/pages.*.json` |
| Guides | `content/guides.*.json` |
| Pages written for one French search | `content/seo.fr.json` |
| Facts put into the texts, French spacing | `content/fill.ts` |
| Titles, canonical, language links, share card | `lib/page-metadata.ts` |
| Structured data | `components/marketing/json-ld.tsx`, `lib/plan-offers.ts` |
| Sitemap, `llms.txt` | `app/sitemap.ts`, `app/llms.txt/route.ts`, both from `content/articles.ts` |

No price and no number of clips is written by hand: texts say `{{starterPrice}}`, `{{starterClips}}`. A sentence about
a feature sits between `{{#name}}` and `{{/name}}` and leaves the site when its line in `launch.ts` turns to `false`.

The rule for counting, in the same words everywhere: “A clip is counted once delivered, and its two versions count as
one.”

## Languages

French at the root, English under `/en`, guides of both languages under `/guides/<slug>`. A page declares its other
language only when it exists (`twin`). English pages are written in English for an English search.

## What the tests hold

`npm test` in `apps/web` fails when a page has no title, two pages share a title, a description or a search, a language
has no way back, a link leads nowhere, a price is written by hand, a closed plan is sold, a text still counts minutes, or
a feature that is off is still described.

## Never

Bought links, pages made in series, invented reviews, customers or figures, a competitor's price without its official
page and the date it was read, a promise of views or income.
