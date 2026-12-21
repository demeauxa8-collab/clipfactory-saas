import { LegalPage, legalMetadata } from "@/components/site/legal-pages";

export const metadata = legalMetadata("en", "notice");

export default function Page() {
  return <LegalPage locale="en" docKey="notice" />;
}
