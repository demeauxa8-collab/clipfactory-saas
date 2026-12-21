import { WhoPage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("fr", "who", getPages("fr").who.meta);

export default function Page() {
  return <WhoPage locale="fr" />;
}
