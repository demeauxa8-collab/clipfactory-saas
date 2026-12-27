"use client";

import * as React from "react";
import { FilmIcon } from "lucide-react";
import { youtubeId } from "@/lib/workspace/video";
import { cn } from "@/lib/utils";

/** YouTube answers a missing picture with this 120-pixel placeholder. */
const YOUTUBE_PLACEHOLDER_WIDTH = 120;

/**
 * A still next to a title. The box keeps its size while the picture loads and
 * when there is none, so a list never moves. The title beside it says what it
 * shows: the picture is decorative.
 */
function Thumb({ src, className, minWidth = 1 }: { src: string | null; className: string; minWidth?: number }) {
  const [failed, setFailed] = React.useState<string | null>(null);
  const shown = src && failed !== src ? src : null;
  const check = (image: HTMLImageElement | null) => {
    // Also covers a picture that settled before React was there to listen.
    if (image?.complete && image.naturalWidth < minWidth) setFailed(image.getAttribute("src"));
  };
  return (
    <span
      aria-hidden="true"
      className={cn(
        "relative flex shrink-0 items-center justify-center overflow-hidden rounded-sm bg-track text-muted-foreground",
        className,
      )}
    >
      {shown ? (
        // Signed or third-party file, already small; the box around it keeps the size.
        // eslint-disable-next-line @next/next/no-img-element -- uikit-disable img-no-dimensions: sized by its box
        <img
          key={shown}
          ref={check}
          src={shown}
          alt=""
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onLoad={(event) => check(event.currentTarget)}
          onError={() => setFailed(shown)}
          className="absolute inset-0 size-full object-cover"
        />
      ) : (
        <FilmIcon className="size-4" />
      )}
    </span>
  );
}

export function ClipThumb({ url, className }: { url: string | null | undefined; className: string }) {
  return <Thumb src={url ?? null} className={cn("aspect-[9/16]", className)} />;
}

/**
 * A clip made twice shows both versions until one is chosen: the other waits behind.
 * The room it takes stays, so nothing changes size once the choice is made.
 */
export function Pile({
  twice,
  open,
  other,
  children,
}: {
  twice: boolean;
  open: boolean;
  /** The still of the version behind. */
  other: string | null | undefined;
  children: React.ReactNode;
}) {
  if (!twice) return children;
  return (
    <span className="relative block pt-2 pr-2">
      {open ? (
        <ClipThumb
          url={other}
          className="absolute! top-0 right-0 bottom-2 left-2 aspect-auto rounded-(--radius-clip) opacity-60 transition-[translate,opacity] duration-200 ease-out group-hover/clip:translate-x-1 group-hover/clip:-translate-y-1 group-hover/clip:opacity-100 motion-reduce:transition-none"
        />
      ) : null}
      <span className={cn("relative block rounded-(--radius-clip)", open && "ring-2 ring-background")}>{children}</span>
    </span>
  );
}

/** YouTube's own thumbnail, fetched by the browser without saying where from. */
export function VideoThumb({ source, className }: { source: string; className: string }) {
  const id = youtubeId(source);
  return (
    <Thumb
      src={id ? `https://i.ytimg.com/vi/${id}/mqdefault.jpg` : null}
      minWidth={YOUTUBE_PLACEHOLDER_WIDTH + 1}
      className={cn("aspect-video", className)}
    />
  );
}
