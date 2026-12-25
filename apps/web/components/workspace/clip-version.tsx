"use client";

import * as React from "react";
import { CheckIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { ClipPlayer } from "@/components/workspace/clip-player";
import { DownloadClip } from "@/components/workspace/download-clip";
import { Button } from "@/components/workspace/ui/button";
import { useI18n } from "@/lib/i18n/client";
import { formatLength } from "@/lib/i18n/format";
import { openingWords, type ClipVersion } from "@/lib/workspace/clip";
import { arriveAt } from "@/lib/workspace/morph";
import { cn } from "@/lib/utils";

/** One version of the clip: the film, how it starts, and the button that keeps it. */
export function ClipVersionFilm({
  clipId,
  older,
  title,
  version,
  alone,
  kept,
  strong,
  aside,
  busy,
  locked,
  plan,
  mediaRef,
  onTime,
  onPlay,
  onKeep,
  className,
}: {
  clipId: string;
  older: boolean;
  title: string;
  version: ClipVersion;
  /** The clip has no other version. */
  alone: boolean;
  kept: boolean;
  /** Its button is the first one to press on the page. */
  strong: boolean;
  /** Another version is kept: this one steps back. */
  aside: boolean;
  busy: boolean;
  locked: boolean;
  plan: PaywallPlan | null;
  mediaRef: React.RefObject<HTMLVideoElement | null>;
  onTime: (seconds: number, duration: number) => void;
  onPlay: () => void;
  onKeep: () => void;
  className?: string;
}) {
  const { t } = useI18n();
  const frame = React.useRef<HTMLDivElement>(null);
  // The still of a list is the first film, smaller: it grows from there.
  React.useLayoutEffect(() => {
    if (version.number === 1) arriveAt(clipId, frame.current);
  }, [clipId, version.number]);
  const name = alone ? title : `${title}, ${t("ws.bench.version", { number: version.number }).toLowerCase()}`;
  return (
    <section aria-label={name} data-version={version.number} className={cn("group/film", className)}>
      <div
        ref={frame}
        className={cn(
          "rounded-lg ring-offset-2 ring-offset-background transition-[opacity,box-shadow] duration-150 ease-out",
          kept && !alone && "ring-2 ring-primary",
          aside && "opacity-55 group-focus-within/film:opacity-100 group-hover/film:opacity-100",
        )}
      >
        <ClipPlayer
          key={locked ? "marked" : "clean"}
          clipId={clipId}
          version={older ? undefined : version.number}
          title={name}
          watchOnly={locked}
          mediaRef={mediaRef}
          onTime={onTime}
          onPlay={onPlay}
        />
      </div>
      <p className="mt-3 text-[13px] text-muted-foreground">
        {alone ? null : (
          <span className="font-semibold text-foreground">
            {t("ws.bench.version", { number: version.number })}
            {" · "}
          </span>
        )}
        {formatLength(version.seconds)}
      </p>
      {/* Two lines whatever it says: both buttons stay on the same line. */}
      <p className="mt-0.5 line-clamp-2 min-h-[2lh] text-[14px] leading-snug [overflow-wrap:anywhere]">
        {version.said ? t("ws.bench.opens", { words: openingWords(version.said) }) : null}
      </p>
      <div className="mt-3 flex gap-2">
        <Button
          size="lg"
          variant={strong ? "default" : "outline"}
          aria-pressed={kept}
          aria-keyshortcuts={String(version.number)}
          disabled={busy}
          onClick={onKeep}
          className="min-w-0 flex-1 disabled:opacity-100 aria-pressed:border-primary aria-pressed:bg-primary-soft aria-pressed:text-primary"
        >
          {kept ? <CheckIcon aria-hidden="true" /> : null}
          <span className="truncate">
            {t(
              kept
                ? alone
                  ? "ws.bench.keptAlone"
                  : "ws.bench.kept"
                : alone
                  ? "ws.bench.keepAlone"
                  : aside
                    ? "ws.bench.keepInstead"
                    : "ws.bench.keep",
            )}
          </span>
          {kept ? null : (
            <kbd aria-hidden="true" className="hidden font-sans text-[12px] font-normal opacity-70 pointer-fine:inline">
              {version.number}
            </kbd>
          )}
        </Button>
        <DownloadClip
          clipId={clipId}
          version={older ? undefined : version.number}
          name={name}
          locked={locked}
          plan={plan}
          compact
          className="size-10 max-md:size-11"
        />
      </div>
    </section>
  );
}
