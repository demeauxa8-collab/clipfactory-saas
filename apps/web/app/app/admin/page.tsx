import { notFound } from "next/navigation";
import { OwnerMoney } from "@/components/workspace/owner/money";
import { OwnerPath } from "@/components/workspace/owner/path";
import { OwnerPeople } from "@/components/workspace/owner/people";
import { OwnerTodo } from "@/components/workspace/owner/todo";
import { OwnerVideos } from "@/components/workspace/owner/videos";
import { Page } from "@/components/workspace/page";
import { EmptyBox, Notice, PageTitle } from "@/components/workspace/parts";
import { RefreshWhile } from "@/components/workspace/refresh";
import { PageHeader } from "@/components/workspace/shell";
import { adminFetch } from "@/lib/admin-api";
import { formatRelative } from "@/lib/i18n/format";
import { getI18n } from "@/lib/i18n/server";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount } from "@/lib/workspace/account";
import { shownOf, type OwnerSpace } from "@/lib/workspace/owner";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("ws.admin.nav") };
}

/** How the service goes, for the person who runs it: who waits for them, and where people stop. */
export default async function AdminPage({ searchParams }: { searchParams: Promise<{ stop?: string | string[] }> }) {
  const [{ locale, t }, account, { stop }] = await Promise.all([getI18n(), requireAccount(), searchParams]);
  if (!account.admin) notFound();
  const shown = shownOf(stop);
  const space = await adminFetch<OwnerSpace>(`/admin/space${shown ? `?among=${shown}` : ""}`);
  const signed = space.path[0]!.people;
  const waiting = space.reports.length + space.left_empty.length;
  return (
    <>
      <PageHeader crumbs={[{ label: t("ws.admin.nav") }]} />
      <Page besideOnly aside={<OwnerMoney money={space.money} path={space.path} shown={shown} among={space.among} id="money-beside" locale={locale} t={t} />}>
        <RefreshWhile moving={space.videos.some(({ status }) => RUNNING_STATUSES.has(status))} />
        <PageTitle
          title={signed === 0 ? t("ws.admin.titleNone") : t("ws.admin.title", { count: signed })}
          meta={
            <>
              {signed === 0 ? null : space.signed_new === 0 ? t("ws.admin.weekNone") : t("ws.admin.week", { count: space.signed_new })}{" "}
              {waiting > 0 ? (
                <a
                  href="#todo"
                  className="rounded-sm font-medium text-primary underline underline-offset-4 outline-none hover:no-underline focus-visible:ring-2 focus-visible:ring-ring max-md:inline-block max-md:py-2"
                >
                  {t("ws.admin.waiting", { count: waiting })}
                </a>
              ) : null}
            </>
          }
        />
        {space.stuck ? (
          <div className="mt-6">
            <Notice tone="bad" title={t("ws.admin.stuck.title", { count: space.stuck.videos })}>
              {t("ws.admin.stuck.body", { ago: formatRelative(space.stuck.since, locale) })}
            </Notice>
          </div>
        ) : null}
        {signed === 0 ? (
          <div className="mt-8">
            <EmptyBox title={t("ws.admin.emptyTitle")}>{t("ws.admin.empty")}</EmptyBox>
          </div>
        ) : (
          <OwnerPath path={space.path} shown={shown} among={space.among} locale={locale} t={t} />
        )}
        <OwnerTodo reports={space.reports} left={space.left_empty} />
        <div className="@min-[960px]:hidden">
          <OwnerMoney money={space.money} path={space.path} shown={shown} among={space.among} id="money" locale={locale} t={t} apart />
        </div>
        {signed === 0 ? null : (
          <>
            <OwnerPeople people={space.people} count={signed} locale={locale} t={t} />
            <OwnerVideos videos={space.videos} locale={locale} t={t} />
          </>
        )}
      </Page>
    </>
  );
}
