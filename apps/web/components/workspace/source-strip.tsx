"use client";

import * as React from "react";
import { useI18n } from "@/lib/i18n/client";
import { formatClock, formatLength } from "@/lib/i18n/format";
import type { ClipSegment } from "@/lib/workspace/clip";
import { arriveAt } from "@/lib/workspace/morph";
import { cn } from "@/lib/utils";

/** Share of the strip given to the edit: 45 seconds next to an hour of video. */
const EDIT_WIDTH = 46;

/**
 * The whole video as a line; the passages of this clip on it; and where each
 * one lands in the edit. Below 768px the edit takes the full width.
 */
export function SourceStrip({
  clipId,
  segments,
  others,
  duration,
  clipLength,
  active,
  playhead,
  onSeek,
}: {
  clipId: string;
  segments: ClipSegment[];
  /** Passages used by the other clips of the same video. */
  others: ClipSegment[];
  duration: number | null;
  clipLength: number;
  active: number | null;
  /** Second of the source being played, null before playback. */
  playhead: number | null;
  onSeek: (index: number) => void;
}) {
  const { t } = useI18n();
  const laneRef = React.useRef<HTMLDivElement>(null);
  React.useLayoutEffect(() => arriveAt(clipId, laneRef.current), [clipId]);

  const total = segments.reduce((sum, segment) => sum + (segment.end - segment.start), 0) || 1;
  const blocks = segments.map((segment, index) => {
    const before = segments.slice(0, index).reduce((sum, s) => sum + (s.end - s.start), 0);
    return {
      segment,
      left: (before / total) * 100,
      width: ((segment.end - segment.start) / total) * 100,
    };
  });
  const percent = (seconds: number) => (duration ? Math.min(100, (seconds / duration) * 100) : 0);

  const projection = (editLeft: number, editWidth: number, className: string) => (
    <svg
      aria-hidden="true"
      viewBox="0 0 100 40"
      preserveAspectRatio="none"
      className={cn("h-8 w-full fill-primary/10 stroke-primary/25", className)}
    >
      {blocks.map(({ segment, left, width }, index) => {
        const from = editLeft + (left * editWidth) / 100;
        const to = from + (width * editWidth) / 100;
        return (
          <polygon
            key={index}
            points={`${percent(segment.start)},0 ${percent(segment.end) + 0.3},0 ${to - 0.2},40 ${from + 0.2},40`}
            strokeWidth="1"
            vectorEffect="non-scaling-stroke"
            className={cn("transition-[fill] duration-150", active === index && "fill-primary/25")}
          />
        );
      })}
    </svg>
  );

  return (
    <div>
      {duration ? (
        <>
          <div
            ref={laneRef}
            data-strip
            role="img"
            aria-label={`${t("ws.bench.stripLabel")} : ${segments
              .map((segment) => `${formatClock(segment.start)} – ${formatClock(segment.end)}`)
              .join(", ")}`}
            className="relative h-5 bg-track"
          >
            {others.map((segment, index) => (
              <span
                key={index}
                className="absolute inset-y-1 bg-tick"
                style={{
                  left: `${percent(segment.start)}%`,
                  width: `max(3px, ${percent(segment.end - segment.start)}%)`,
                }}
              />
            ))}
            {segments.map((segment, index) => (
              <span
                key={index}
                className="absolute inset-y-0 bg-primary"
                style={{
                  left: `${percent(segment.start)}%`,
                  width: `max(4px, ${percent(segment.end - segment.start)}%)`,
                }}
              />
            ))}
            {playhead !== null ? (
              <span
                className="absolute -inset-y-1 w-0.5 -translate-x-1/2 bg-foreground"
                style={{ left: `${percent(playhead)}%` }}
              />
            ) : null}
          </div>
          {projection(50 - EDIT_WIDTH / 2, EDIT_WIDTH, "max-md:hidden")}
          {projection(0, 100, "md:hidden")}
        </>
      ) : (
        <p className="mb-3 text-[14px] text-muted-foreground">{t("ws.bench.stripUnknown")}</p>
      )}

      <div className="relative">
        <div className="mx-auto flex gap-0.5 md:w-[46%]">
          {blocks.map(({ segment, width }, index) => (
            <button
              key={index}
              type="button"
              onClick={() => onSeek(index)}
              aria-label={`${t("ws.bench.playFrom")} : ${formatClock(segment.start)} – ${formatClock(segment.end)}, ${formatLength(segment.end - segment.start)}`}
              className={cn(
                "@container flex h-9 min-w-0 items-center justify-center rounded-sm bg-primary text-[12px] font-semibold whitespace-nowrap text-primary-foreground outline-none transition-colors duration-150 hover:bg-primary/85 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-surface max-md:h-11",
                // One passage is always the one playing: nothing to point out.
                active === index && blocks.length > 1 && "shadow-[inset_0_-4px_0_var(--color-foreground)]",
              )}
              style={{ flex: `${width} 1 0` }}
            >
              <span className="hidden @[96px]:inline">{formatClock(segment.start)}&nbsp;·&nbsp;</span>
              <span className="hidden @[28px]:inline">{formatLength(segment.end - segment.start)}</span>
            </button>
          ))}
        </div>
        <p className="text-[13px] text-muted-foreground max-md:mt-2 md:absolute md:top-1/2 md:left-[calc(73%+12px)] md:-translate-y-1/2">
          {t("ws.bench.edited", { length: formatLength(clipLength) })}
        </p>
      </div>
    </div>
  );
}
