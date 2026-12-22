import { Triage } from "@/components/agency/triage";

export default async function Page({ params }: { params: Promise<{ campaign: string }> }) {
  return <Triage campaignId={(await params).campaign} />;
}
