"use client";

// Structure of components/workspace/shell.tsx (rail, drawer, top bar); what changes is
// what it asks: the to-do list first, one place to launch, and a count that means "your turn".
import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { usePathname } from "next/navigation";
import { ChevronRightIcon, InboxIcon, LayoutListIcon, LogOutIcon, PanelLeftIcon, PlusIcon } from "lucide-react";
import { ProductMark } from "@/components/product/product-primitives";
import { Button } from "@/components/workspace/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/workspace/ui/dialog";
import { cn } from "@/lib/utils";
import { useAgency } from "./context";
import { campaignLabel, copy, number } from "./copy";
import { LaunchDialog } from "./launch-dialog";
import { SendPanel } from "./send-panel";
import { StatusBar, useStatus, type Undo } from "./status-bar";
import { todoOf, type Task } from "./todo";
import type { Video } from "./types";

type ShellState = {
  toggle: () => void;
  openMenu: () => void;
  /** Opens the launch dialog, on a campaign or on a stuck video when given. */
  openLaunch: (context?: { campaignId?: string; blocked?: Video }) => void;
  /** A reminder, or corrected clips to give back. */
  openSend: (task: Sending) => void;
  setFocus: (focus: boolean) => void;
  /** Says what just happened, with a way back when there is one. */
  say: (text: string, undo?: Undo) => void;
};
type Sending = Pick<Extract<Task, { kind: "silent" | "changes" }>, "kind" | "campaign" | "clips">;
const ShellContext = React.createContext<ShellState | null>(null);

export function useShell() {
  const shell = React.useContext(ShellContext);
  if (!shell) throw new Error("useShell must be used inside AgencyShell");
  return shell;
}

/** `themeMenu` is the workspace's own entry, passed in because the lab has no account to save it to. */
export function AgencyShell({ themeMenu, children }: { themeMenu?: React.ReactNode; children: React.ReactNode }) {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = React.useState(false);
  const [focus, setFocus] = React.useState(false);
  const [menuOpen, setMenuOpen] = React.useState(false);
  const [launch, setLaunch] = React.useState<{ campaignId?: string; blocked?: Video } | null>(null);
  const [sending, setSending] = React.useState<Sending | null>(null);
  const agency = useAgency();
  const { status, say, clear, moved } = useStatus();
  const { remember, giveBack } = useReturnFocus();
  const shell = React.useMemo<ShellState>(
    () => ({
      toggle: () => setCollapsed((value) => !value),
      openMenu: () => {
        remember();
        setMenuOpen(true);
      },
      openLaunch: (context) => {
        remember();
        setMenuOpen(false);
        setLaunch(context ?? {});
      },
      openSend: (task) => {
        remember();
        setSending(task);
      },
      setFocus: (value) => {
        setFocus(value);
        if (value) clear();
      },
      say,
    }),
    [say, clear, remember],
  );
  React.useEffect(() => {
    setMenuOpen(false);
    moved();
  }, [pathname, moved]);

  const sent = ({ kind, campaign, clips }: Sending) => {
    const ids = clips.map((clip) => clip.id);
    setSending(null);
    if (kind === "silent")
      say(copy.send.nudged(campaign), { label: copy.send.notSent, run: agency.nudged(campaign.id) });
    else {
      agency.settle(ids);
      say(copy.campaign.returned(campaign, ids.length, agency.channel), {
        label: copy.send.notSent,
        run: () => agency.unsettle(ids),
      });
    }
  };

  return (
    <ShellContext.Provider value={shell}>
      <div className="flex min-h-dvh w-full">
        <aside
          className={cn(
            "sticky top-0 h-dvh w-60 shrink-0 border-r border-border bg-rail text-foreground max-md:hidden",
            (collapsed || focus) && "md:hidden",
          )}
        >
          <Nav themeMenu={themeMenu} />
        </aside>
        <Dialog open={menuOpen} onOpenChange={setMenuOpen}>
          <DialogContent
            variant="drawer"
            className="bg-rail text-foreground md:hidden"
            closeLabel={copy.nav.close}
            aria-describedby={undefined}
            onCloseAutoFocus={giveBack}
          >
            <DialogTitle className="sr-only">{copy.nav.label}</DialogTitle>
            <Nav themeMenu={themeMenu} />
          </DialogContent>
        </Dialog>
        <div className="flex min-w-0 flex-1 flex-col">{children}</div>
        <LaunchDialog context={launch} onClose={() => setLaunch(null)} onCloseAutoFocus={giveBack} />
        <Dialog open={sending !== null} onOpenChange={(open) => (open ? null : setSending(null))}>
          <DialogContent closeLabel={copy.nav.close} aria-describedby={undefined} onCloseAutoFocus={giveBack}>
            {sending ? (
              <>
                <DialogTitle className="pr-8">
                  {sending.kind === "silent"
                    ? copy.send.nudge(sending.campaign)
                    : copy.send.fixed(sending.campaign, sending.clips.length)}
                </DialogTitle>
                <div className="mt-4">
                  <SendPanel
                    campaign={sending.campaign}
                    clips={sending.clips}
                    tone={sending.kind === "silent" ? "again" : "fixed"}
                    autoFocus
                    onSent={() => sent(sending)}
                  />
                </div>
              </>
            ) : null}
          </DialogContent>
        </Dialog>
        <StatusBar status={status} onDone={clear} />
      </div>
    </ShellContext.Provider>
  );
}

