import { Page } from "@/components/workspace/page";
import { ButtonLink, EmptyBox } from "@/components/workspace/parts";
import { PageHeader } from "@/components/workspace/shell";
import { getI18n } from "@/lib/i18n/server";

export default async function AppNotFound() {
  const { t } = await getI18n();
  return (
    <>
      <PageHeader crumbs={[{ label: t("ws.home.title"), href: "/app" }]} />
      <Page>
        <EmptyBox
          title={t("ws.fault.missingTitle")}
          action={<ButtonLink href="/app">{t("ws.fault.missingAction")}</ButtonLink>}
        >
          {t("ws.fault.missingBody")}
        </EmptyBox>
      </Page>
    </>
  );
}
