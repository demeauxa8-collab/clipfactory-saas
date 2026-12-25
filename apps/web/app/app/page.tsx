import { LaunchForm } from "@/components/workspace/launch-form";
import { Page } from "@/components/workspace/page";
import { Pages, pageNumber } from "@/components/workspace/pages";
import { PageTitle } from "@/components/workspace/parts";
import { RefreshWhile } from "@/components/workspace/refresh-while";
import { PageHeader } from "@/components/workspace/shell";
import { UpgradeWall } from "@/components/workspace/upgrade-wall";
import { VideoList } from "@/components/workspace/video-list";
import { getI18n } from "@/lib/i18n/server";
import type { Translator } from "@/lib/i18n/translate";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount, type Account } from "@/lib/workspace/account";
import { knownRefusal } from "@/lib/workspace/admission";
import { decisionOf, isOpen } from "@/lib/workspace/clip";
import { listCampaigns, listVideos, VIDEOS_PER_PAGE } from "@/lib/workspace/queries";

type Props = { searchParams: Promise<{ page?: string }> };

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("ws.home.title") };
}

/** Paste a link, find every video again: the first page of the app, for everyone. */
export default async function HomePage({ searchParams }: Props) {
  const page = pageNumber((await searchParams).page);
  const [{ t }, account, { videos, total }, campaigns] = await Promise.all([
    getI18n(),
    requireAccount(),
    listVideos(null, page),
    listCampaigns(),
  ]);
  const running = videos.some((video) => RUNNING_STATUSES.has(video.status));
  const refused = knownRefusal(account.admission) !== null;
  // One strong button: choose first, then what comes after.
  const clips = videos.flatMap((video) => video.clips);
  const choosing = clips.some((clip) => isOpen(decisionOf(clip)));
  const form = (
    <LaunchForm
      campaigns={campaigns.filter((campaign) => campaign.origin === "owner").map(({ id, name }) => ({ id, name }))}
      admission={account.admission}
      plan={account.starter}
      lastLook={videos[0]?.look}
      running={running}
      quiet={choosing}
    />
  );

  return (
    <>
      <PageHeader crumbs={[{ label: t("ws.home.title") }]} />
      <Page>
        {total === 0 && page === 1 ? (
          <FirstVideo account={account} form={form} t={t} />
        ) : (
          <>
            <RefreshWhile moving={running} />
            {/* What stops a launch is said above, with its button: no form that would only refuse. */}
            {refused || page > 1 ? null : (
              <div className="mb-10 rounded-lg border border-border bg-surface p-5 max-md:mb-8 max-md:p-4">{form}</div>
            )}
            <PageTitle title={t("ws.home.title")} />
            <div className="mt-4">
              <VideoList videos={videos} maxVideoMinutes={account.maxVideoMinutes} />
            </div>
            {account.downloadsLocked && account.starter && clips.length > 0 ? (
              <UpgradeWall plan={account.starter} clips={clips.length} quiet={choosing} />
            ) : null}
            <Pages
              label={t("ws.home.title")}
              href={(target) => (target === 1 ? "/app" : `/app?page=${target}`)}
              page={page}
              perPage={VIDEOS_PER_PAGE}
              total={total}
              t={t}
            />
          </>
        )}
      </Page>
    </>
  );
}

const STEPS = ["read", "edit", "choose"] as const;

/** Nothing sent yet: the field is the page, and what follows is told before it is asked for. */
function FirstVideo({ account, form, t }: { account: Account; form: React.ReactNode; t: Translator }) {
  const trial = account.admission.trial;
  return (
    <div className="mx-auto max-w-[760px] pt-10 max-md:pt-2">
      <h1 className="text-[32px] leading-[1.1] font-semibold tracking-[-0.025em] text-balance max-md:text-[28px]">
        {t("ws.home.first.title")}
      </h1>
      <p className="mt-3 max-w-[60ch] text-[16px] leading-relaxed text-pretty text-muted-foreground">
        {trial && !trial.used
          ? t("ws.home.first.trial", { minutes: trial.maxVideoMinutes })
          : t("ws.home.first.plain")}
      </p>
      <div className="mt-6 rounded-lg border border-border bg-surface p-5 max-md:p-4">{form}</div>
      <h2 className="mt-10 text-[15px] font-semibold">{t("ws.home.first.next")}</h2>
      <ol className="mt-3 grid grid-cols-3 gap-6 max-md:grid-cols-1 max-md:gap-4">
        {STEPS.map((step) => (
          <li key={step} className="border-t border-border pt-3">
            <p className="text-[14px] leading-snug font-medium">{t(`ws.home.first.steps.${step}.title`)}</p>
            <p className="mt-1 text-[14px] leading-relaxed text-muted-foreground">
              {t(`ws.home.first.steps.${step}.body`)}
            </p>
          </li>
        ))}
      </ol>
    </div>
  );
}
