import { CampaignPage } from "@/components/agency/campaign-page";

export default async function Page({ params }: { params: Promise<{ campaign: string }> }) {
  return <CampaignPage campaignId={(await params).campaign} />;
}
