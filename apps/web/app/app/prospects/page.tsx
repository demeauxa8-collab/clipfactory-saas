import { notFound } from "next/navigation";
import { Page } from "@/components/workspace/page";
import { PageTitle } from "@/components/workspace/parts";
import { FirstProspect } from "@/components/workspace/prospects/first-prospect";
import { AddProspect } from "@/components/workspace/prospects/prospect-form";
import { ProspectList } from "@/components/workspace/prospects/prospect-list";
import { PageHeader } from "@/components/workspace/shell";
import { getI18n } from "@/lib/i18n/server";
import { requireAccount } from "@/lib/workspace/account";
import { listByTurn } from "@/lib/workspace/prospect-queries";
import { YOURS } from "@/lib/workspace/prospects";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("ws.prospects.title") };
}

/** The people an account wants to win: whose turn it is, and one more to add. */
export default async function ProspectsPage() {
  const [{ t }, account, groups] = await Promise.all([getI18n(), requireAccount(), listByTurn()]);
  if (!account.prospects) notFound();
  const crumbs = [{ label: t("ws.prospects.title") }];
  if (groups.length === 0)
    return (
      <>
        <PageHeader crumbs={crumbs} />
        <FirstProspect admission={account.admission} plan={account.starter} t={t} />
      </>
    );
  const yours = groups.flatMap(({ turn, people }) => (YOURS.has(turn) ? [{ turn, count: people.length }] : []));
  return (
    <>
      <PageHeader crumbs={crumbs} />
      <Page>
        <PageTitle
          title={t("ws.prospects.title")}
          meta={
            yours.length > 0
              ? yours
                  .map(({ turn, count }) => t(`ws.prospects.day.${turn as "send" | "remind" | "ask" | "stopped"}`, { count }))
                  .join(", ")
              : t("ws.prospects.day.none")
          }
          actions={<AddProspect admission={account.admission} plan={account.starter} quiet={yours.length > 0} />}
        />
        <div className="mt-6">
          <ProspectList groups={groups} />
        </div>
      </Page>
    </>
  );
}
