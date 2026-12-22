"use client";

import * as React from "react";
import {
  CheckIcon,
  CircleCheckIcon,
  CircleDashedIcon,
  DownloadIcon,
  ExternalLinkIcon,
  LoaderCircleIcon,
  MessageSquareIcon,
  PlayIcon,
  PlusIcon,
  SendIcon,
  XIcon,
  type LucideIcon,
} from "lucide-react";
import { EmptyBox, PageTitle } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/workspace/ui/table";
import { formatClock } from "@/lib/i18n/format";
import { cn } from "@/lib/utils";
import { ClipDialog, SaveOne } from "./clip-dialog";
import { ClipFrame } from "./clip-frame";
import { useAgency } from "./context";
import { campaignLabel, copy, isRefusal, isReturned, momentIn, watchTime } from "./copy";
import { AgencyHeader, AgencyMain, focusNext, useShell } from "./shell";
import { movingOf, stepsOf, type Moving, type Task } from "./todo";
import { movingWords, TodoRow } from "./todo-row";
import type { Clip, ClipState } from "./types";

const t = copy.campaign;
const PAGE_SIZE = 20;
/** What the table tells apart: a clip handed back corrected is not a file taken away. */
type Shown = ClipState | "returned";
const shownState = (clip: Clip): Shown => (isReturned(clip) ? "returned" : clip.state);
const STATES: Record<Shown, LucideIcon> = {
  new: CircleDashedIcon,
  kept: CheckIcon,
  sent: SendIcon,
  changes: MessageSquareIcon,
  approved: CircleCheckIcon,
  returned: SendIcon,
  delivered: DownloadIcon,
  discarded: XIcon,
};
const FILTERS = Object.keys(STATES) as Shown[];

export function CampaignPage({ campaignId }: { campaignId: string }) {
  const agency = useAgency();
  const shell = useShell();
  const campaign = agency.campaigns.find((entry) => entry.id === campaignId);
  if (!campaign) return null;

  const own = agency.clips.filter((clip) => clip.campaignId === campaignId);
  const steps = stepsOf(campaign, agency);
  const moving = movingOf(agency).filter((entry) => entry.campaign.id === campaignId);
  const changes = steps.find((step) => step.kind === "changes");
  const others = steps.filter((step) => step !== changes);
  // Nothing to say about this campaign yet: the only step is a first video.
  const blank = own.length === 0 && steps.length === 0 && moving.length === 0;

  return (
    <>
      <AgencyHeader
        crumbs={[{ label: copy.nav.campaigns, href: `${agency.base}/campaigns` }, { label: campaign.client }]}
      />
      <AgencyMain>
        <PageTitle
          title={campaignLabel(campaign)}
          meta={t.contact(campaign)}
          actions={
            <Button variant={blank ? "default" : "outline"} onClick={() => shell.openLaunch({ campaignId })}>
              <PlusIcon aria-hidden="true" />
              {t.launch}
            </Button>
          }
        />

        <div className="mt-6 space-y-4">
          {changes?.kind === "changes" ? <Changes task={changes} /> : null}
          {others.length ? (
            <ul className="overflow-hidden rounded-md border border-border bg-surface">
              {others.map((task, index) => (
                <TodoRow key={task.id} task={task} inCampaign lead={index === 0 && !changes} />
              ))}
            </ul>
          ) : null}
          {moving.map((entry) => (
            <MovingLine key={entry.id} entry={entry} />
          ))}
          {!blank && !steps.length && !moving.length ? (
            <p className="flex items-center gap-2 text-[14px] text-muted-foreground">
              <CircleCheckIcon aria-hidden="true" className="size-4" />
              {t.quiet}
            </p>
          ) : null}
        </div>

        <section aria-labelledby="clips" className="mt-10">
          <h2 id="clips" className="sr-only">
            {t.clips}
          </h2>
          {own.length ? (
            <ClipTable clips={own} />
          ) : blank ? (
            <EmptyBox title={t.none.title}>{t.none.body}</EmptyBox>
          ) : null}
        </section>
      </AgencyMain>
    </>
  );
}

const link =
  "inline-flex items-center gap-1.5 underline underline-offset-4 outline-none after:absolute after:rounded-sm hover:no-underline focus-visible:after:ring-2 focus-visible:after:ring-ring max-md:py-1";

/**
 * What the client said, next to the clip it is about. One button for the lot, and
 * it changes with the work: fetch the clips, then give them back corrected.
 */
