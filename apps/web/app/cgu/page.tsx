import { LegalPage, legalMetadata } from "@/components/site/legal-pages";

export const metadata = legalMetadata("fr", "terms");

export default function Page() {
  return <LegalPage locale="fr" docKey="terms" />;
}
