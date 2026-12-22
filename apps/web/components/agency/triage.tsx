"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import type { Route } from "next";
import { CheckIcon, XIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { ClipDesk, DeskProgress, StepBack, TwoWays, UnderWays } from "./clip-desk";
import { ClipStage, useLeaving, type Release, type Verdict } from "./clip-stage";
import { useAgency } from "./context";
import { copy, watchTime } from "./copy";
import type { Step } from "./progress";
import { AgencyHeader, useShell } from "./shell";
import { sortOf } from "./todo";
import { TriageSummary } from "./triage-summary";

const t = copy.triage;
/** Seconds an arrow moves by, the same as inside the player. */
const STEP = 5;

/** Clip after clip: watch, keep or set aside, and the next one is already there. */
export function Triage({ campaignId }: { campaignId: string }) {
  const agency = useAgency();
  const { setFocus, say } = useShell();
  const router = useRouter();
  const mediaRef = React.useRef<HTMLVideoElement>(null);
  const leaving = useLeaving(mediaRef);
  /** Decisions of this visit, the last one at the end: what "Clip précédent" walks back. */
  const [last, setLast] = React.useState<string[]>([]);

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

  const decide = (verdict: Verdict, release?: Release) => {
    if (!clip) return;
    if (release) leaving.send(verdict, release);
    if (verdict === "yes") agency.keep(clip.id);
    else agency.discard(clip.id);
    setLast((now) => [...now, clip.id]);
  };
  const undo = () => {
    const id = last[last.length - 1];
    if (!id) return;
    agency.reset(id);
    setLast((now) => now.slice(0, -1));
  };
  /** A click lets go of the button, so the space bar plays and pauses again. */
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
    // Inside the player, its own keys work as it announces them.
    const inPlayer = target.closest("[data-stage]");
    const video = mediaRef.current;
    if (key === t.keys.keep.toLowerCase() || key === t.keys.discard.toLowerCase()) {
      event.preventDefault();
      if (!event.repeat) decide(key === t.keys.keep.toLowerCase() ? "yes" : "no");
    } else if ((key === "arrowright" || key === "arrowleft") && !inPlayer && video?.duration) {
      event.preventDefault();
      const to = video.currentTime + (key === "arrowright" ? STEP : -STEP);
      video.currentTime = Math.max(0, Math.min(video.duration, to));
    } else if (key === "z") {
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

  const progress = {
    steps: batch.map((entry): Step =>
      entry.id === clip.id ? "current" : entry.state === "kept" ? "yes" : entry.state === "discarded" ? "no" : "todo",
    ),
    spoken: t.spoken(index + 1, batch.length, kept, discarded),
    position: t.progress(index + 1, batch.length),
    tally: kept ? t.keptSoFar(kept) : undefined,
  };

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
            // What is kept can leave right away: offered here, and still in the list afterwards.
            const send = () => router.push(`${agency.base}/send/${campaignId}` as Route);
            say(t.saved(kept, left), kept ? { label: t.sendNow(kept), run: send } : undefined);
          }}
        >
          {t.later}
        </Button>
      </AgencyHeader>
      <ClipDesk
        heading={t.heading(campaign)}
        progress={progress}
        stage={
          <>
            <ClipStage
              clip={clip}
              next={next}
              labels={{ yes: t.keep, no: t.discard }}
              onDecide={decide}
              mediaRef={mediaRef}
              speeds
            />
            {leaving.layer}
          </>
        }
        title={clip.title}
        meta={`${watchTime([clip])} · ${clip.video}`}
      >
        <TwoWays
          no={{ label: t.discard, icon: XIcon, onPress: press("no") }}
          yes={{ label: t.keep, icon: CheckIcon, onPress: press("yes") }}
          keys={[t.keys.discard, t.keys.keep]}
        />
        <UnderWays>
          {previous ? (
            <StepBack
              label={t.undo}
              said={previous.state === "kept" ? t.kept(before + 1) : t.discarded(before + 1)}
              icon={previous.state === "kept" ? CheckIcon : XIcon}
              title={previous.title}
              onPress={undo}
              shortcut="Z"
            />
          ) : (
            t.safe
          )}
        </UnderWays>
      </ClipDesk>
    </div>
  );
}
