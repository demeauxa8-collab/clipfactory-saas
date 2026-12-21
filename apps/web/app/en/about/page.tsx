import { AboutPage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("en", "about", getPages("en").about.meta);

export default function Page() {
  return <AboutPage locale="en" />;
}
