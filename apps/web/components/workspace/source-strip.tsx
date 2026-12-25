"use client";

import * as React from "react";
import { ExternalLinkIcon } from "lucide-react";
import { useI18n } from "@/lib/i18n/client";
import { formatClock, formatLength, formatPassage } from "@/lib/i18n/format";
import { lengthOf, MANY_PASSAGES, type ClipSegment } from "@/lib/workspace/clip";
import { sourceUrlAt, youtubeId } from "@/lib/workspace/video";
import { cn } from "@/lib/utils";

/** Share of the strip given to the edit: 45 seconds next to an hour of video. */
const EDIT_WIDTH = 46;
/** Below this share of the edit, a block is too narrow to read or to press. */
const MIN_SHARE = 0.12;

/**
 * The whole video as a line; the passages of this clip on it; and where each
 * one lands in the edit. Below 768px the edit takes the full width.
 * A montage of many short passages gets blocks of a minimum width instead.
 */
export function SourceStrip({
  source,
  segments,
  others,
  duration,
  clipLength,
  active,
  playhead,
  onSeek,
}: {
  /** Address of the video: a passage opens there. */
  source: string;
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
  const { t, locale } = useI18n();
  const [pointed, setPointed] = React.useState<number | null>(null);

  const played = segments.map((segment) => segment.end - segment.start);
  const total = lengthOf(segments) || 1;
  const dense =
    segments.length > MANY_PASSAGES ||
    (segments.length > 1 && played.some((seconds) => seconds / total < MIN_SHARE));
  const shown = dense ? (pointed ?? active ?? 0) : active;
  const blocks = segments.map((segment, index) => {
    return {
      segment,
      left: (lengthOf(segments.slice(0, index)) / total) * 100,
      width: ((played[index] ?? 0) / total) * 100,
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
                className={cn(
                  "absolute inset-y-0 bg-primary",
                  dense && shown === index && "z-10 -inset-y-1 outline-2 outline-surface",
                )}
                style={{
                  left: `${percent(segment.start)}%`,
                  width: `max(4px, ${percent(segment.end - segment.start)}%)`,
                }}
              />
            ))}
            {playhead !== null ? (
              <span
                className="absolute -inset-y-1 z-20 w-0.5 -translate-x-1/2 bg-foreground"
                style={{ left: `${percent(playhead)}%` }}
              />
            ) : null}
          </div>
          {dense ? null : (
            <>
              {projection(50 - EDIT_WIDTH / 2, EDIT_WIDTH, "max-md:hidden")}
              {projection(0, 100, "md:hidden")}
            </>
          )}
        </>
      ) : (
        <p className="mb-3 text-[14px] text-muted-foreground">{t("ws.bench.stripUnknown")}</p>
      )}

      {dense ? (
        <DenseEdit
          segments={segments}
          played={played}
          percent={duration ? percent : null}
          shown={shown ?? 0}
          active={active}
          onPoint={setPointed}
          onSeek={onSeek}
          label={(index) =>
            t("ws.bench.passageAt", {
              number: index + 1,
              total: segments.length,
              at: formatClock(segments[index]!.start),
              length: formatPassage(segments[index]!.end - segments[index]!.start, locale),
            })
          }
          link={(index) => (youtubeId(source) ? sourceUrlAt(source, segments[index]!.start) : null)}
          clipLength={clipLength}
        />
      ) : (
        <div className="relative">
          <div className="mx-auto flex gap-0.5 md:w-[46%]">
            {blocks.map(({ segment, width }, index) => (
              <button
                key={index}
                type="button"
                onClick={() => onSeek(index)}
                aria-label={`${t("ws.bench.playFrom")} : ${formatClock(segment.start)} – ${formatClock(segment.end)}, ${formatLength(segment.end - segment.start)}`}
                className={cn(
                  "@container flex h-9 min-w-0 items-center justify-center rounded-sm bg-primary text-[12px] font-semibold whitespace-nowrap text-primary-foreground outline-none transition-colors duration-150 hover:bg-primary-hover focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-surface max-md:h-11",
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
      )}
    </div>
  );
}

/**
 * The edit of a montage with many passages, in the order of the clip. Every
 * block keeps a width that can be read and pressed, and shows where it comes
 * from in the video; the row wraps when it has to. Only the passage pointed at
 * (or playing) is tied to the video above: fourteen ties would hide each other.
 */
function DenseEdit({
  segments,
  played,
  percent,
  shown,
  active,
  onPoint,
  onSeek,
  label,
  link,
  clipLength,
}: {
  segments: ClipSegment[];
  played: number[];
  percent: ((seconds: number) => number) | null;
  shown: number;
  active: number | null;
  onPoint: (index: number | null) => void;
  onSeek: (index: number) => void;
  label: (index: number) => string;
  /** The passage in the video itself. */
  link: (index: number) => string | null;
  clipLength: number;
}) {
  const { t } = useI18n();
  const listRef = React.useRef<HTMLOListElement>(null);
  const [tie, setTie] = React.useState<{ left: number; right: number; width: number } | null>(null);

  React.useLayoutEffect(() => {
    const list = listRef.current;
    if (!list) return;
    const measure = () => {
      const block = list.children[shown] as HTMLElement | undefined;
      // On the second row, the tie would cross the first one.
      setTie(
        block && block.offsetTop === (list.firstElementChild as HTMLElement).offsetTop
          ? { left: block.offsetLeft, right: block.offsetLeft + block.offsetWidth, width: list.offsetWidth }
          : null,
      );
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(list);
    return () => observer.disconnect();
  }, [shown]);

  const segment = segments[shown];
  const href = link(shown);
  const long = segments.some((entry) => entry.start >= 3600);

  return (
    <>
      {percent ? (
        <svg
          aria-hidden="true"
          viewBox={`0 0 ${tie?.width ?? 100} 32`}
          preserveAspectRatio="none"
          className="h-8 w-full fill-primary/20 stroke-primary/40"
        >
          {tie && segment ? (
            <polygon
              points={`${(percent(segment.start) / 100) * tie.width},0 ${(percent(segment.end) / 100) * tie.width + 3},0 ${tie.right},32 ${tie.left},32`}
              strokeWidth="1"
              vectorEffect="non-scaling-stroke"
            />
          ) : null}
        </svg>
      ) : null}
      <ol
        ref={listRef}
        aria-label={t("ws.bench.order")}
        className="relative flex flex-wrap gap-0.5"
        onPointerLeave={() => onPoint(null)}
      >
        {segments.map((entry, index) => (
          <li
            key={index}
            style={{ flex: `${played[index] ?? 1} 1 ${long ? 56 : 46}px` }}
            className={cn("flex min-w-0", segments.length > MANY_PASSAGES && "max-md:max-w-[25%]")}
          >
            <button
              type="button"
              onClick={() => onSeek(index)}
              onPointerEnter={(event) => event.pointerType === "mouse" && onPoint(index)}
              onFocus={(event) => event.currentTarget.matches(":focus-visible") && onPoint(index)}
              onBlur={() => onPoint(null)}
              aria-label={`${t("ws.bench.playFrom")} : ${label(index)}`}
              aria-current={active === index ? "true" : undefined}
              className={cn(
                "flex h-11 w-full items-center justify-center rounded-sm bg-primary text-[12px] font-semibold whitespace-nowrap text-primary-foreground outline-none transition-colors duration-150 hover:bg-primary-hover focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-surface",
                active === index && "shadow-[inset_0_-4px_0_var(--color-foreground)]",
              )}
            >
              {formatClock(entry.start)}
            </button>
          </li>
        ))}
      </ol>
      <p className="mt-3 flex flex-wrap justify-between gap-x-6 gap-y-1 text-[13px] text-muted-foreground max-md:min-h-[60px]">
        <span className="inline-flex items-center gap-1.5 text-foreground tabular-nums">
          {label(shown)}
          {href && segment ? (
            <a
              href={href}
              target="_blank"
              rel="noreferrer"
              aria-label={t("ws.bench.onYoutube", { at: formatClock(segment.start) })}
              title={t("ws.bench.onYoutube", { at: formatClock(segment.start) })}
              className="rounded-sm p-1 text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring max-md:p-3"
            >
              <ExternalLinkIcon aria-hidden="true" className="size-3.5" />
            </a>
          ) : null}
        </span>
        <span>
          {t("ws.bench.order")}, {formatLength(clipLength)}
        </span>
      </p>
    </>
  );
}
