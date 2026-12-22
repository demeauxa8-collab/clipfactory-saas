import { LegalPage, legalMetadata } from "@/components/site/legal-pages";

export const metadata = legalMetadata("en", "terms");

export default function Page() {
  return <LegalPage locale="en" docKey="terms" />;
}
