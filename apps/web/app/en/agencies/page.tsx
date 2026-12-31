import { AgenciesPage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("en", "agencies", getPages("en").agencies.meta);

export default function Page() {
  return <AgenciesPage locale="en" />;
}
