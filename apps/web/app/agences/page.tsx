import { AgenciesPage } from "@/components/site/page-kit";
import { siteMetadata } from "@/components/site/site-chrome";
import { getPages } from "@/content/pages";

export const metadata = siteMetadata("fr", "agencies", getPages("fr").agencies.meta);

export default function Page() {
  return <AgenciesPage locale="fr" />;
}
