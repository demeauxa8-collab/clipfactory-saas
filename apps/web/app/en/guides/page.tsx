import { GuidesIndexPage, guidesIndexMetadata } from "@/components/site/seo-pages";

export const metadata = guidesIndexMetadata("en");

export default function Page() {
  return <GuidesIndexPage locale="en" />;
}
