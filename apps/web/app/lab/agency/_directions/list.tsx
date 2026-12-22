"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { CheckIcon, Undo2Icon, XIcon } from "lucide-react";
import { Key, TwoWays } from "@/components/agency/clip-desk";
import { ClipFrame } from "@/components/agency/clip-frame";
import { ClipStage } from "@/components/agency/clip-stage";
import { useAgency } from "@/components/agency/context";
import { copy, watchTime } from "@/components/agency/copy";
import { ReasonPad } from "@/components/agency/reason-pad";
import type { ReasonCode } from "@/components/agency/reasons";
import { AgencyHeader, useShell } from "@/components/agency/shell";
import { sortOf } from "@/components/agency/todo";
import type { Clip } from "@/components/agency/types";
import { Why } from "@/components/agency/why";
import { Button } from "@/components/workspace/ui/button";
import { cn } from "@/lib/utils";
import { byVideo, ends } from "./shared";
import { ClipViewer } from "./viewer";

const t = copy.triage;
const w = copy.ways;
const STEP = 5;

/**
 * Direction C, "la liste": the sort reads like a page. Each clip is a line with the
 * sentence it opens on and the one it ends on; the line under the cursor plays beside.
 */
export function ListTriage({ campaignId }: { campaignId: string }) {
  const agency = useAgency();
  const { setFocus, say } = useShell();
  const router = useRouter();
  const mediaRef = React.useRef<HTMLVideoElement>(null);
  const [picked, setPicked] = React.useState<string | null>(null);
  const [asking, setAsking] = React.useState(false);
  const [opened, setOpened] = React.useState<string | null>(null);
  const [last, setLast] = React.useState<string[]>([]);

  const campaign = agency.campaigns.find((entry) => entry.id === campaignId);
  const batch = sortOf(campaignId, agency.clips);
  const groups = byVideo(batch);
  const kept = batch.filter((entry) => entry.state === "kept").length;
  const discarded = batch.filter((entry) => entry.state === "discarded").length;
  const left = batch.length - kept - discarded;
  // Until a line is picked, the first clip still to judge.
  const clip = batch.find((entry) => entry.id === picked) ?? batch.find((entry) => entry.state === "new") ?? batch[0];
  const at = clip ? batch.indexOf(clip) : -1;
  const before = batch.findIndex((entry) => entry.id === last[last.length - 1]);
  const previous = batch[before];

  React.useEffect(() => {
    setFocus(true);
    return () => setFocus(false);
  }, [setFocus]);
  React.useEffect(() => setAsking(false), [clip?.id]);
  React.useEffect(() => {
    if (clip) document.querySelector(`[data-row="${clip.id}"]`)?.scrollIntoView({ block: "nearest" });
  }, [clip]);

  /** After a decision, the next line still to judge: below first, then from the top. */
  const advance = (from: number) => {
    const next = [...batch.slice(from + 1), ...batch.slice(0, from)].find((entry) => entry.state === "new");
    if (next) setPicked(next.id);
  };
  const keep = (id: string) => {
    agency.keep(id);
    setLast((now) => [...now.filter((one) => one !== id), id]);
    advance(batch.findIndex((entry) => entry.id === id));
  };
  const discard = (id: string, reason: ReasonCode | undefined) => {
    agency.discard(id, reason);
    setLast((now) => [...now.filter((one) => one !== id), id]);
    setAsking(false);
    advance(batch.findIndex((entry) => entry.id === id));
  };
  const undo = () => {
    const id = last[last.length - 1];
    if (!id) return;
    agency.reset(id);
    setLast((now) => now.slice(0, -1));
    setPicked(id);
  };

  const onKey = React.useRef<(event: KeyboardEvent) => void>(() => undefined);
  onKey.current = (event) => {
    const target = event.target as HTMLElement;
    const key = event.key.toLowerCase();
    if (event.metaKey || event.ctrlKey ? key !== "z" : event.altKey) return;
    if (target.closest("input,textarea,[role=dialog]") || asking || !clip) return;
    const video = mediaRef.current;
    if (key === "arrowdown" || key === "j" || key === "arrowup" || key === "k") {
      event.preventDefault();
      const to = batch[Math.max(0, Math.min(batch.length - 1, at + (key === "arrowdown" || key === "j" ? 1 : -1)))];
      if (to) setPicked(to.id);
    } else if ((key === "arrowright" || key === "arrowleft") && video?.duration) {
      event.preventDefault();
      const to = video.currentTime + (key === "arrowright" ? STEP : -STEP);
      video.currentTime = Math.max(0, Math.min(video.duration, to));
    } else if (key === "z") {
      event.preventDefault();
      undo();
    } else if (!event.repeat && key === t.keys.keep.toLowerCase()) {
      event.preventDefault();
      keep(clip.id);
    } else if (!event.repeat && key === t.keys.discard.toLowerCase()) {
      event.preventDefault();
      setAsking(true);
    } else if (key === " " && !target.closest("button,a")) {
      event.preventDefault();
      if (video?.paused) void video.play().catch(() => undefined);
      else video?.pause();
    }
  };
  React.useEffect(() => {
    const listen = (event: KeyboardEvent) => onKey.current(event);
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);

  if (!campaign || !clip) return null;
  const sendHref = `${agency.base}/send/${campaignId}` as Route;

  return (
    <div className="flex h-dvh flex-col max-md:h-auto max-md:min-h-dvh">
      <AgencyHeader
        crumbs={[{ label: copy.nav.todo, href: agency.base }, { label: campaign.client }]}
        center={
          <p role="status" className="text-[14px] font-medium whitespace-nowrap tabular-nums max-md:hidden">
            {w.tally(kept, discarded, left)}
          </p>
        }
      >
        {left ? (
          <Button
            variant="ghost"
            onClick={() => {
              router.push(agency.base as Route);
              if (kept || discarded) say(t.saved(kept, left));
            }}
          >
            {t.later}
          </Button>
        ) : null}
        {kept ? (
          <Button asChild variant={left ? "outline" : "default"}>
            <Link href={sendHref} data-next={left ? undefined : true}>
              {w.send(campaign, kept)}
            </Link>
          </Button>
        ) : null}
      </AgencyHeader>
      <div className="flex min-h-0 flex-1">
        <main id="main-content" className="min-w-0 flex-1 overflow-y-auto px-8 pt-6 pb-16 max-md:overflow-visible max-md:px-4 max-md:pt-4">
          <div className="mx-auto max-w-[820px]">
            <h1 className="sr-only">{t.heading(campaign)}</h1>
            <p className="mb-3 text-[14px] font-medium tabular-nums md:hidden">{w.tally(kept, discarded, left)}</p>
            {groups.map((group, index) => (
              <section key={group.video} aria-labelledby={`video-${index}`} className="mb-6">
                <h2 id={`video-${index}`} className="mb-1 truncate px-3 text-[13px] font-medium text-muted-foreground">
                  {group.video}
                </h2>
                <ul>
                  {group.clips.map((entry) => (
                    <Row
                      key={entry.id}
                      clip={entry}
                      current={entry.id === clip.id}
                      onPick={() => setPicked(entry.id)}
                      onOpen={() => setOpened(entry.id)}
                    />
                  ))}
                </ul>
              </section>
            ))}
          </div>
        </main>
        <aside
          aria-label={w.position(at + 1, batch.length)}
          className="flex w-[420px] shrink-0 flex-col overflow-y-auto border-l border-border bg-surface px-6 py-5 max-md:hidden"
        >
          <div className="relative mx-auto aspect-[9/16] h-[min(470px,50dvh)] shrink-0">
            <ClipStage
              clip={clip}
              next={undefined}
              labels={{ yes: t.keep, no: t.discard }}
              mediaRef={mediaRef}
              speeds
            />
          </div>
          {asking ? (
            <ReasonPad
              className="mt-4"
              onPick={(reason) => discard(clip.id, reason)}
              onCancel={() => setAsking(false)}
              note={copy.reason.goes(campaign)}
            />
          ) : (
            <>
              {clip.state === "new" ? (
                <TwoWays
                  no={{ label: t.discard, icon: XIcon, onPress: () => setAsking(true) }}
                  yes={{ label: t.keep, icon: CheckIcon, onPress: () => keep(clip.id) }}
                  keys={[t.keys.discard, t.keys.keep]}
                />
              ) : (
                <div className="mt-5 flex h-14 items-center justify-between gap-3 rounded-md border border-border px-4">
                  <p className="flex min-w-0 items-center gap-2 text-[15px] font-medium">
                    {clip.state === "kept" ? (
                      <CheckIcon aria-hidden="true" className="size-4 shrink-0" />
                    ) : (
                      <XIcon aria-hidden="true" className="size-4 shrink-0" />
                    )}
                    <span className="truncate">
                      {clip.state === "kept" ? w.kept : copy.reason.state(clip.reason)}
                    </span>
                  </p>
                  <Button variant="ghost" size="sm" className="-mr-2 shrink-0" onClick={() => agency.reset(clip.id)}>
                    <Undo2Icon aria-hidden="true" />
                    {w.back}
                  </Button>
                </div>
              )}
              <div className="mt-3 flex h-8 items-center gap-2 text-[13px] text-muted-foreground">
                {previous && previous.id !== clip.id ? (
                  <>
                    <span className="min-w-0 truncate text-foreground">
                      {previous.state === "kept" ? t.kept(before + 1) : copy.reason.said(before + 1, previous.reason)}
                    </span>
                    <span aria-hidden="true">·</span>
                    <Button variant="ghost" size="sm" className="-ml-2 shrink-0 text-foreground" onClick={undo}>
                      <Undo2Icon aria-hidden="true" />
                      {t.undo}
                      <Key className="ml-1">Z</Key>
                    </Button>
                  </>
                ) : (
                  t.safe
                )}
              </div>
              <Why clip={clip} dense className="mt-3 border-t border-border pt-4" />
            </>
          )}
        </aside>
      </div>
      <ClipViewer
        clip={batch.find((entry) => entry.id === opened) ?? null}
        onClose={() => setOpened(null)}
        onKeep={(entry) => {
          keep(entry.id);
          setOpened(null);
        }}
        onDiscard={(entry, reason) => {
          discard(entry.id, reason);
          setOpened(null);
        }}
      />
    </div>
  );
}

function Row({
  clip,
  current,
  onPick,
  onOpen,
}: {
  clip: Clip;
  current: boolean;
  onPick: () => void;
  onOpen: () => void;
}) {
  const words = ends(clip.said);
  const decided = clip.state !== "new";
  return (
    <li data-row={clip.id} className="scroll-my-6">
      <button
        type="button"
        aria-current={current || undefined}
        onClick={() => {
          onPick();
          // No pane beside the list on a phone: the clip opens over it.
          if (window.matchMedia("(max-width: 47.99rem)").matches) onOpen();
        }}
        className={cn(
          "grid w-full grid-cols-[40px_minmax(0,1fr)_auto] items-start gap-x-4 rounded-md px-3 py-3 text-left outline-none transition-colors duration-150 hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring max-md:grid-cols-[40px_minmax(0,1fr)] md:aria-[current]:bg-muted",
        )}
      >
        <ClipFrame clip={clip} className={cn("w-10", clip.state === "discarded" && "opacity-40")} />
        <span className={cn("block min-w-0", clip.state === "discarded" && "text-muted-foreground")}>
          <span className="block truncate text-[15px] leading-snug font-medium">{clip.title}</span>
          {words ? (
            <span className="mt-1 grid grid-cols-[3rem_minmax(0,1fr)] gap-x-2 text-[14px] leading-[1.45]">
              <span className="text-[13px] text-muted-foreground">{copy.ways.startsShort}</span>
              <span className="truncate">«&nbsp;{words.first}&nbsp;»</span>
              <span className="text-[13px] text-muted-foreground">{copy.ways.endsShort}</span>
              <span className="truncate">«&nbsp;{words.last}&nbsp;»</span>
            </span>
          ) : null}
          <span className="mt-1 hidden text-[13px] text-muted-foreground max-md:block">
            {decided ? (clip.state === "kept" ? w.kept : copy.reason.state(clip.reason)) : watchTime([clip])}
          </span>
        </span>
        <span className="flex h-6 items-center gap-1.5 text-[13px] whitespace-nowrap text-muted-foreground tabular-nums max-md:hidden">
          {clip.state === "kept" ? (
            <span className="flex items-center gap-1.5 font-medium text-foreground">
              <CheckIcon aria-hidden="true" className="size-4" />
              {w.kept}
            </span>
          ) : clip.state === "discarded" ? (
            <span className="flex items-center gap-1.5">
              <XIcon aria-hidden="true" className="size-4" />
              {copy.reason.state(clip.reason)}
            </span>
          ) : (
            watchTime([clip])
          )}
        </span>
      </button>
    </li>
  );
}
