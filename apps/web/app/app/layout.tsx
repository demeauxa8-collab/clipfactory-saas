import type { Viewport } from "next";
import localFont from "next/font/local";
import { WorkspaceShell } from "@/components/workspace/shell";
import { ThemeRoot } from "@/components/workspace/theme-root";
import { I18nProvider } from "@/lib/i18n/client";
import { getI18n } from "@/lib/i18n/server";
import { RUNNING_STATUSES } from "@/lib/job-status";
import { requireAccount } from "@/lib/workspace/account";
import { listCampaigns } from "@/lib/workspace/queries";
import { BROWSER_BAR } from "@/lib/workspace/theme";
import { getTheme } from "@/lib/workspace/theme-server";

// Schibsted Grotesk (OFL), Latin subset, served by us: no request to a font host.
const workspaceFont = localFont({
  src: "./fonts/schibsted-grotesk-latin-wght-normal.woff2",
  weight: "400 900",
  display: "swap",
});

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

  return (
    <I18nProvider locale={locale}>
      {/* On :root, because dialogs are rendered at the end of <body>. */}
      <style>{`:root{--font-workspace:${workspaceFont.style.fontFamily}}`}</style>
      <ThemeRoot initial={theme} owner={account.key} lang={locale}>
        <WorkspaceShell
          account={{
            email: account.email,
            balance: account.balance,
            state: account.state,
            planName: account.planName,
          }}
          campaigns={campaigns.map((campaign) => ({
            id: campaign.id,
            name: campaign.name,
            running: (campaign.jobs ?? []).some((job) => RUNNING_STATUSES.has(job.status)),
          }))}
        >
          {children}
        </WorkspaceShell>
      </ThemeRoot>
    </I18nProvider>
  );
}
