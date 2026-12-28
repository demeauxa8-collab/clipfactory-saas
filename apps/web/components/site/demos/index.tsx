// The thing to try at the top of a page. Each demo loads only on the page that
// shows it: a guide without one ships no script for it.

import dynamic from "next/dynamic";

import type { DemoCopy } from "@/content/article";
import type { SiteLocale } from "@/content/pages";

const CutDemo = dynamic(() => import("./cut-demo").then((demo) => demo.CutDemo));
const CampaignDemo = dynamic(() => import("./campaign-demo").then((demo) => demo.CampaignDemo));
const CropDemo = dynamic(() => import("./crop-demo").then((demo) => demo.CropDemo));
const BriefDemo = dynamic(() => import("./brief-demo").then((demo) => demo.BriefDemo));
const CostDemo = dynamic(() => import("./cost-demo").then((demo) => demo.CostDemo));
const LookDemo = dynamic(() => import("./look-demo").then((demo) => demo.LookDemo));
const VersusDemo = dynamic(() => import("./versus-demo").then((demo) => demo.VersusDemo));
const QuoteDemo = dynamic(() => import("./quote-demo").then((demo) => demo.QuoteDemo));
const OfferDemo = dynamic(() => import("./offer-demo").then((demo) => demo.OfferDemo));
const CurveDemo = dynamic(() => import("./curve-demo").then((demo) => demo.CurveDemo));

export function Demo({ copy, locale }: { copy: DemoCopy; locale: SiteLocale }) {
  switch (copy.kind) {
    case "cut":
      return <CutDemo copy={copy} />;
    case "campaign":
      return <CampaignDemo copy={copy} locale={locale} />;
    case "crop":
      return <CropDemo copy={copy} />;
    case "brief":
      return <BriefDemo copy={copy} />;
    case "cost":
      return <CostDemo copy={copy} locale={locale} />;
    case "look":
      return <LookDemo copy={copy} />;
    case "versus":
      return <VersusDemo copy={copy} locale={locale} />;
    case "quote":
      return <QuoteDemo copy={copy} locale={locale} />;
    case "offer":
      return <OfferDemo copy={copy} locale={locale} />;
    case "curve":
      return <CurveDemo copy={copy} />;
  }
}
