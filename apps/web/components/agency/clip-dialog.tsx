"use client";

import * as React from "react";
import { DownloadIcon } from "lucide-react";
import { VideoPlayer } from "@/components/ui/video-player";
import { Button } from "@/components/workspace/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/workspace/ui/dialog";
import { formatClock } from "@/lib/i18n/format";
import { useAutoPlay } from "./clip-stage";
import { copy, watchTime } from "./copy";
import type { Clip } from "./types";

/** Mounted with the dialog, so it starts when the dialog opens. */
function Player({ clip, mediaRef }: { clip: Clip; mediaRef: React.RefObject<HTMLVideoElement | null> }) {
  useAutoPlay(mediaRef, clip.id);
  return <VideoPlayer src={clip.src} poster={clip.poster} title={clip.title} mediaRef={mediaRef} />;
}

/**
 * A look at one clip without leaving the list. Wired to the app, the row opens
 * the clip page of the workspace, with its passages and what is said.
 */
export function ClipDialog({
  clip,
  onClose,
  action,
}: {
  clip: Clip | null;
  onClose: () => void;
  /** What can be done with it here. By default, download it. */
  action?: React.ReactNode;
}) {
  const mediaRef = React.useRef<HTMLVideoElement>(null);
  return (
    <Dialog open={clip !== null} onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent closeLabel={copy.nav.close} aria-describedby={undefined} className="md:max-w-[680px]">
        {clip ? (
          <div className="grid grid-cols-[270px_1fr] items-end gap-6 max-md:grid-cols-1">
            <div data-player className="rounded-xl max-md:mx-auto max-md:w-[min(100%,34dvh)]">
              <Player clip={clip} mediaRef={mediaRef} />
            </div>
            <div>
              <DialogTitle className="text-[20px] leading-snug">{clip.title}</DialogTitle>
              <p className="mt-2 text-[14px] leading-relaxed text-muted-foreground">
                {watchTime([clip])} · {clip.video}, {copy.triage.from(formatClock(clip.at))}
              </p>
              {clip.state === "changes" ? (
                <p className="mt-3 text-[14px] leading-relaxed">«&nbsp;{clip.note?.text}&nbsp;»</p>
              ) : null}
              <div className="mt-5">
                {action ?? (
                  <Button asChild variant="outline">
                    <a href={clip.src} download={`${clip.title}.mp4`}>
                      <DownloadIcon aria-hidden="true" />
                      {copy.campaign.download}
                    </a>
                  </Button>
                )}
              </div>
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
