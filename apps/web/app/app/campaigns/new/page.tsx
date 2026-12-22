import { NewCampaignForm } from "@/app/app/campaigns/new/new-campaign-form";
import { Page } from "@/components/workspace/page";
import { PageTitle } from "@/components/workspace/parts";
import { PageHeader } from "@/components/workspace/shell";
import { getI18n } from "@/lib/i18n/server";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("ws.create.metaTitle") };
}

export default async function NewCampaignPage() {
  const { t } = await getI18n();
  return (
    <>
      <PageHeader crumbs={[{ label: t("ws.home.title"), href: "/app" }, { label: t("ws.create.title") }]} />
      <Page narrow>
        <PageTitle title={t("ws.create.title")} meta={t("ws.create.lead")} />
        <NewCampaignForm />
      </Page>
    </>
  );
}
