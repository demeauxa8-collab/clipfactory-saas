"use client";

import * as React from "react";
import {
  animate,
  motion,
  useDragControls,
  useMotionValue,
  useReducedMotion,
  useTransform,
  type MotionValue,
} from "motion/react";
import { VideoPlayer } from "@/components/ui/video-player";
import { Button } from "@/components/workspace/ui/button";
import { copy } from "./copy";
import type { Clip } from "./types";

export type Verdict = "yes" | "no";

/** Distance (px) or speed (px/s) that counts as a decision when the finger lifts. */
const COMMIT = 92;
const FLICK = 520;
const TILT = 5;
const tilt = (x: number) => Math.max(-TILT, Math.min(TILT, (x / 220) * TILT));

/**
 * One clip, as large as the screen allows, playing by itself. On a touch screen
 * the card follows the finger and leaves on the side of the decision; the next
 * clip is already underneath, so nothing waits for an animation.
 */
export function ClipStage({
  clip,
  next,
  labels,
  onDecide,
  mediaRef,
}: {
  clip: Clip;
  next: Clip | undefined;
  labels: { yes: string; no: string };
  /** Leave it out to turn the swipe off (while the client writes, for instance). */
  onDecide?: (verdict: Verdict, release: Release) => void;
  mediaRef: React.RefObject<HTMLVideoElement | null>;
}) {
  const reduced = useReducedMotion();
  const drag = useDragControls();
  const x = useMotionValue(0);
  const rotate = useTransform(x, (value) => (reduced ? 0 : tilt(value)));
  const yes = useTransform(x, [24, COMMIT], [0, 1]);
  const no = useTransform(x, [-COMMIT, -24], [1, 0]);
  const dragged = React.useRef(false);
  const [broken, setBroken] = React.useState(false);

  React.useEffect(() => setBroken(false), [clip.id]);

  useAutoPlay(mediaRef, broken ? null : clip.id);

  return (
    <>
      {next ? (
        <img
          src={next.poster}
          width={540}
          height={960}
          alt=""
          aria-hidden="true"
          className="absolute inset-0 size-full rounded-xl object-cover"
        />
      ) : null}
      <motion.div
        data-stage
        data-player
        drag={onDecide ? "x" : false}
        dragListener={false}
        dragControls={drag}
        dragMomentum={false}
        style={{ x, rotate, touchAction: "pan-y" }}
        onPointerDown={(event) => {
          dragged.current = false;
          const control = (event.target as HTMLElement).closest("input,button");
          if (onDecide && event.pointerType === "touch" && !control) drag.start(event);
        }}
        onDragStart={() => (dragged.current = true)}
        onDragEnd={(_, info) => {
          const far = Math.abs(info.offset.x) > COMMIT;
          const fast =
            Math.abs(info.velocity.x) > FLICK && Math.abs(info.offset.x) > 24 && info.velocity.x * info.offset.x > 0;
          if (onDecide && (far || fast)) {
            const release = { x: x.get(), velocity: info.velocity.x };
            x.jump(0);
            onDecide(info.offset.x > 0 ? "yes" : "no", release);
          } else animate(x, 0, { type: "spring", stiffness: 420, damping: 40, velocity: info.velocity.x });
        }}
        onClickCapture={(event) => {
          if (dragged.current) event.stopPropagation();
          dragged.current = false;
          // A mouse click must not leave the focus on the player: the arrows decide, they do not seek.
          if (event.detail > 0) requestAnimationFrame(() => (document.activeElement as HTMLElement | null)?.blur());
        }}
        className="relative h-full rounded-xl"
      >
        {broken ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 rounded-xl bg-(--cf-canvas) p-6 text-center text-[14px] text-(--cf-ink)">
            <p role="alert">{copy.triage.broken.title}</p>
            <Button variant="outline" className="text-foreground" onClick={() => setBroken(false)}>
              {copy.triage.broken.action}
            </Button>
          </div>
        ) : (
          <VideoPlayer
            src={clip.src}
            poster={clip.poster}
            title={clip.title}
            mediaRef={mediaRef}
            onPlaybackError={() => setBroken(true)}
            className="h-full"
          />
        )}
        {onDecide ? (
          <>
            <SwipeLabel side="left-4" opacity={yes}>
              {labels.yes}
            </SwipeLabel>
            <SwipeLabel side="right-4" opacity={no}>
              {labels.no}
            </SwipeLabel>
          </>
        ) : null}
        {next ? (
          <video key={next.id} src={next.src} preload="auto" muted className="hidden" aria-hidden="true" />
        ) : null}
      </motion.div>
    </>
  );
}

function SwipeLabel({ side, opacity, children }: { side: string; opacity: MotionValue<number>; children: string }) {
  return (
    <motion.span
      aria-hidden="true"
      style={{ opacity }}
      className={`pointer-events-none absolute top-5 ${side} z-10 rounded-md bg-action px-3 py-1.5 text-[17px] font-semibold text-action-foreground shadow-md`}
    >
      {children}
    </motion.span>
  );
}

/** Plays as soon as it can, in a loop. A browser that refuses the sound gets it muted. */
export function useAutoPlay(mediaRef: React.RefObject<HTMLVideoElement | null>, id: string | null) {
  React.useEffect(() => {
    const video = mediaRef.current;
    if (!id || !video) return;
    video.loop = true;
    const start = () =>
      void video.play().catch(() => {
        video.muted = true;
        video.play().catch(() => undefined);
      });
    if (video.readyState >= 2) start();
    else video.addEventListener("loadeddata", start, { once: true });
    return () => video.removeEventListener("loadeddata", start);
  }, [id, mediaRef]);
}

/** Where the finger let go, so the card leaves from there at that speed. */
export type Release = { x: number; velocity: number };
type Leaving = { key: number; frame: HTMLCanvasElement; to: Verdict; from: Release };

/**
 * The clip that was just decided, on its way out: the very frame that was on
 * screen, not its poster. For pointer and touch only; keys are instant.
 */
export function useLeaving(mediaRef: React.RefObject<HTMLVideoElement | null>) {
  const reduced = useReducedMotion();
  const [leaving, setLeaving] = React.useState<Leaving[]>([]);
  const count = React.useRef(0);
  const send = React.useCallback(
    (to: Verdict, from: Release = { x: 0, velocity: 0 }) => {
      const video = mediaRef.current;
      if (reduced || !video?.videoWidth) return;
      const frame = document.createElement("canvas");
      frame.width = video.videoWidth;
      frame.height = video.videoHeight;
      frame.className = "size-full rounded-xl";
      frame.getContext("2d")?.drawImage(video, 0, 0);
      count.current += 1;
      setLeaving((now) => [...now.slice(-1), { key: count.current, frame, to, from }]);
    },
    [mediaRef, reduced],
  );
  const layer = leaving.map(({ key, frame, to, from }) => {
    const out = (to === "yes" ? 1 : -1) * (Math.abs(from.x) + 180);
    return (
      <motion.div
        key={key}
        aria-hidden="true"
        ref={(node) => {
          if (node && !node.firstChild) node.append(frame);
        }}
        initial={{ opacity: 1, x: from.x, rotate: tilt(from.x) }}
        animate={{ opacity: 0, x: out, rotate: tilt(out) }}
        transition={{
          duration: 0.22,
          ease: [0.23, 1, 0.32, 1],
          x: { type: "spring", duration: 0.3, bounce: 0, velocity: from.velocity },
        }}
        onAnimationComplete={() => setLeaving((now) => now.filter((entry) => entry.key !== key))}
        className="pointer-events-none absolute inset-0 z-20"
      />
    );
  });
  return { send, layer };
}
