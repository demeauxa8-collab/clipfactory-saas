"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { LoaderCircleIcon, LockIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { cn } from "@/lib/utils";
import { ClipStack } from "./clip-frame";
import { useAgency } from "./context";
import { campaignLabel, copy, isRefusal, watchTime } from "./copy";
import { useShell } from "./shell";
import type { Moving, Task } from "./todo";
import type { Clip } from "./types";

export function taskWords(task: Task) {
  const c = task.campaign;
  const t = copy.todo;
  switch (task.kind) {
    case "changes":
      return {
        title: t.changes.title(c, task.clips),
        detail: task.when,
        action: t.changes.action(task.clips),
      };
    case "deliver":
      return { title: t.deliver.title(c, task.clips.length), detail: task.when, action: t.deliver.action };
    case "blocked":
      return {
        title: t.blocked.title(c),
        detail: t.blocked.detail(task.video.reason ?? "private"),
        action: t.blocked.action(c, task.video.reason ?? "private"),
      };
    case "triage":
      return {
        title: t.triage.title(c, task.clips.length, task.done.length > 0),
        detail: t.triage.detail(watchTime(task.clips), task.done.length),
        action: t.triage.action(task.done.length > 0),
      };
    case "send":
      return {
        title: t.send.title(c, task.clips.length),
        detail: t.send.detail(task.clips.length, task.more),
        action: t.send.action,
      };
    case "silent":
      return {
        title: t.silent.title(c, task.link.days),
        detail: t.silent.detail(task.clips.length),
        action: t.silent.action,
      };
  }
}

export function movingWords(entry: Moving) {
  const t = copy.todo.moving;
  switch (entry.kind) {
    case "running":
      return t.running(entry.count, entry.ready);
    case "asked":
      return t.asked(entry.campaign);
    case "waiting":
      return t.waiting(entry.campaign, entry.clips.length, entry.link.when);
  }
}

/**
 * One thing to do: what happened, for whom, and one button. The whole row is the
 * button's target. `lead` is the only filled button of a screen: the next step.
 */
export function TodoRow({
  task,
  lead = false,
  inCampaign = false,
  className,
}: {
  task: Task;
  lead?: boolean;
  /** On the campaign's own page its name is already the title. */
  inCampaign?: boolean;
  className?: string;
}) {
  const agency = useAgency();
  const shell = useShell();
  const [busy, setBusy] = React.useState(false);
  const { title, detail, action } = taskWords(task);
  const quote =
    lead && task.kind === "changes" ? task.clips.find((clip) => !isRefusal(clip.note?.text ?? ""))?.note?.text : null;

  const href =
    task.kind === "changes"
      ? `${agency.base}/campaigns/${task.campaign.id}`
      : task.kind === "triage" || task.kind === "send"
        ? `${agency.base}/${task.kind}/${task.campaign.id}`
        : null;
  const press = () => {
    if (task.kind === "blocked") shell.openLaunch({ blocked: task.video });
    if (task.kind === "silent") shell.openSend(task);
    if (task.kind === "deliver" && !busy) void deliver(task);
  };
  // The file is built on the server: the row stays until it is there.
  const deliver = async ({ campaign, clips }: Task & { clips: Clip[] }) => {
    const ids = clips.map((clip) => clip.id);
    setBusy(true);
    await agency.save(ids);
    setBusy(false);
    agency.deliver(campaign.id);
    shell.say(copy.todo.deliver.done(campaign, ids.length), { run: () => agency.undeliver(campaign.id, ids) });
  };
  const target = "after:absolute after:inset-0 after:rounded-md max-md:w-full";

  return (
    <li
      className={cn(
        "relative flex items-center border-b border-border transition-colors duration-150 last:border-0 hover:bg-muted/40 max-md:flex-wrap",
        lead ? "gap-x-5 gap-y-4 p-5 max-md:p-4" : "gap-x-5 gap-y-3 px-5 py-3 max-md:px-4 max-md:py-4",
        className,
      )}
    >
      <Picture task={task} lead={lead} />
      <div className="min-w-0 flex-1 max-md:basis-[calc(100%-7.5rem)]">
        <p
          className={cn(
            "[overflow-wrap:anywhere]",
            lead
              ? "text-[20px] leading-snug font-semibold tracking-[-0.015em]"
              : "text-[15px] leading-snug font-medium",
          )}
        >
          {title}
        </p>
        <p className="mt-0.5 text-[13px] leading-relaxed text-muted-foreground">
          {inCampaign ? detail : `${campaignLabel(task.campaign)} · ${detail}`}
        </p>
        {quote ? <p className="mt-2 line-clamp-2 text-[14px] leading-relaxed">«&nbsp;{quote}&nbsp;»</p> : null}
      </div>
      {href ? (
        <Button asChild size={lead ? "lg" : "default"} variant={lead ? "default" : "outline"} className={target}>
          <Link href={href as Route} data-next={lead || undefined}>
            {action}
          </Link>
        </Button>
      ) : (
        <Button
          data-next={lead || undefined}
          size={lead ? "lg" : "default"}
          variant={lead ? "default" : "outline"}
          className={target}
          onClick={press}
          aria-busy={busy || undefined}
        >
          {busy ? <LoaderCircleIcon aria-hidden="true" className="animate-spin motion-reduce:animate-none" /> : null}
          {busy ? copy.todo.deliver.busy : action}
        </Button>
      )}
    </li>
  );
}

function Picture({ task, lead }: { task: Task; lead: boolean }) {
  if (task.kind !== "blocked") return <ClipStack clips={task.clips} size={lead ? "lg" : "sm"} />;
  // A long video is wide, a clip is tall: the shape says which one is stuck.
  return (
    <span
      aria-hidden="true"
      className="flex aspect-video w-22 shrink-0 items-center justify-center rounded-sm border border-dashed border-input text-muted-foreground"
    >
      <LockIcon className="size-4" />
    </span>
  );
}
