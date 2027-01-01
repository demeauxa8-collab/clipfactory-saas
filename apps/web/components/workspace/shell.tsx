"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { usePathname } from "next/navigation";
import {
  ChevronRightIcon,
  ClapperboardIcon,
  FlagIcon,
  GaugeIcon,
  LoaderCircleIcon,
  LogOutIcon,
  PanelLeftIcon,
  PlusIcon,
  SendIcon,
} from "lucide-react";
import { ProductMark } from "@/components/product/product-primitives";
import { ReportProblem } from "@/components/workspace/report-problem";
import { ThemeMenu } from "@/components/workspace/theme-menu";
import { TradeMenu } from "@/components/workspace/trade-choice";
import { Button } from "@/components/workspace/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/workspace/ui/dialog";
import { Input } from "@/components/workspace/ui/input";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";
import type { AccountState } from "@/lib/workspace/account";
import type { Trade } from "@/lib/workspace/trade";

export type NavCampaign = { id: string; name: string; running: boolean };
export type NavAccount = {
  email: string | null;
  balance: number | null;
  state: AccountState | null;
  planName: string | null;
  /** A video is being made, wherever it is filed. */
  running: boolean;
  /** How many people to win wait for the account. Null when it does not have that page. */
  prospects: number | null;
  /** What its owner said they do. */
  trade: Trade | null;
  /** Runs the service: has the page that says how it goes. */
  admin: boolean;
};

/** Above this many campaigns, reading the list is slower than typing. */
const FILTER_FROM = 9;

const ShellContext = React.createContext<{
  toggle: () => void;
  openMenu: () => void;
  setCampaignId: (id: string | null) => void;
} | null>(null);

function useShell() {
  const shell = React.useContext(ShellContext);
  if (!shell) throw new Error("PageHeader must be rendered inside WorkspaceShell");
  return shell;
}

export function WorkspaceShell({
  campaigns,
  account,
  children,
}: {
  campaigns: NavCampaign[];
  account: NavAccount;
  children: React.ReactNode;
}) {
  const { t } = useI18n();
  const pathname = usePathname();
  const [collapsed, setCollapsed] = React.useState(false);
  const [menuOpen, setMenuOpen] = React.useState(false);
  const [campaignId, setCampaignId] = React.useState<string | null>(null);
  const shell = React.useMemo(
    () => ({
      toggle: () => setCollapsed((value) => !value),
      openMenu: () => setMenuOpen(true),
      setCampaignId,
    }),
    [],
  );
  React.useEffect(() => setMenuOpen(false), [pathname]);
  const nav = <Nav campaigns={campaigns} account={account} campaignId={campaignId} />;

  return (
    <ShellContext.Provider value={shell}>
      <div className="flex min-h-dvh w-full">
        <aside
          className={cn(
            "sticky top-0 h-dvh w-60 shrink-0 border-r border-border bg-rail max-md:hidden",
            collapsed && "md:hidden",
          )}
        >
          {nav}
        </aside>
        <Dialog open={menuOpen} onOpenChange={setMenuOpen}>
          <DialogContent
            variant="drawer"
            className="bg-rail md:hidden"
            closeLabel={t("ws.shell.closeMenu")}
            aria-describedby={undefined}
          >
            <DialogTitle className="sr-only">{t("ws.shell.navLabel")}</DialogTitle>
            {nav}
          </DialogContent>
        </Dialog>
        <div className="flex min-w-0 flex-1 flex-col">{children}</div>
      </div>
    </ShellContext.Provider>
  );
}

const item =
  "flex h-8 items-center gap-2 rounded-md px-2 text-[14px] outline-none transition-colors duration-150 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring aria-[current=page]:bg-muted aria-[current=page]:font-medium max-md:h-11";

