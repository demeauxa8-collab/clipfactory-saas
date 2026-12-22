import { cn } from "@/lib/utils";
import type { Clip } from "./types";

/** The picture of a clip, 9:16: people recognise a client faster than they read its name. */
export function ClipFrame({ clip, className }: { clip: Pick<Clip, "poster">; className?: string }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- signed, short-lived addresses: nothing to optimise twice
    <img
      src={clip.poster}
      alt=""
      loading="lazy"
      decoding="async"
      className={cn("aspect-[9/16] rounded-sm bg-muted object-cover ring-1 ring-foreground/10", className)}
    />
  );
}

/** Up to three clips of a campaign, slightly apart, the first one on top. */
export function ClipStack({ clips, size }: { clips: Clip[]; size: "sm" | "lg" }) {
  const shown = clips.slice(0, 3);
  // Same width for both sizes, so the words of every row start on one line.
  const [width, step] = size === "lg" ? [60, 14] : [36, 26];
  return (
    <span
      aria-hidden="true"
      className="relative block shrink-0"
      style={{ width: width + step * 2, height: (width * 16) / 9 }}
    >
      {shown.map((clip, index) => (
        <span
          key={clip.id}
          className="absolute top-0 rounded-sm"
          style={{ left: index * step, width, zIndex: 3 - index }}
        >
          <ClipFrame
            clip={clip}
            className={cn("w-full ring-2 ring-surface", size === "lg" && ["", "brightness-75", "brightness-50"][index])}
          />
        </span>
      ))}
    </span>
  );
}
