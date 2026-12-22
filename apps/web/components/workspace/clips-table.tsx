"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { PlayIcon, ThumbsDownIcon, ThumbsUpIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { DownloadClip } from "@/components/workspace/download-clip";
import { ClipThumb } from "@/components/workspace/thumb";
import { Button } from "@/components/workspace/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/workspace/ui/table";
import { useI18n } from "@/lib/i18n/client";
import { formatClock, formatLength } from "@/lib/i18n/format";
import { clipSeconds, MANY_PASSAGES, segmentsOf, voteOf, type ClipRow, type ClipSegment, type Vote } from "@/lib/workspace/clip";
import { arriveAt, leaveFrom } from "@/lib/workspace/morph";
import { usePosters } from "@/lib/workspace/posters";

/** What the table needs to know of the video a clip comes from. */
export type ClipSource = { number: number; duration: number | null };

export function ClipsTable({
  clips,
  sources,
  query = "",
  locked,
  plan,
}: {
  clips: ClipRow[];
  sources: Record<string, ClipSource>;
  /** Kept in the clip's address, so next and previous stay in the same list. */
  query?: string;
  locked: boolean;
  plan: PaywallPlan | null;
}) {
  const { t } = useI18n();
  const router = useRouter();
  const posters = usePosters(clips.map((clip) => clip.id));

  const rows = clips.map((clip) => {
    const source = sources[clip.job_id];
    const segments = segmentsOf(clip);
    return {
      clip,
      segments,
      duration: source?.duration ?? null,
      title: clip.title || t("clip.fallbackTitle", { index: clip.idx + 1 }),
      origin: t("ws.campaign.clips.origin", { number: source?.number ?? 1, index: clip.idx + 1 }),
      edit: `${t("ws.campaign.clips.passages", { count: segments.length })} · ${formatLength(clipSeconds(clip))}`,
      href: `/app/clips/${clip.id}${query}` as Route,
      vote: voteOf(clip)?.kind ?? null,
    };
  });
  type Row = (typeof rows)[number];

  const leave = (row: Row, from: Element) =>
    leaveFrom(row.clip.id, from.closest("[data-clip]")?.querySelector("[data-ruler]"));

  const titleLink = (row: Row) => (
    <Link
      href={row.href}
      title={row.title}
      onClick={(event) => {
        event.stopPropagation();
        leave(row, event.currentTarget);
      }}
      className="line-clamp-2 rounded-sm text-[14px] leading-snug font-medium outline-none [overflow-wrap:anywhere] hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring"
    >
      {row.title}
    </Link>
  );
  const ruler = (row: Row) => (
    <ClipRuler clipId={row.clip.id} duration={row.duration} segments={row.segments} />
  );
  const watch = (row: Row, compact: boolean) => (
    <Button asChild variant="outline" size={compact ? "icon" : "sm"}>
      <Link
        href={row.href}
        aria-label={`${t("ws.campaign.clips.watch")} (${row.title})`}
        onClick={(event) => {
          event.stopPropagation();
          leave(row, event.currentTarget);
        }}
      >
        <PlayIcon aria-hidden="true" />
        {compact ? null : t("ws.campaign.clips.watch")}
      </Link>
    </Button>
  );
  const download = (row: Row) => (
    <DownloadClip clipId={row.clip.id} name={row.title} locked={locked} plan={plan} compact />
  );

  return (
    <>
      <div className="max-lg:hidden">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("ws.campaign.clips.columns.clip")}</TableHead>
              <TableHead className="w-[22%]">{t("ws.campaign.clips.columns.hook")}</TableHead>
              <TableHead className="w-[136px]">{t("ws.campaign.clips.columns.edit")}</TableHead>
              <TableHead className="w-[168px]">{t("ws.campaign.clips.columns.episode")}</TableHead>
              <TableHead className="w-[112px]">{t("ws.campaign.clips.columns.vote")}</TableHead>
              <TableHead className="w-[168px]">{t("ws.campaign.clips.columns.file")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow
                key={row.clip.id}
                data-clip
                className="cursor-pointer"
                onClick={(event) => {
                  // The paywall is portalled out of the row, but React still bubbles its clicks here.
                  if (!event.currentTarget.contains(event.target as Node)) return;
                  leave(row, event.currentTarget);
                  router.push(row.href);
                }}
              >
                <TableCell>
                  <div className="flex items-center gap-3">
                    <ClipThumb url={posters.get(row.clip.id)} className="w-10" />
                    <div className="min-w-0">
                      {titleLink(row)}
                      <span className="mt-0.5 block text-[12px] text-muted-foreground">{row.origin}</span>
                    </div>
                  </div>
                </TableCell>
                <TableCell>
                  {row.clip.hook_text ? (
                    <span className="line-clamp-2 leading-snug [overflow-wrap:anywhere]">{row.clip.hook_text}</span>
                  ) : (
                    <span className="text-muted-foreground">{t("ws.campaign.clips.noHook")}</span>
                  )}
                </TableCell>
                <TableCell>{row.edit}</TableCell>
                <TableCell>{ruler(row)}</TableCell>
                <TableCell>
                  <VoteMark vote={row.vote} />
                </TableCell>
                <TableCell onClick={(event) => event.stopPropagation()}>
                  <div className="flex items-center gap-2">
                    {watch(row, false)}
                    {download(row)}
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      <ul className="divide-y divide-border overflow-hidden rounded-md border border-border bg-surface lg:hidden">
        {rows.map((row) => (
          <li key={row.clip.id} data-clip className="flex gap-3 p-4">
            <ClipThumb url={posters.get(row.clip.id)} className="w-[60px] self-start" />
            <div className="min-w-0 flex-1">
              {titleLink(row)}
              {row.clip.hook_text ? (
                <p className="mt-1 line-clamp-2 text-[14px] leading-snug text-muted-foreground [overflow-wrap:anywhere]">
                  {row.clip.hook_text}
                </p>
              ) : null}
              <div className="mt-3">{ruler(row)}</div>
              <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-muted-foreground">
                <span>{row.origin}</span>
                <span>{row.edit}</span>
                {row.vote ? <VoteMark vote={row.vote} /> : null}
              </p>
            </div>
            <div className="flex shrink-0 flex-col gap-2">
              {watch(row, true)}
              {download(row)}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}

function VoteMark({ vote }: { vote: Vote | null }) {
  const { t } = useI18n();
  if (!vote) return <span className="text-muted-foreground">{t("ws.campaign.clips.noVote")}</span>;
  const Icon = vote === "good" ? ThumbsUpIcon : ThumbsDownIcon;
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-foreground">
      <Icon aria-hidden="true" className="size-3.5" />
      {t(vote === "good" ? "ws.campaign.counters.good" : "ws.campaign.counters.bad")}
    </span>
  );
}

/** The whole video as a line, with the passages this clip was cut from. */
function ClipRuler({
  clipId,
  duration,
  segments,
}: {
  clipId: string;
  duration: number | null;
  segments: ClipSegment[];
}) {
  const { t } = useI18n();
  const ref = React.useRef<HTMLDivElement>(null);
  React.useLayoutEffect(() => arriveAt(clipId, ref.current), [clipId]);
  if (!duration)
    return <span className="text-muted-foreground">{t("ws.campaign.clips.positionsUnknown")}</span>;
  const starts = segments.map((segment) => formatClock(segment.start)).join(", ");
  return (
    <div>
      <div
        ref={ref}
        data-ruler
        role="img"
        aria-label={t("ws.campaign.clips.positions", {
          count: segments.length,
          length: formatLength(duration),
          at: starts,
        })}
        className="relative h-1.5 w-full bg-track"
      >
        {segments.map((segment, index) => (
          <span
            key={index}
            className="absolute inset-y-0 bg-primary"
            style={{
              left: `${(segment.start / duration) * 100}%`,
              width: `max(3px, ${((segment.end - segment.start) / duration) * 100}%)`,
            }}
          />
        ))}
      </div>
      <span aria-hidden="true" className="mt-1 block truncate text-[12px] text-muted-foreground">
        {segments.length > MANY_PASSAGES
          ? t("ws.campaign.clips.span", {
              from: formatClock(Math.min(...segments.map((segment) => segment.start))),
              to: formatClock(Math.max(...segments.map((segment) => segment.end))),
            })
          : starts}
      </span>
    </div>
  );
}