function Changes({ task }: { task: Extract<Task, { kind: "changes" }> }) {
  const agency = useAgency();
  const shell = useShell();
  const [openedId, setOpened] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const { campaign, clips } = task;
  const opened = clips.find((clip) => clip.id === openedId) ?? null;
  const said = (clip: Clip) => clip.note?.text ?? "";
  const fix = clips.filter((clip) => !isRefusal(said(clip)));
  const missing = fix.filter((clip) => !clip.fetched);
  const savedAt = React.useRef(0);

  const save = async (list: Clip[]) => {
    const ids = list.map((clip) => clip.id);
    setBusy(true);
    await agency.save(ids);
    setBusy(false);
    savedAt.current = Date.now();
    agency.markFetched(ids);
    // The download button has left with its work: the keyboard goes on to the next step.
    focusNext();
  };
  const giveBack = (list: Clip[]) => {
    // The button has just taken the place of the download: a double click stops there.
    if (Date.now() - savedAt.current < 700) return;
    setOpened(null);
    shell.openSend({ kind: "changes", campaign, clips: list });
  };

  return (
    <section aria-labelledby="changes" className="overflow-hidden rounded-md border border-border bg-surface">
      <div className="flex items-center gap-x-6 gap-y-4 border-b border-border px-5 py-4 max-md:flex-wrap max-md:px-4">
        <div className="min-w-0 flex-1 max-md:basis-full">
          <h2 id="changes" className="text-[20px] leading-snug font-semibold tracking-[-0.015em]">
            {copy.todo.changes.title(campaign, clips)}
          </h2>
          {fix.length ? (
            <p className="mt-0.5 text-[13px] leading-relaxed text-muted-foreground">
              {t.how(campaign, fix.length, missing.length === 0)}
            </p>
          ) : null}
        </div>
        {missing.length ? (
          <Button
            data-next
            size="lg"
            className="max-md:w-full"
            aria-busy={busy || undefined}
            onClick={() => (busy ? undefined : void save(missing))}
          >
            {busy ? (
              <LoaderCircleIcon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : (
              <DownloadIcon aria-hidden="true" />
            )}
            {busy ? copy.todo.deliver.busy : t.downloadAll(missing.length)}
          </Button>
        ) : fix.length ? (
          <div className="flex items-center gap-2 max-md:w-full max-md:flex-col-reverse max-md:items-stretch">
            <Button variant="ghost" onClick={() => (busy ? undefined : void save(fix))}>
              {t.downloadAgain}
            </Button>
            <Button data-next size="lg" onClick={() => giveBack(fix)}>
              {t.giveBack}
            </Button>
          </div>
        ) : null}
      </div>
      <ul>
        {clips.map((clip, index) => {
          const refused = isRefusal(said(clip));
          const moment = momentIn(said(clip));
          return (
            <li
              key={clip.id}
              className="flex items-center gap-5 border-b border-border px-5 py-4 last:border-0 max-md:flex-wrap max-md:gap-4 max-md:px-4"
            >
              <div className="relative flex min-w-0 flex-1 items-center gap-5 max-md:basis-full max-md:gap-4">
                <ClipFrame clip={clip} className="w-18 shrink-0" />
                <div className="min-w-0">
                  <p className="text-[16px] leading-relaxed [overflow-wrap:anywhere]">
                    {refused ? clip.title : <>«&nbsp;{said(clip)}&nbsp;»</>}
                  </p>
                  <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">
                    {refused ? t.refused(campaign) : `${t.said(campaign, clip.note?.when ?? "")} · ${clip.title}`}
                  </p>
                  <div className="mt-1 flex flex-wrap gap-x-5 gap-y-1 text-[13px] font-medium">
                    {/* The whole line opens the clip, at the second the client talks about. */}
                    <button type="button" onClick={() => setOpened(clip.id)} className={cn(link, "after:inset-0")}>
                      <PlayIcon aria-hidden="true" className="size-3 fill-current" />
                      {t.watch(moment === null ? null : formatClock(moment))}
                    </button>
                    {clip.source && !refused ? (
                      <a
                        href={clip.source}
                        target="_blank"
                        rel="noreferrer"
                        className={cn(link, "relative z-1 after:-inset-2")}
                      >
                        <ExternalLinkIcon aria-hidden="true" className="size-3" />
                        {t.source(formatClock(clip.at))}
                      </a>
                    ) : null}
                  </div>
                </div>
              </div>
              {refused ? (
                <Button
                  variant={fix.length || index ? "outline" : "default"}
                  className="max-md:w-full"
                  onClick={() => {
                    agency.withdraw(clip.id);
                    shell.say(t.withdrawn(campaign), { run: () => agency.unsettle([clip.id]) });
                  }}
                >
                  <XIcon aria-hidden="true" />
                  {t.withdraw}
                </Button>
              ) : null}
            </li>
          );
        })}
      </ul>
      <ClipDialog
        clip={opened}
        // Two seconds early: the ear needs the words before the mistake.
        from={opened ? Math.max(0, (momentIn(said(opened)) ?? 0) - 2) : 0}
        onClose={() => setOpened(null)}
        action={
          opened && !isRefusal(said(opened)) ? (
            <div className="flex flex-wrap gap-2">
              <SaveOne clip={opened} />
              {opened.fetched || missing.length === 0 ? (
                <Button variant="outline" onClick={() => giveBack([opened])}>
                  {t.giveBack}
                </Button>
              ) : null}
            </div>
          ) : undefined
        }
      />
    </section>
  );
}

function MovingLine({ entry }: { entry: Moving }) {
  const agency = useAgency();
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[14px] text-muted-foreground">
      <p>{movingWords(entry)}.</p>
      {entry.kind === "asked" ? (
        <Button variant="outline" onClick={() => agency.unblock(entry.video.id)}>
          {copy.launch.retry}
        </Button>
      ) : null}
    </div>
  );
}

