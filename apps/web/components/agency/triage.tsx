"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import type { Route } from "next";
import { ArrowLeftIcon, ArrowRightIcon, CheckIcon, Undo2Icon, XIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { ClipDesk, DeskProgress, TwoWays } from "./clip-desk";
import { ClipStage, useLeaving, type Release, type Verdict } from "./clip-stage";
import { useAgency } from "./context";
import { copy, watchTime } from "./copy";
import type { Step } from "./progress";
import { AgencyHeader, useShell } from "./shell";
import { sortOf } from "./todo";
import { TriageSummary } from "./triage-summary";

const t = copy.triage;

/** Clip after clip: watch, keep or set aside, and the next one is already there. */
export function Triage({ campaignId }: { campaignId: string }) {
  const agency = useAgency();
  const { setFocus, say } = useShell();
  const router = useRouter();
  const mediaRef = React.useRef<HTMLVideoElement>(null);
  const leaving = useLeaving(mediaRef);
  /** Decisions of this visit, the last one at the end: what "Annuler" walks back. */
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
  const previous = agency.clips.find((entry) => entry.id === last[last.length - 1]);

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
    if ((key === "arrowright" || key === "arrowleft") && !inPlayer) {
      event.preventDefault();
      if (!event.repeat) decide(key === "arrowright" ? "yes" : "no");
    } else if (key === "z") {
      event.preventDefault();
      undo();
    } else if (key === " " && !inPlayer && !target.closest("button,a")) {
      event.preventDefault();
      const video = mediaRef.current;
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
  };

  return (
    <div className="flex h-dvh flex-col">
      <AgencyHeader
        crumbs={[{ label: copy.nav.todo, href: agency.base }, { label: campaign.client }]}
        center={<DeskProgress {...progress} className="w-90 max-lg:w-64 max-md:hidden" />}
      >
        <Button
          variant="ghost"
          onClick={() => {
            router.push(agency.base as Route);
            if (kept + discarded) say(t.saved(left));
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
            />
            {leaving.layer}
          </>
        }
        title={clip.title}
        meta={`${watchTime([clip])} · ${clip.video}`}
      >
        <TwoWays
          no={{ label: t.discard, icon: XIcon, onPress: press("no"), keys: "ArrowLeft" }}
          yes={{ label: t.keep, icon: CheckIcon, onPress: press("yes"), keys: "ArrowRight" }}
        />
        <div className="mt-3 flex h-11 items-center gap-2 text-[13px] text-muted-foreground md:h-8">
          {previous ? (
            <>
              <Button
                variant="ghost"
                size="sm"
                className="-ml-2.5 text-foreground"
                onClick={undo}
                aria-keyshortcuts="Z"
              >
                <Undo2Icon aria-hidden="true" />
                {t.undo}
              </Button>
              <span className="min-w-0 flex-1 truncate" title={previous.title}>
                {previous.state === "kept" ? t.kept : t.discarded}
                {" : "}
                {previous.title}
              </span>
            </>
          ) : (
            <p className="flex flex-wrap items-center gap-x-4 gap-y-1 max-md:hidden pointer-coarse:hidden">
              <Key icon={ArrowLeftIcon}>{t.keys.no}</Key>
              <Key icon={ArrowRightIcon}>{t.keys.yes}</Key>
              <Key cap="Z">{t.keys.undo}</Key>
            </p>
          )}
        </div>
      </ClipDesk>
    </div>
  );
}

function Key({ icon: Icon, cap, children }: { icon?: typeof ArrowLeftIcon; cap?: string; children: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <kbd className="inline-flex size-5 items-center justify-center rounded-sm border border-border bg-surface text-[12px] text-foreground">
        {Icon ? <Icon aria-hidden="true" className="size-3" /> : cap}
      </kbd>
      {children}
    </span>
  );
}
