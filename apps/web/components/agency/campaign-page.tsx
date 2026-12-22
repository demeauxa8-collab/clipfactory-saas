"use client";

import * as React from "react";
import {
  CheckCheckIcon,
  CheckIcon,
  CircleCheckIcon,
  CircleDashedIcon,
  DownloadIcon,
  PencilIcon,
  PlusIcon,
  SendIcon,
  XIcon,
  type LucideIcon,
} from "lucide-react";
import { EmptyBox, PageTitle } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/workspace/ui/table";
import { cn } from "@/lib/utils";
import { ClipDialog } from "./clip-dialog";
import { ClipFrame } from "./clip-frame";
import { useAgency } from "./context";
import { campaignLabel, copy, watchTime } from "./copy";
import { AgencyHeader, useShell } from "./shell";
import { movingOf, stepsOf, type Moving, type Task } from "./todo";
import { movingWords, TodoRow } from "./todo-row";
import type { Clip, ClipState } from "./types";

const t = copy.campaign;
const PAGE_SIZE = 20;
const STATES: Record<ClipState, LucideIcon> = {
  new: CircleDashedIcon,
  kept: CheckIcon,
  sent: SendIcon,
  changes: PencilIcon,
  approved: CircleCheckIcon,
  delivered: CheckCheckIcon,
  discarded: XIcon,
};
const FILTERS = Object.keys(STATES) as ClipState[];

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
      <main className="mx-auto w-full max-w-[1180px] px-8 pt-6 pb-24 max-md:px-4">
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
      </main>
    </>
  );
}

/** The client's words next to the clip they are about. Fetch, fix, done: one filled button at a time. */
function Changes({ task }: { task: Extract<Task, { kind: "changes" }> }) {
  const agency = useAgency();
  const shell = useShell();
  const { campaign, clips } = task;
  return (
    <section aria-labelledby="changes" className="overflow-hidden rounded-md border border-border bg-surface">
      <h2
        id="changes"
        className="border-b border-border px-5 py-4 text-[20px] leading-snug font-semibold tracking-[-0.015em] max-md:px-4"
      >
        {copy.todo.changes.title(campaign, clips.length)}
      </h2>
      <ul>
        {clips.map((clip, index) => {
          const lead = index === 0;
          return (
            <li
              key={clip.id}
              className="flex items-center gap-5 border-b border-border px-5 py-4 last:border-0 max-md:flex-wrap max-md:gap-4 max-md:px-4"
            >
              <ClipFrame clip={clip} className="w-18 shrink-0" />
              <div className="min-w-0 flex-1 max-md:basis-[calc(100%-6rem)]">
                <p className="text-[16px] leading-relaxed [overflow-wrap:anywhere]">«&nbsp;{clip.note?.text}&nbsp;»</p>
                <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">
                  {t.said(campaign, clip.note?.when ?? "")} · {clip.title}
                </p>
              </div>
              <div className="flex gap-2 max-md:w-full max-md:[&>*]:flex-1">
                <Button asChild variant={lead && !clip.fetched ? "default" : "outline"}>
                  <a href={clip.src} download={`${clip.title}.mp4`} onClick={() => agency.markFetched(clip.id)}>
                    <DownloadIcon aria-hidden="true" />
                    {clip.fetched ? t.fetched : t.download}
                    {clip.fetched ? null : <span className="max-md:hidden">{t.toFix}</span>}
                  </a>
                </Button>
                <Button
                  variant={lead && clip.fetched ? "default" : "outline"}
                  onClick={() => {
                    agency.settle(clip.id);
                    shell.say(t.settled(campaign), () => agency.unsettle(clip.id));
                  }}
                >
                  <CheckIcon aria-hidden="true" />
                  {t.settle}
                </Button>
              </div>
            </li>
          );
        })}
      </ul>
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
  const [filter, setFilter] = React.useState<ClipState | "all">("all");
  const [shown, setShown] = React.useState(PAGE_SIZE);
  const [opened, setOpened] = React.useState<Clip | null>(null);
  const count = (value: ClipState | "all") =>
    value === "all" ? clips.length : clips.filter((clip) => clip.state === value).length;
  // Only the steps this campaign has reached: an empty tab is a question for nothing.
  const reached = FILTERS.filter((value) => count(value) > 0);
  const current = filter !== "all" && !reached.includes(filter) ? "all" : filter;
  const list = clips.filter((clip) => current === "all" || clip.state === current);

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
  const Icon = STATES[clip.state];
  return (
    <span className={cn("flex items-center gap-2 text-[13px]", className)}>
      <Icon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
      {t.state[clip.state]}
    </span>
  );
}
