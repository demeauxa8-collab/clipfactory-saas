import { ClippersPage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("en", "clippers", getPages("en").clippers.meta);

export default function Page() {
  return <ClippersPage locale="en" />;
}