function Nav({
  campaigns,
  account,
  campaignId,
}: {
  campaigns: NavCampaign[];
  account: NavAccount;
  campaignId: string | null;
}) {
  const { locale, t } = useI18n();
  const pathname = usePathname();
  const [query, setQuery] = React.useState("");
  const needle = query.trim().toLocaleLowerCase(locale);
  const visible = needle
    ? campaigns.filter((campaign) => campaign.name.toLocaleLowerCase(locale).includes(needle))
    : campaigns;
  // The only video of a trial counts as used from its launch: not a reason to sell yet.
  const planKey =
    account.state === "trial_used" && account.running
      ? "trial_running"
      : (account.state ?? "unread");
  const needsPlan = planKey === "trial_used" || planKey === "none" || planKey === "past_due";

  return (
    <nav aria-label={t("ws.shell.navLabel")} className="flex h-full flex-col">
      <div className="flex h-12 shrink-0 items-center px-3 max-md:h-14">
        <Link
          href="/app"
          aria-label={t("chrome.homeLabel")}
          className="flex h-8 items-center gap-2 rounded-md px-2 text-[15px] font-semibold tracking-[-0.01em] outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <ProductMark />
          ClipFactory
        </Link>
      </div>

      <div className="flex flex-col gap-0.5 px-3">
        <Link href="/app" className={item} aria-current={pathname === "/app" ? "page" : undefined}>
          <ClapperboardIcon aria-hidden="true" className="size-4 text-muted-foreground" />
          {t("ws.home.title")}
        </Link>
        {account.prospects === null ? null : (
          <Link
            href={"/app/prospects" as Route}
            className={item}
            aria-current={pathname.startsWith("/app/prospects") ? "page" : undefined}
          >
            <SendIcon aria-hidden="true" className="size-4 text-muted-foreground" />
            <span className="min-w-0 flex-1 truncate">{t("ws.prospects.title")}</span>
            {account.prospects > 0 ? (
              <>
                <span aria-hidden="true" className="text-[13px] font-medium text-primary tabular-nums">
                  {account.prospects}
                </span>
                <span className="sr-only">{t("ws.prospects.yours", { count: account.prospects })}</span>
              </>
            ) : null}
          </Link>
        )}
        {account.admin ? (
          <Link href={"/app/admin" as Route} className={item} aria-current={pathname === "/app/admin" ? "page" : undefined}>
            <GaugeIcon aria-hidden="true" className="size-4 text-muted-foreground" />
            {t("ws.admin.nav")}
          </Link>
        ) : null}
      </div>

      <div className="mt-4 flex min-h-0 flex-1 flex-col">
        <p className="px-5 pb-1 text-[12px] font-medium text-muted-foreground" id="nav-campaigns">
          {t("ws.shell.campaigns")}
        </p>
        {campaigns.length >= FILTER_FROM ? (
          <div className="px-3 pb-2">
            <Input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              aria-label={t("ws.shell.filter")}
              placeholder={t("ws.shell.filter")}
              className="h-8 px-2 text-[13px]"
            />
          </div>
        ) : null}
        <ul aria-labelledby="nav-campaigns" className="flex-1 space-y-0.5 overflow-y-auto px-3 pb-3">
          {needle ? null : (
            <li>
              <Link
                href="/app/campaigns/new"
                className={cn(item, "text-muted-foreground")}
                aria-current={pathname === "/app/campaigns/new" ? "page" : undefined}
              >
                <PlusIcon aria-hidden="true" className="size-4" />
                {t("ws.shell.newCampaign")}
              </Link>
            </li>
          )}
          {visible.map((campaign) => {
            const href = `/app/campaigns/${campaign.id}`;
            const current = pathname === href || campaign.id === campaignId;
            return (
              <li key={campaign.id}>
                <Link
                  href={href as Route}
                  title={campaign.name}
                  className={item}
                  aria-current={current ? "page" : undefined}
                >
                  <span className="min-w-0 flex-1 truncate">{campaign.name}</span>
                  {campaign.running ? (
                    <LoaderCircleIcon
                      role="img"
                      aria-label={t("ws.shell.running")}
                      className="size-3.5 shrink-0 animate-spin text-primary motion-reduce:animate-none"
                    />
                  ) : null}
                </Link>
              </li>
            );
          })}
          {needle && visible.length === 0 ? (
            <li className="px-2 py-3 text-[13px] text-muted-foreground">
              <p className="[overflow-wrap:anywhere]">{t("ws.shell.filterEmpty", { query })}</p>
              <Button variant="link" size="sm" onClick={() => setQuery("")}>
                {t("ws.shell.filterClear")}
              </Button>
            </li>
          ) : null}
        </ul>
      </div>

      <div className="border-t border-border p-3">
        <Link
          href="/app/billing"
          className={cn(item, "h-auto min-h-8 flex-wrap justify-between gap-x-2 gap-y-0 py-1.5")}
          aria-current={pathname === "/app/billing" ? "page" : undefined}
        >
          <span className="font-medium">
            {t(`ws.shell.plan.${planKey}`, { plan: account.planName ?? "" })}
          </span>
          {account.balance !== null ? (
            <span className="text-[13px] font-normal text-muted-foreground">
              {t("ws.shell.left", { count: account.balance })}
            </span>
          ) : null}
          {needsPlan ? (
            <span className="w-full text-[13px] font-medium text-primary underline underline-offset-4">
              {t(planKey === "past_due" ? "ws.notice.past_due.action" : "ws.shell.seePlans")}
            </span>
          ) : null}
        </Link>
        <ThemeMenu className={cn(item, "mt-0.5 w-full")} />
        <TradeMenu key={account.trade} said={account.trade} className={cn(item, "mt-0.5 w-full")} />
        <ReportProblem>
          <button type="button" className={cn(item, "mt-0.5 w-full")}>
            <FlagIcon aria-hidden="true" className="size-4 text-muted-foreground" />
            {t("ws.report.open")}
          </button>
        </ReportProblem>
        <form action="/auth/signout" method="post" className="mt-0.5 flex items-center gap-1 pl-2">
          <span className="min-w-0 flex-1 truncate text-[13px] text-muted-foreground" title={account.email ?? undefined}>
            {account.email}
          </span>
          <Button type="submit" variant="ghost" size="icon" aria-label={t("chrome.signOut")} title={t("chrome.signOut")}>
            <LogOutIcon aria-hidden="true" />
          </Button>
        </form>
      </div>
    </nav>
  );
}

