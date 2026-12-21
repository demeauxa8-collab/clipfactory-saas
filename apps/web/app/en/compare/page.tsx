import { ComparePage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("en", "compare", getPages("en").compare.meta);

export default function Page() {
  return <ComparePage locale="en" />;
}
