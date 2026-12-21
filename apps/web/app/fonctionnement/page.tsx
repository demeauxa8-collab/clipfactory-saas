import { HowPage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("fr", "how", getPages("fr").how.meta);

export default function Page() {
  return <HowPage locale="fr" />;
}
