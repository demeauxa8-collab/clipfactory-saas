import type { Viewport } from "next";
import { WORKSPACE_FONT } from "@/app/app/fonts/workspace";
import { PageLanguage } from "@/components/site/page-language";
import { Awake } from "@/components/workspace/awake";
import { Here } from "@/components/workspace/here";
import { WorkspaceShell } from "@/components/workspace/shell";
import { ThemeRoot } from "@/components/workspace/theme-root";
import { I18nProvider } from "@/lib/i18n/client";
import { getI18n } from "@/lib/i18n/server";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount } from "@/lib/workspace/account";
import { EARLY_TAPS } from "@/lib/workspace/early-taps";
import { countYours } from "@/lib/workspace/prospect-queries";
import { listCampaigns, type CampaignSummary } from "@/lib/workspace/queries";
import { BROWSER_BAR } from "@/lib/workspace/theme";
import { getTheme } from "@/lib/workspace/theme-server";

export async function generateViewport(): Promise<Viewport> {
  const { theme } = await getTheme();
  return { themeColor: BROWSER_BAR[theme], width: "device-width", initialScale: 1 };
}

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const [account, campaigns, { locale }, theme] = await Promise.all([
    requireAccount(),
    // The page reads the same list and reports the failure; the menu must survive it.
    listCampaigns().catch(() => []),
    getI18n(),
    getTheme(),
  ]);

  // Somebody who makes videos has no client to win. The menu survives this one too: the page of these people says
  // what went wrong.
  const sells = account.prospects && account.trade.said !== "creator";
  const prospects = sells ? await countYours().catch(() => 0) : null;

  const isRunning = (campaign: CampaignSummary) =>
    (campaign.jobs ?? []).some((job) => RUNNING_STATUSES.has(job.status));
  const running = campaigns.some(isRunning);

  return (
    <I18nProvider locale={locale}>
      {/* Before React: a tap on a button that is drawn and does not answer yet is kept for it. */}
      <script dangerouslySetInnerHTML={{ __html: EARLY_TAPS }} />
      <Awake />
      {account.letters === null ? null : <Here running={running} language={locale} />}
      <PageLanguage locale={locale} />
      <style>{WORKSPACE_FONT}</style>
      <ThemeRoot initial={theme} owner={account.key} lang={locale}>
        <WorkspaceShell
          account={{
            email: account.email,
            balance: account.balance,
            state: account.state,
            planName: account.planName,
            running,
            prospects,
            admin: account.admin,
            trade: account.trade.said,
          }}
          // The others were made for one video each: they are in the list of videos.
          campaigns={campaigns
            .filter((campaign) => campaign.origin === "owner")
            .map((campaign) => ({ id: campaign.id, name: campaign.name, running: isRunning(campaign) }))}
        >
          {children}
        </WorkspaceShell>
      </ThemeRoot>
    </I18nProvider>
  );
}
