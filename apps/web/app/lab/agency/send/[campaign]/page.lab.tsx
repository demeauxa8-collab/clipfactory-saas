import { TriageSummary } from "@/components/agency/triage-summary";

export default async function Page({ params }: { params: Promise<{ campaign: string }> }) {
  return <TriageSummary campaignId={(await params).campaign} />;
}
