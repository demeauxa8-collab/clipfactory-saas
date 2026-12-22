import { Triage } from "@/components/agency/triage";
import { ListTriage } from "../../_directions/list";
import { OneByOne } from "../../_directions/one";
import { SheetTriage } from "../../_directions/sheet";

/** `?d=a|b|c` shows one of the three ways to sort that are being compared; without it, the tested one. */
export default async function Page({
  params,
  searchParams,
}: {
  params: Promise<{ campaign: string }>;
  searchParams: Promise<{ d?: string }>;
}) {
  const campaignId = (await params).campaign;
  const way = (await searchParams).d;
  if (way === "a") return <OneByOne campaignId={campaignId} />;
  if (way === "b") return <SheetTriage campaignId={campaignId} />;
  if (way === "c") return <ListTriage campaignId={campaignId} />;
  return <Triage campaignId={campaignId} />;
}
