"use client";

import Link from "next/link";
import type { Route } from "next";
import { CheckIcon } from "lucide-react";
import { ClipThumb } from "@/components/workspace/thumb";
import { useI18n } from "@/lib/i18n/client";
import { decisionOf, type ClipRow, type Decision } from "@/lib/workspace/clip";
import { usePosters } from "@/lib/workspace/posters";
import { cn } from "@/lib/utils";

/**
 * The clips of the video in the order they came, and what was decided about each. It never
 * moves: the next one to choose is always found at the same place.
 * After @uikit/review-queue.
 */
export function ClipList({
  clips,
  current,
  decision,
}: {
  clips: ClipRow[];
  current: string;
  /** What was just decided about the current one, before the server says so. */
  decision: Decision;
}) {
  const { t } = useI18n();
  const posters = usePosters(clips.map((clip) => clip.id));
  const rows = clips.map((clip) => ({ clip, ...(clip.id === current ? decision : decisionOf(clip)) }));
  const kept = rows.filter((row) => row.kept !== null).length;
  const open = rows.filter((row) => row.kept === null && !row.refused).length;
  return (
    <section aria-labelledby="bench-clips">
      <h2 id="bench-clips" className="flex flex-wrap items-baseline justify-between gap-x-3 text-[13px] font-semibold">
        {t("ws.bench.clips")}
        <span className="font-normal text-muted-foreground tabular-nums">
          {open > 0 ? t("ws.bench.clipsLeft", { count: open }) : t("ws.bench.clipsKept", { count: kept })}
        </span>
      </h2>
      <ol className="mt-2 -mx-2">
        {rows.map(({ clip, kept: version, refused }) => (
          <li key={clip.id}>
            <Link
              href={`/app/clips/${clip.id}` as Route}
              aria-current={clip.id === current ? "page" : undefined}
              className="flex items-center gap-3 rounded-md px-2 py-1.5 text-[14px] outline-none transition-colors duration-150 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring aria-[current=page]:bg-muted"
            >
              <ClipThumb url={posters.get(clip.id)?.shown} className={cn("w-7", refused && "opacity-45")} />
              <span className={cn("min-w-0 flex-1 truncate", refused && "text-muted-foreground")}>
                {clip.title || t("clip.fallbackTitle", { index: clip.idx + 1 })}
              </span>
              <span className="flex shrink-0 items-center gap-1 text-[13px] text-muted-foreground">
                {version !== null ? <CheckIcon aria-hidden="true" className="size-3.5 text-ok" /> : null}
                {refused
                  ? t("ws.campaign.clips.refused")
                  : version === null
                    ? t("ws.campaign.clips.open")
                    : clip.second_version === null
                      ? t("ws.campaign.clips.kept")
                      : t("ws.bench.version", { number: version })}
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </section>
  );
}
