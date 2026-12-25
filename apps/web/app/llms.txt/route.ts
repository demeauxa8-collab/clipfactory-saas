import { SITE_ROUTES, SEO_ROUTES } from "@/content/pages";
import { GUIDES } from "@/content/doc";
import { SITE } from "@/lib/site";

const url = (path: string) => `${SITE.url}${path}`;

const TRIAL = SITE.trialEnabled
  ? "- A free trial is available: 15 credits, one video of at most 15 minutes, a watermarked preview of the clips. Downloading the files, without watermark, requires a paid plan."
  : "- A free trial (15 credits, one video of at most 15 minutes, watermarked preview only) is being prepared and is not available yet.";

const CONTENT = `# ${SITE.name}

> ${SITE.longDescription}

## What ClipFactory does

- The user writes a short campaign brief (audience, goal, tone, topics to avoid) and pastes the link of a public YouTube video.
- ClipFactory transcribes the whole video word by word, looks at the images, picks the moments that serve the brief, and cuts each clip on the words actually spoken, so a clip starts on a word and ends on a finished sentence.
- It delivers up to three vertical clips (MP4, 1080 × 1920, 12 to 60 seconds) with burned-in captions and no watermark. Each clip comes with a score out of 100 and the reason it was chosen.
- Languages: French and English.
- Fewer than three clips are delivered when the video does not contain enough good moments.

## Plans and credits

- 1 credit = 1 started minute of source video. If an analysis fails, its credits are returned.
- Starter: €29 per month, 300 credits per month, videos up to 30 minutes.
- Pro: €79 per month, 1,000 credits per month, videos up to 60 minutes (listed on the pricing page; check there whether it is open).
- Agency: on quote.
${TRIAL}
- Subscriptions are monthly, paid by card through Stripe, and can be cancelled at the end of the period from the billing portal.

## Limits

- Source: public YouTube links only. No file upload, no other video platform.
- No built-in video editor and no automatic publishing: the user downloads the files and posts them.
- ClipFactory does not guarantee views, virality, revenue from clipping campaigns, or a fixed number of usable clips. The score is a ranking aid, not a prediction.
- The user must hold the rights to the videos they submit.

## Pages (French is the master language)

- [Accueil](${url("/")}) · [Home (English)](${url("/en")})
- [Fonctionnement](${url(SITE_ROUTES.how.fr)}) · [How it works](${url(SITE_ROUTES.how.en)})
- [Pour qui](${url(SITE_ROUTES.who.fr)}) · [Who it is for](${url(SITE_ROUTES.who.en)})
- [Tarifs](${url(SITE_ROUTES.pricing.fr)}) · [Pricing](${url(SITE_ROUTES.pricing.en)})
- [Comparatif](${url(SITE_ROUTES.compare.fr)}) · [Compare](${url(SITE_ROUTES.compare.en)})
- [Questions fréquentes](${url(SITE_ROUTES.faq.fr)}) · [FAQ](${url(SITE_ROUTES.faq.en)})
- [Outil de clipping IA](${url(SEO_ROUTES.clippingIa)}): what AI clipping is, for whom, what it costs (French).
- [Outils de clipping IA : comparer](${url(SEO_ROUTES.clippingTools)}): a method to compare clipping tools (French).
- [Clipping guides](${url(SEO_ROUTES.guides)}) (English):
${GUIDES.guides.map((guide) => `  - [${guide.meta.title}](${url(`${SEO_ROUTES.guides}/${guide.slug}`)})`).join("\n")}
- Legal: [Mentions légales](${url(SITE_ROUTES.notice.fr)}), [CGU](${url(SITE_ROUTES.terms.fr)}), [CGV](${url(SITE_ROUTES.sales.fr)}), [Confidentialité](${url(SITE_ROUTES.privacy.fr)}) (English versions under /en/legal/).

## Contact

- Brand: ${SITE.name}
- Support: ${SITE.contactEmail}

## Source note

This file is a short factual aid for agents and readers. The visible pages, the pricing page and the legal pages are the authoritative sources when details change. Last reviewed: 2026-12-21.
`;

export function GET() {
  return new Response(CONTENT, {
    headers: { "Content-Type": "text/plain; charset=utf-8" },
  });
}
