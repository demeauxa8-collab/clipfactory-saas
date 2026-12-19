import { PricingPage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("fr", "pricing", getPages("fr").pricingPage.meta);

export default function Page() {
  return <PricingPage locale="fr" />;
}
