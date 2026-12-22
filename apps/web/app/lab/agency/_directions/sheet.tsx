"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { CheckIcon, Undo2Icon, XIcon } from "lucide-react";
import { useAutoPlay } from "@/components/agency/clip-stage";
import { useAgency } from "@/components/agency/context";
import { copy, watchTime } from "@/components/agency/copy";
import { ReasonPad } from "@/components/agency/reason-pad";
import type { ReasonCode } from "@/components/agency/reasons";
import { AgencyHeader, useShell } from "@/components/agency/shell";
import { sortOf } from "@/components/agency/todo";
import type { Campaign, Clip } from "@/components/agency/types";
import { Button } from "@/components/workspace/ui/button";
import { formatClock, formatLength } from "@/lib/i18n/format";
import { cn } from "@/lib/utils";
import { byVideo } from "./shared";
import { ClipViewer } from "./viewer";

const t = copy.triage;
const w = copy.ways;

/**
 * Direction B, "la planche": every clip of the sort at once, three takes per long
 * video side by side, as on a contact sheet. The one under the pointer plays.
 */
export function SheetTriage({ campaignId }: { campaignId: string }) {
  const agency = useAgency();
  const { setFocus, say } = useShell();
  const router = useRouter();
  const [current, setCurrent] = React.useState<string | null>(null);
  const [asking, setAsking] = React.useState<string | null>(null);
  const [opened, setOpened] = React.useState<string | null>(null);
  const [last, setLast] = React.useState<string[]>([]);

  const campaign = agency.campaigns.find((entry) => entry.id === campaignId);
  const batch = sortOf(campaignId, agency.clips);
  const groups = byVideo(batch);
  const kept = batch.filter((entry) => entry.state === "kept").length;
  const discarded = batch.filter((entry) => entry.state === "discarded").length;
  const left = batch.length - kept - discarded;

  React.useEffect(() => {
    setFocus(true);
    return () => setFocus(false);
  }, [setFocus]);

  const keep = (id: string) => {
    agency.keep(id);
    setLast((now) => [...now.filter((one) => one !== id), id]);
    setAsking(null);
  };
  const discard = (id: string, reason: ReasonCode | undefined) => {
    agency.discard(id, reason);
    setLast((now) => [...now.filter((one) => one !== id), id]);
    setAsking(null);
  };
  const reset = (id: string) => {
    agency.reset(id);
    setLast((now) => now.filter((one) => one !== id));
  };
  const focusTile = (id: string) => {
    setCurrent(id);
    document.querySelector<HTMLElement>(`[data-tile="${id}"]`)?.focus();
  };

  const onKey = React.useRef<(event: KeyboardEvent) => void>(() => undefined);
  onKey.current = (event) => {
    const target = event.target as HTMLElement;
    const key = event.key.toLowerCase();
    if (event.metaKey || event.ctrlKey ? key !== "z" : event.altKey) return;
    if (target.closest("input,textarea,[role=dialog]") || asking) return;
    const at = batch.findIndex((clip) => clip.id === current);
    const clip = batch[at];
    if (key.startsWith("arrow")) {
      event.preventDefault();
      const row = window.matchMedia("(min-width: 80rem)").matches ? 6 : 3;
      const step = key === "arrowright" ? 1 : key === "arrowleft" ? -1 : key === "arrowdown" ? row : -row;
      const to = batch[at < 0 ? 0 : Math.max(0, Math.min(batch.length - 1, at + step))];
      if (to) focusTile(to.id);
    } else if (key === "z") {
      event.preventDefault();
      const id = last[last.length - 1];
      if (id) reset(id);
    } else if (clip && !event.repeat && key === t.keys.keep.toLowerCase()) {
      event.preventDefault();
      keep(clip.id);
    } else if (clip && !event.repeat && key === t.keys.discard.toLowerCase()) {
      event.preventDefault();
      setAsking(clip.id);
    }
  };
  React.useEffect(() => {
    const listen = (event: KeyboardEvent) => onKey.current(event);
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);

  if (!campaign) return null;
  const sendHref = `${agency.base}/send/${campaignId}` as Route;

  return (
    <div className="flex min-h-dvh flex-col">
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
      <main id="main-content" className="mx-auto w-full max-w-[1416px] px-8 pt-6 pb-24 max-md:px-4 max-md:pt-4">
        <h1 className="sr-only">{t.heading(campaign)}</h1>
        <p className="mb-3 text-[14px] font-medium tabular-nums md:hidden">{w.tally(kept, discarded, left)}</p>
        <div className="grid grid-cols-2 gap-x-14 gap-y-10 max-xl:grid-cols-1 max-md:gap-y-8">
          {groups.map((group, index) => (
            <section key={group.video} aria-labelledby={`video-${index}`} className="min-w-0">
              <div className="flex items-baseline justify-between gap-4">
                <h2 id={`video-${index}`} className="truncate text-[15px] font-semibold" title={group.video}>
                  {group.video}
                </h2>
                <p className="shrink-0 text-[13px] text-muted-foreground tabular-nums">
                  {group.seconds ? w.takes(group.clips.length, formatLength(group.seconds)) : null}
                </p>
              </div>
              <EpisodeLine clips={group.clips} seconds={group.seconds} current={current} />
              <ul className="mt-3 grid grid-cols-3 gap-3 max-md:-mx-4 max-md:flex max-md:snap-x max-md:snap-mandatory max-md:overflow-x-auto max-md:px-4 max-md:pb-1">
                {group.clips.map((clip) => (
                  <Tile
                    key={clip.id}
                    clip={clip}
                    campaign={campaign}
                    current={current === clip.id}
                    asking={asking === clip.id}
                    onCurrent={() => setCurrent(clip.id)}
                    onOpen={() => setOpened(clip.id)}
                    onKeep={() => keep(clip.id)}
                    onAsk={() => setAsking(clip.id)}
                    onDiscard={(reason) => discard(clip.id, reason)}
                    onCancel={() => setAsking(null)}
                    onReset={() => reset(clip.id)}
                  />
                ))}
              </ul>
            </section>
          ))}
        </div>
      </main>
      <ClipViewer
        clip={batch.find((clip) => clip.id === opened) ?? null}
        onClose={() => setOpened(null)}
        onKeep={(clip) => {
          keep(clip.id);
          setOpened(null);
        }}
        onDiscard={(clip, reason) => {
          discard(clip.id, reason);
          setOpened(null);
        }}
      />
    </div>
  );
}

/** The long video as a line, and where its clips were taken from. */
function EpisodeLine({
  clips,
  seconds,
  current,
}: {
  clips: Clip[];
  seconds: number | undefined;
  current: string | null;
}) {
  if (!seconds) return <div className="mt-2 h-5" />;
  return (
    <div aria-hidden="true" className="relative mt-2 h-5">
      <span className="absolute inset-x-0 top-1 h-0.5 bg-tick/45" />
      {clips.map((clip) => {
        const on = clip.id === current;
        return (
          <span
            key={clip.id}
            className="absolute top-0 flex -translate-x-1/2 flex-col items-center"
            style={{ left: `${Math.min(98, Math.max(2, (clip.at / seconds) * 100))}%` }}
          >
            <span className={cn("w-0.5", on ? "h-2.5 bg-primary" : "h-2.5 bg-foreground")} />
            <span
              className={cn(
                "mt-0.5 text-[11px] leading-none tabular-nums",
                on ? "font-medium text-foreground" : "text-transparent",
              )}
            >
              {formatClock(clip.at)}
            </span>
          </span>
        );
      })}
    </div>
  );
}

function Tile({
  clip,
  campaign,
  current,
  asking,
  onCurrent,
  onOpen,
  onKeep,
  onAsk,
  onDiscard,
  onCancel,
  onReset,
}: {
  clip: Clip;
  campaign: Campaign;
  current: boolean;
  asking: boolean;
  onCurrent: () => void;
  onOpen: () => void;
  onKeep: () => void;
  onAsk: () => void;
  onDiscard: (reason: ReasonCode | undefined) => void;
  onCancel: () => void;
  onReset: () => void;
}) {
  const mediaRef = React.useRef<HTMLVideoElement>(null);
  useAutoPlay(mediaRef, current && !asking ? clip.id : null);
  React.useEffect(() => {
    const video = mediaRef.current;
    if (!video || (current && !asking)) return;
    video.pause();
    if (!current) video.currentTime = 0;
  }, [current, asking]);
  const decided = clip.state !== "new";

  return (
    <li
      className="relative min-w-0 max-md:w-[62vw] max-md:shrink-0 max-md:snap-start"
      onPointerEnter={(event) => (event.pointerType === "mouse" ? onCurrent() : undefined)}
    >
      <button
        type="button"
        data-tile={clip.id}
        data-player
        onFocus={onCurrent}
        onClick={(event) => {
          // A finger has no hover: the first tap plays, the second opens.
          if (event.detail > 0 && !current) onCurrent();
          else onOpen();
        }}
        aria-label={`${clip.title}. ${w.open}`}
        className={cn(
          "relative block aspect-[9/16] w-full overflow-hidden rounded-md bg-film outline-none ring-offset-2 ring-offset-background focus-visible:ring-2 focus-visible:ring-ring",
          current && "ring-2 ring-primary",
        )}
      >
        <video
          ref={mediaRef}
          src={clip.src}
          poster={clip.poster}
          preload="none"
          playsInline
          className={cn(
            "size-full object-cover transition-opacity duration-150 motion-reduce:transition-none",
            clip.state === "discarded" && "opacity-35",
          )}
        />
        {decided ? (
          <span className="absolute top-2 left-2 flex h-6 items-center gap-1 rounded-sm bg-action pr-2 pl-1.5 text-[12px] font-medium text-action-foreground">
            {clip.state === "kept" ? (
              <CheckIcon aria-hidden="true" className="size-3.5" />
            ) : (
              <XIcon aria-hidden="true" className="size-3.5" />
            )}
            {clip.state === "kept" ? w.kept : copy.campaign.state.discarded}
          </span>
        ) : null}
      </button>
      <p className="mt-2 line-clamp-2 h-[2.6em] text-[14px] leading-[1.3] font-medium" title={clip.title}>
        {clip.title}
      </p>
      <p className="mt-0.5 text-[13px] text-muted-foreground tabular-nums">
        {watchTime([clip])} · {t.from(formatClock(clip.at))}
      </p>
      <div className="mt-2 flex h-8 items-center gap-2 max-md:h-11">
        {decided ? (
          <>
            <p className="min-w-0 flex-1 truncate text-[13px] text-muted-foreground">
              {clip.state === "kept" ? w.kept : copy.reason.state(clip.reason)}
            </p>
            <Button
              variant="ghost"
              size="sm"
              className={cn("-mr-2 shrink-0", !current && "pointer-fine:invisible")}
              onClick={onReset}
            >
              <Undo2Icon aria-hidden="true" />
              {w.back}
            </Button>
          </>
        ) : (
          <>
            <Button
              variant="outline"
              className={cn("flex-1", !current && "pointer-fine:invisible")}
              onClick={onAsk}
              aria-keyshortcuts={t.keys.discard}
            >
              <XIcon aria-hidden="true" />
              {t.discard}
            </Button>
            <Button
              className={cn("flex-1", !current && "pointer-fine:invisible")}
              onClick={onKeep}
              aria-keyshortcuts={t.keys.keep}
            >
              <CheckIcon aria-hidden="true" />
              {t.keep}
            </Button>
          </>
        )}
      </div>
      {asking ? (
        <div className="absolute -inset-2 z-10 overflow-y-auto rounded-md bg-popover p-3 text-popover-foreground shadow-md ring-1 ring-foreground/10">
          <ReasonPad columns={1} dense onPick={onDiscard} onCancel={onCancel} note={copy.reason.goes(campaign)} />
        </div>
      ) : null}
    </li>
  );
}
