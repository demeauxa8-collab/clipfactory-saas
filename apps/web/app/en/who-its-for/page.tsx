import { WhoPage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("en", "who", getPages("en").who.meta);

export default function Page() {
  return <WhoPage locale="en" />;
}
