import { FaqPage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("fr", "faq", getPages("fr").faqPage.meta);

export default function Page() {
  return <FaqPage locale="fr" />;
}
