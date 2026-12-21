import { LegalPage, legalMetadata } from "@/components/site/legal-pages";

export const metadata = legalMetadata("fr", "sales");

export default function Page() {
  return <LegalPage locale="fr" docKey="sales" />;
}