export const navItem =
  "flex h-8 w-full items-center gap-2 rounded-md px-2 text-left text-[14px] outline-none transition-colors duration-150 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring aria-[current=page]:bg-muted aria-[current=page]:font-medium max-md:h-11";

function Nav({ themeMenu }: { themeMenu?: React.ReactNode }) {
  const agency = useAgency();
  const shell = useShell();
  const pathname = usePathname();
  const count = agency.status === "ready" ? todoOf(agency).length : 0;
  const current = (href: string) => (pathname === href ? "page" : undefined);

  return (
    <nav aria-label={copy.nav.label} className="flex h-full flex-col">
      <div className="flex h-12 shrink-0 items-center px-3 max-md:h-14">
        <Link
          href={agency.base as Route}
          className="flex h-8 items-center gap-2 rounded-md px-2 text-[15px] font-semibold tracking-[-0.01em] outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <ProductMark />
          ClipFactory
        </Link>
      </div>

      <div className="flex flex-col gap-0.5 px-3">
        <Link href={agency.base as Route} className={navItem} aria-current={current(agency.base)}>
          <InboxIcon aria-hidden="true" className="size-4 text-muted-foreground" />
          <span className="flex-1">{copy.nav.todo}</span>
          {count > 0 ? (
            <span className="text-[13px] font-medium tabular-nums">
              <span aria-hidden="true">{count}</span>
              <span className="sr-only">{copy.nav.waiting(count)}</span>
            </span>
          ) : null}
        </Link>
        <Link
          href={`${agency.base}/campaigns` as Route}
          className={navItem}
          aria-current={current(`${agency.base}/campaigns`)}
        >
          <LayoutListIcon aria-hidden="true" className="size-4 text-muted-foreground" />
          {copy.nav.campaigns}
        </Link>
        <button type="button" className={navItem} onClick={() => shell.openLaunch()}>
          <PlusIcon aria-hidden="true" className="size-4 text-muted-foreground" />
          {copy.nav.launch}
        </button>
      </div>

      <ul aria-label={copy.nav.campaigns} className="mt-5 min-h-0 flex-1 space-y-0.5 overflow-y-auto px-3 pb-3">
        {agency.campaigns.map((campaign) => {
          const href = `${agency.base}/campaigns/${campaign.id}`;
          return (
            <li key={campaign.id}>
              <Link
                href={href as Route}
                title={campaignLabel(campaign)}
                className={navItem}
                aria-current={current(href)}
              >
                <span className="min-w-0 flex-1 truncate text-muted-foreground in-aria-[current=page]:text-foreground">
                  {campaign.client}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>

      <div className="border-t border-border p-3">
        <div className="flex h-8 items-center justify-between px-2 text-[14px]">
          <span className="font-medium">Plan {agency.plan}</span>
          <span className="text-[13px] text-muted-foreground tabular-nums">{number(agency.credits)} crédits</span>
        </div>
        {themeMenu}
        <div className="mt-0.5 flex items-center gap-1 pl-2">
          <span className="min-w-0 flex-1 truncate text-[13px] text-muted-foreground">{agency.name}</span>
          <Button type="button" variant="ghost" size="icon" aria-label={copy.nav.signOut} title={copy.nav.signOut}>
            <LogOutIcon aria-hidden="true" />
          </Button>
        </div>
      </div>
    </nav>
  );
}

/**
 * The line that opened a dialog is gone once its work is done, and the keyboard with
 * it: it goes on with the next step, the only filled button of the page.
 */
export function focusNext() {
  window.setTimeout(() => {
    if (document.activeElement === document.body) document.querySelector<HTMLElement>("[data-next]")?.focus();
  }, 60);
}

/**
 * A dialog gives the focus back to its trigger, and these have none: back to what
 * opened it, or on to the next step when that line has left with its work.
 */
export function useReturnFocus() {
  const opener = React.useRef<Element | null>(null);
  return React.useMemo(
    () => ({
      remember: () => {
        opener.current = document.activeElement;
      },
      giveBack: (event: Event) => {
        event.preventDefault();
        const from = opener.current;
        if (!(from instanceof HTMLElement) || from === document.body) return;
        if (from.isConnected) from.focus({ preventScroll: true });
        else focusNext();
      },
    }),
    [],
  );
}

/** The column of a page: the width and rhythm of components/workspace/page.tsx. */
export function AgencyMain({ narrow = false, children }: { narrow?: boolean; children: React.ReactNode }) {
  return (
    <main
      id="main-content"
      className={cn("mx-auto w-full px-8 pt-6 pb-24 max-md:px-4", narrow ? "max-w-[832px]" : "max-w-[1180px]")}
    >
      {children}
    </main>
  );
}

export type Crumb = { label: string; href?: string };

export function AgencyHeader({
  crumbs,
  center,
  children,
}: {
  crumbs: Crumb[];
  center?: React.ReactNode;
  children?: React.ReactNode;
}) {
  const shell = useShell();
  return (
    <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center gap-2 border-b border-border bg-surface px-3 max-md:h-14">
      <Button variant="ghost" size="icon" className="max-md:hidden" aria-label={copy.nav.toggle} onClick={shell.toggle}>
        <PanelLeftIcon aria-hidden="true" />
      </Button>
      <Button variant="ghost" size="icon" className="md:hidden" aria-label={copy.nav.open} onClick={shell.openMenu}>
        <PanelLeftIcon aria-hidden="true" />
      </Button>
      <nav aria-label={copy.nav.crumbs} className="min-w-0 flex-1 basis-0">
        <ol className="flex min-w-0 items-center gap-1.5 text-[13px] text-muted-foreground">
          {crumbs.map((crumb, index) => {
            const last = index === crumbs.length - 1;
            return (
              <li key={crumb.label} className={cn("flex min-w-0 items-center gap-1.5", !last && "shrink-0")}>
                {index > 0 ? <ChevronRightIcon aria-hidden="true" className="size-3.5 shrink-0" /> : null}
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
      {center}
      {children ? (
        <div className={cn("flex shrink-0 items-center justify-end gap-1.5", center && "md:flex-1 md:basis-0")}>
          {children}
        </div>
      ) : null}
    </header>
  );
}
