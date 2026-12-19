import { HowPage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("en", "how", getPages("en").how.meta);

export default function Page() {
  return <HowPage locale="en" />;
}
