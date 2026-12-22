"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import type { Route } from "next";
import { CheckIcon, InfoIcon, Undo2Icon, XIcon } from "lucide-react";
import { DeskProgress, Key, TwoWays, type ProgressState } from "@/components/agency/clip-desk";
import { ClipStage, useLeaving, type Release, type Verdict } from "@/components/agency/clip-stage";
import { useAgency } from "@/components/agency/context";
import { copy, watchTime } from "@/components/agency/copy";
import type { Step } from "@/components/agency/progress";
import { ReasonPad } from "@/components/agency/reason-pad";
import type { ReasonCode } from "@/components/agency/reasons";
import { AgencyHeader, useShell } from "@/components/agency/shell";
import { sortOf } from "@/components/agency/todo";
import { TriageSummary } from "@/components/agency/triage-summary";
import { Why } from "@/components/agency/why";
import { Button } from "@/components/workspace/ui/button";
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from "@/components/workspace/ui/dialog";
import { formatClock } from "@/lib/i18n/format";
import { byVideo } from "./shared";

const t = copy.triage;
const STEP = 5;

/**
 * Direction A, "un par un": one clip fills the screen, two buttons that never move,
 * and when the answer is no, the reasons take the place of the buttons.
 */
export function OneByOne({ campaignId }: { campaignId: string }) {
  const agency = useAgency();
  const { setFocus, say } = useShell();
  const router = useRouter();
  const mediaRef = React.useRef<HTMLVideoElement>(null);
  const leaving = useLeaving(mediaRef);
  const [last, setLast] = React.useState<string[]>([]);
  /** The answer is no, and the question "why" is on screen. */
  const [asking, setAsking] = React.useState(false);

  const campaign = agency.campaigns.find((entry) => entry.id === campaignId);
  const batch = sortOf(campaignId, agency.clips);
  const index = batch.findIndex((clip) => clip.state === "new");
  const clip = index >= 0 ? batch[index] : undefined;
  const next = batch.slice(index + 1).find((entry) => entry.state === "new");
  const kept = batch.filter((entry) => entry.state === "kept").length;
  const discarded = batch.filter((entry) => entry.state === "discarded").length;
  const left = batch.length - kept - discarded;
  const sorting = Boolean(clip);
  const before = batch.findIndex((entry) => entry.id === last[last.length - 1]);
  const previous = batch[before];

  React.useEffect(() => {
    setFocus(sorting);
    return () => setFocus(false);
  }, [setFocus, sorting]);
  React.useEffect(() => setAsking(false), [clip?.id]);

  const keep = (release?: Release) => {
    if (!clip) return;
    if (release) leaving.send("yes", release);
    agency.keep(clip.id);
    setLast((now) => [...now, clip.id]);
  };
  const discard = (reason: ReasonCode | undefined) => {
    if (!clip) return;
    leaving.send("no", { x: 0, velocity: 0 });
    agency.discard(clip.id, reason);
    setLast((now) => [...now, clip.id]);
    setAsking(false);
  };
  const decide = (verdict: Verdict, release?: Release) => (verdict === "yes" ? keep(release) : setAsking(true));
  const undo = () => {
    const id = last[last.length - 1];
    if (!id) return;
    agency.reset(id);
    setLast((now) => now.slice(0, -1));
  };
  const press = (verdict: Verdict) => (event: React.MouseEvent<HTMLButtonElement>) => {
    if (event.detail > 0) event.currentTarget.blur();
    decide(verdict, { x: 0, velocity: 0 });
  };

  const onKey = React.useRef<(event: KeyboardEvent) => void>(() => undefined);
  onKey.current = (event) => {
    const target = event.target as HTMLElement;
    const key = event.key.toLowerCase();
    if (event.metaKey || event.ctrlKey ? key !== "z" : event.altKey) return;
    if (target.closest("input,textarea,[role=dialog]")) return;
    const inPlayer = target.closest("[data-stage]");
    const video = mediaRef.current;
    if (key === t.keys.keep.toLowerCase() || key === t.keys.discard.toLowerCase()) {
      event.preventDefault();
      // While the question is open, only a reason or Escape answers it.
      if (!event.repeat && !asking) decide(key === t.keys.keep.toLowerCase() ? "yes" : "no");
    } else if ((key === "arrowright" || key === "arrowleft") && !inPlayer && video?.duration) {
      event.preventDefault();
      const to = video.currentTime + (key === "arrowright" ? STEP : -STEP);
      video.currentTime = Math.max(0, Math.min(video.duration, to));
    } else if (key === "z" && !asking) {
      event.preventDefault();
      undo();
    } else if (key === " " && !inPlayer && !target.closest("button,a")) {
      event.preventDefault();
      if (video?.paused) void video.play().catch(() => undefined);
      else video?.pause();
    }
  };
  React.useEffect(() => {
    if (!sorting) return;
    const listen = (event: KeyboardEvent) => onKey.current(event);
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, [sorting]);

  if (!campaign) return null;
  if (!clip) return <TriageSummary campaignId={campaignId} />;

  const progress: ProgressState = {
    steps: batch.map((entry): Step =>
      entry.id === clip.id ? "current" : entry.state === "kept" ? "yes" : entry.state === "discarded" ? "no" : "todo",
    ),
    spoken: t.spoken(index + 1, batch.length, kept, discarded),
    position: t.progress(index + 1, batch.length),
    tally: kept ? t.keptSoFar(kept) : undefined,
    groups: byVideo(batch).map((group) => group.clips.length),
  };
  const said = previous
    ? previous.state === "kept"
      ? t.kept(before + 1)
      : copy.reason.said(before + 1, previous.reason)
    : null;

  return (
    <div className="flex h-dvh flex-col">
      <AgencyHeader
        crumbs={[{ label: copy.nav.todo, href: agency.base }, { label: campaign.client }]}
        center={<DeskProgress {...progress} className="w-104 max-lg:w-80 max-md:hidden" />}
      >
        <Button
          variant="ghost"
          onClick={() => {
            router.push(agency.base as Route);
            if (!kept && !discarded) return;
            const send = () => router.push(`${agency.base}/send/${campaignId}` as Route);
            say(t.saved(kept, left), kept ? { label: t.sendNow(kept), run: send } : undefined);
          }}
        >
          {t.later}
        </Button>
      </AgencyHeader>
      <main
        id="main-content"
        className="mx-auto flex min-h-0 w-full max-w-[1040px] flex-1 items-center justify-center gap-14 px-8 py-6 max-lg:gap-8 max-md:flex-col max-md:gap-3 max-md:px-4 max-md:pt-3 max-md:pb-[max(1rem,env(safe-area-inset-bottom))]"
      >
        <h1 className="sr-only">{t.heading(campaign)}</h1>
        <DeskProgress {...progress} className="w-full md:hidden" />
        <div className="ag-stage">
          <div>
            <ClipStage
              clip={clip}
              next={next}
              labels={{ yes: t.keep, no: t.discard }}
              onDecide={asking ? undefined : decide}
              mediaRef={mediaRef}
              speeds
            />
            {leaving.layer}
          </div>
        </div>
        <div className="flex w-[380px] shrink-0 flex-col max-lg:w-[320px] max-md:w-full md:h-[min(760px,100%)]">
          <div aria-live="polite" className={asking ? "max-md:hidden md:flex md:h-52 md:shrink-0 md:flex-col md:justify-end" : "md:flex md:h-52 md:shrink-0 md:flex-col md:justify-end"}>
            <h2 className="line-clamp-4 text-[20px] leading-snug font-semibold tracking-[-0.015em] max-md:line-clamp-2 max-md:h-11 max-md:text-[16px] max-md:tracking-normal">
              {clip.title}
            </h2>
            <p className="mt-1.5 line-clamp-2 text-[14px] leading-normal text-muted-foreground max-md:hidden">
              {watchTime([clip])} · {clip.video}, {t.from(formatClock(clip.at))}
            </p>
          </div>
          {asking ? (
            <ReasonPad
              onPick={discard}
              onCancel={() => setAsking(false)}
              note={copy.reason.goes(campaign)}
              className="mt-5 max-md:mt-0"
            />
          ) : (
            <>
              <TwoWays
                no={{ label: t.discard, icon: XIcon, onPress: press("no") }}
                yes={{ label: t.keep, icon: CheckIcon, onPress: press("yes") }}
                keys={[t.keys.discard, t.keys.keep]}
              />
              <div className="mt-3 flex h-11 items-center gap-2 text-[13px] text-muted-foreground md:h-8">
                {previous && said ? (
                  <>
                    <span className="flex min-w-0 items-center gap-1.5 text-foreground" title={previous.title}>
                      {previous.state === "kept" ? (
                        <CheckIcon aria-hidden="true" className="size-4 shrink-0" />
                      ) : (
                        <XIcon aria-hidden="true" className="size-4 shrink-0" />
                      )}
                      <span className="truncate">{said}</span>
                    </span>
                    <span aria-hidden="true">·</span>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="-ml-2 shrink-0 text-foreground"
                      onClick={undo}
                      aria-keyshortcuts="Z"
                    >
                      <Undo2Icon aria-hidden="true" />
                      {t.undo}
                      <Key className="ml-1">Z</Key>
                    </Button>
                  </>
                ) : (
                  <span className="min-w-0 flex-1">{t.safe}</span>
                )}
                <Dialog>
                  <DialogTrigger asChild>
                    <Button variant="ghost" size="sm" className="ml-auto shrink-0 md:hidden">
                      <InfoIcon aria-hidden="true" />
                      {copy.why.title}
                    </Button>
                  </DialogTrigger>
                  <DialogContent closeLabel={copy.nav.close} aria-describedby={undefined}>
                    <DialogTitle className="mb-3">{clip.title}</DialogTitle>
                    <Why clip={clip} open />
                  </DialogContent>
                </Dialog>
              </div>
              <Why clip={clip} className="mt-5 min-h-0 flex-1 overflow-y-auto border-t border-border pt-5 max-md:hidden" />
            </>
          )}
        </div>
      </main>
    </div>
  );
}