function ClipTable({ clips }: { clips: Clip[] }) {
  const [filter, setFilter] = React.useState<Shown | "all">("all");
  const [shown, setShown] = React.useState(PAGE_SIZE);
  const [opened, setOpened] = React.useState<Clip | null>(null);
  const count = (value: Shown | "all") =>
    value === "all" ? clips.length : clips.filter((clip) => shownState(clip) === value).length;
  // Only the steps this campaign has reached: an empty tab is a question for nothing.
  const reached = FILTERS.filter((value) => count(value) > 0);
  const current = filter !== "all" && !reached.includes(filter) ? "all" : filter;
  const list = clips.filter((clip) => current === "all" || shownState(clip) === current);

  return (
    <>
      {reached.length > 1 ? (
        <div
          role="group"
          aria-label={t.columns.state}
          className="mb-3 flex gap-1 overflow-x-auto max-md:-mx-4 max-md:px-4"
        >
          {(["all", ...reached] as const).map((value) => (
            <button
              key={value}
              type="button"
              aria-pressed={current === value}
              onClick={() => {
                setFilter(value);
                setShown(PAGE_SIZE);
              }}
              className="flex h-8 shrink-0 items-center gap-1.5 rounded-md px-3 text-[14px] text-muted-foreground outline-none transition-colors duration-150 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset aria-pressed:bg-muted aria-pressed:font-medium aria-pressed:text-foreground max-md:h-11"
            >
              {t.filters[value]}
              <span className="text-[13px] tabular-nums">{count(value)}</span>
            </button>
          ))}
        </div>
      ) : null}
      <Table>
        <TableHeader className="max-md:hidden">
          <TableRow>
            <TableHead>{t.columns.clip}</TableHead>
            <TableHead className="w-48 max-md:hidden">{t.columns.state}</TableHead>
            <TableHead className="w-72 max-lg:hidden">{t.columns.video}</TableHead>
            <TableHead className="w-20 text-right max-md:hidden">{t.columns.length}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {list.slice(0, shown).map((clip) => (
            <TableRow key={clip.id} className="relative">
              <TableCell>
                <span className="flex items-center gap-3">
                  <ClipFrame clip={clip} className="w-9 shrink-0" />
                  <span className="min-w-0">
                    <button
                      type="button"
                      onClick={() => setOpened(clip)}
                      className="line-clamp-2 text-left text-[14px] leading-snug font-medium outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset"
                    >
                      {clip.title}
                    </button>
                    <State clip={clip} className="mt-1 md:hidden" />
                  </span>
                </span>
              </TableCell>
              <TableCell className="max-md:hidden">
                <State clip={clip} />
              </TableCell>
              <TableCell className="truncate text-muted-foreground max-lg:hidden" title={clip.video}>
                {clip.video}
              </TableCell>
              <TableCell className="text-right text-muted-foreground tabular-nums max-md:hidden">
                {watchTime([clip])}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {list.length > shown ? (
        <div className="mt-3 flex justify-center">
          <Button variant="outline" onClick={() => setShown((now) => now + PAGE_SIZE)}>
            {t.more(Math.min(PAGE_SIZE, list.length - shown))}
          </Button>
        </div>
      ) : null}
      <ClipDialog clip={opened} onClose={() => setOpened(null)} />
    </>
  );
}

/** A word and a shape, never a colour alone. */
function State({ clip, className }: { clip: Clip; className?: string }) {
  const state = shownState(clip);
  const Icon = STATES[state];
  return (
    <span className={cn("flex items-center gap-2 text-[13px]", className)}>
      <Icon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
      {t.state[state]}
    </span>
  );
}
