import { GuidesIndexPage, guidesIndexMetadata } from "@/components/site/seo-pages";

export const metadata = guidesIndexMetadata("fr");

export default function Page() {
  return <GuidesIndexPage locale="fr" />;
}
