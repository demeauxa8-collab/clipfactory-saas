"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { CheckIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { DownloadClip } from "@/components/workspace/download-clip";
import { Badge } from "@/components/workspace/parts";
import { ClipThumb, Pile } from "@/components/workspace/thumb";
import { useI18n } from "@/lib/i18n/client";
import { formatLength } from "@/lib/i18n/format";
import { clipSeconds, decisionOf, type ClipRow } from "@/lib/workspace/clip";
import { arriveAt, leaveFrom } from "@/lib/workspace/morph";
import { usePosters } from "@/lib/workspace/posters";
import { cn } from "@/lib/utils";

/** The clips as the films they are, each with what its owner decided about it. */
export function ClipWall({
  clips,
  videos,
  query = "",
  locked,
  plan,
}: {
  clips: ClipRow[];
  /** Name of the video each clip comes from; left out when they all come from the same one. */
  videos?: Record<string, string>;
  /** Kept in the clip's address, so next and previous stay in the same list. */
  query?: string;
  locked: boolean;
  plan: PaywallPlan | null;
}) {
  const { t } = useI18n();
  const posters = usePosters(clips.map((clip) => clip.id));
  const decisions = clips.map(decisionOf);
  // While nothing is decided, "to choose" under every clip says nothing.
  const begun = decisions.some((decision) => decision.kept !== null || decision.refused);
  return (
    <ul className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-x-5 gap-y-8 max-md:grid-cols-2 max-md:gap-x-3 max-md:gap-y-6">
      {clips.map((clip, index) => {
        const title = clip.title || t("clip.fallbackTitle", { index: clip.idx + 1 });
        const { kept, refused } = decisions[index]!;
        const alone = clip.second_version === null;
        return (
          <li key={clip.id} data-clip className="group group/clip relative">
            <Pile twice={!alone} open={kept === null && !refused} other={posters.get(clip.id)?.other}>
              <Poster
                clipId={clip.id}
                url={posters.get(clip.id)?.shown}
                length={formatLength(clipSeconds(clip))}
                dimmed={refused}
              />
            </Pile>
            <div className={cn("mt-2.5 flex min-h-8 items-center gap-2 max-md:min-h-11", !begun && "hidden")}>
              <span className="min-w-0 flex-1 text-[13px]">
                {refused ? (
                  <span className="text-muted-foreground">{t("ws.campaign.clips.refused")}</span>
                ) : kept ? (
                  <span className="flex items-center gap-1.5 font-medium">
                    <CheckIcon aria-hidden="true" className="size-4 shrink-0 text-ok" />
                    <span className="leading-tight">
                      {alone ? t("ws.campaign.clips.kept") : t("ws.campaign.clips.keptVersion", { number: kept })}
                    </span>
                  </span>
                ) : (
                  <Badge tone="active">{t("ws.campaign.clips.open")}</Badge>
                )}
              </span>
              {kept ? (
                <span className="relative z-10">
                  <DownloadClip clipId={clip.id} name={title} locked={locked} plan={plan} compact />
                </span>
              ) : null}
            </div>
            <Link
              href={`/app/clips/${clip.id}${query}` as Route}
              title={title}
              onClick={(event) =>
                leaveFrom(clip.id, event.currentTarget.closest("[data-clip]")?.querySelector("[data-poster]"))
              }
              // The whole card opens the clip; the download stays above it.
              className={cn(
                "line-clamp-2 text-[14px] leading-snug font-medium outline-none [overflow-wrap:anywhere] after:absolute after:inset-0 after:rounded-(--radius-clip) group-hover:underline group-hover:underline-offset-4 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-offset-4 focus-visible:after:ring-offset-background",
                begun ? "mt-1" : "mt-2.5",
              )}
            >
              {title}
            </Link>
            {videos?.[clip.job_id] ? (
              <p className="mt-0.5 truncate text-[13px] text-muted-foreground">{videos[clip.job_id]}</p>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

function Poster({
  clipId,
  url,
  length,
  dimmed,
}: {
  clipId: string;
  url: string | null | undefined;
  length: string;
  dimmed: boolean;
}) {
  const ref = React.useRef<HTMLDivElement>(null);
  React.useLayoutEffect(() => arriveAt(clipId, ref.current), [clipId]);
  return (
    <div
      ref={ref}
      data-poster
      className={cn("relative transition-opacity duration-150 ease-out", dimmed && "opacity-45 group-hover:opacity-80")}
    >
      <ClipThumb url={url} className="w-full rounded-(--radius-clip)" />
      <span className="absolute bottom-2 left-2 rounded-sm bg-film/90 px-1.5 py-0.5 text-[12px] font-medium text-film-foreground tabular-nums">
        {length}
      </span>
    </div>
  );
}