const SHORT_CRUMB = 24;

export type Crumb = { label: string; href?: string };

/** Top bar of a page: menu, where we are, and what this page adds on the right. */
export function PageHeader({
  crumbs,
  campaignId = null,
  children,
}: {
  crumbs: Crumb[];
  /** Highlights the campaign in the sidebar on pages that live under it. */
  campaignId?: string | null;
  children?: React.ReactNode;
}) {
  const { t } = useI18n();
  const shell = useShell();
  React.useEffect(() => {
    shell.setCampaignId(campaignId);
    return () => shell.setCampaignId(null);
  }, [shell, campaignId]);

  return (
    <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center gap-2 border-b border-border bg-surface px-3 max-md:h-14">
      <Button variant="ghost" size="icon" className="max-md:hidden" aria-label={t("ws.shell.toggleSidebar")} onClick={shell.toggle}>
        <PanelLeftIcon aria-hidden="true" />
      </Button>
      <Button variant="ghost" size="icon" className="md:hidden" aria-label={t("ws.shell.openMenu")} onClick={shell.openMenu}>
        <PanelLeftIcon aria-hidden="true" />
      </Button>
      <nav aria-label={t("ws.shell.crumbs")} className="min-w-0 flex-1">
        <ol className="flex min-w-0 items-center gap-1.5 text-[13px] text-muted-foreground">
          {crumbs.map((crumb, index) => {
            const last = index === crumbs.length - 1;
            return (
              <li
                key={`${index}-${crumb.label}`}
                className={cn(
                  "flex items-center gap-1.5",
                  // On a phone: the parent (the way back) and the page.
                  index < crumbs.length - 2 && "max-md:hidden",
                  // The long names give way first: a short one is cut only when nothing else is left to cut.
                  "min-w-0",
                  crumb.label.length > SHORT_CRUMB ? "shrink-99999" : "shrink",
                )}
              >
                {index > 0 ? (
                  <ChevronRightIcon
                    aria-hidden="true"
                    className={cn("size-3.5 shrink-0", index === crumbs.length - 2 && "max-md:hidden")}
                  />
                ) : null}
                {crumb.href && !last ? (
                  <Link
                    href={crumb.href as Route}
                    className="truncate rounded-sm outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring max-md:py-3"
                  >
                    {crumb.label}
                  </Link>
                ) : (
                  <span aria-current={last ? "page" : undefined} className="truncate font-medium text-foreground">
                    {crumb.label}
                  </span>
                )}
              </li>
            );
          })}
        </ol>
      </nav>
      {children ? <div className="flex shrink-0 items-center gap-1.5">{children}</div> : null}
    </header>
  );
}
