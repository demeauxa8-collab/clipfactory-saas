"use client";

import * as React from "react";
import { DownloadIcon } from "lucide-react";
import { VideoPlayer } from "@/components/ui/video-player";
import { Button } from "@/components/workspace/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/workspace/ui/dialog";
import { formatClock } from "@/lib/i18n/format";
import { useAutoPlay } from "./clip-stage";
import { useAgency } from "./context";
import { copy, isRefusal, isReturned, watchTime } from "./copy";
import { useReturnFocus } from "./shell";
import type { Clip } from "./types";

/** Mounted with the dialog, so it starts when the dialog opens. */
function Player({
  clip,
  from,
  mediaRef,
}: {
  clip: Clip;
  from: number;
  mediaRef: React.RefObject<HTMLVideoElement | null>;
}) {
  useAutoPlay(mediaRef, clip.id, from);
  return <VideoPlayer src={clip.src} poster={clip.poster} title={clip.title} mediaRef={mediaRef} bar="row" />;
}

/** Saves this clip alone. */
export function SaveOne({ clip }: { clip: Clip }) {
  const agency = useAgency();
  return (
    <Button asChild variant="outline">
      <a href={clip.src} download={`${clip.title}.mp4`} onClick={() => agency.markFetched([clip.id])}>
        <DownloadIcon aria-hidden="true" />
        {isReturned(clip) ? copy.campaign.downloadFirst : copy.campaign.download}
      </a>
    </Button>
  );
}

/**
 * A look at one clip without leaving the list. Wired to the app, the row opens
 * the clip page of the workspace, with its passages and what is said.
 */
export function ClipDialog({
  clip,
  from = 0,
  onClose,
  action,
}: {
  clip: Clip | null;
  /** The second to start at: the one the client talks about. */
  from?: number;
  onClose: () => void;
  /** What can be done with it here. By default, download it. */
  action?: React.ReactNode;
}) {
  const mediaRef = React.useRef<HTMLVideoElement>(null);
  const { remember, giveBack } = useReturnFocus();
  return (
    <Dialog open={clip !== null} onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent
        closeLabel={copy.nav.close}
        aria-describedby={undefined}
        onOpenAutoFocus={remember}
        onCloseAutoFocus={giveBack}
        className="md:max-w-[720px]"
      >
        {clip ? (
          <div className="grid grid-cols-[min(320px,56dvh)_1fr] items-end gap-6 max-md:grid-cols-1">
            <div data-player className="rounded-xl max-md:mx-auto max-md:w-[min(100%,34dvh)]">
              <Player clip={clip} from={from} mediaRef={mediaRef} />
            </div>
            <div>
              <DialogTitle className="text-[20px] leading-snug">{clip.title}</DialogTitle>
              <p className="mt-2 text-[14px] leading-relaxed text-muted-foreground">
                {watchTime([clip])} · {clip.video}, {copy.triage.from(formatClock(clip.at))}
              </p>
              {clip.state === "changes" && !isRefusal(clip.note?.text ?? "") ? (
                <p className="mt-3 text-[14px] leading-relaxed">«&nbsp;{clip.note?.text}&nbsp;»</p>
              ) : null}
              {isReturned(clip) ? <p className="mt-3 text-[14px] leading-relaxed">{copy.campaign.elsewhere}</p> : null}
              <div className="mt-5">{action ?? <SaveOne clip={clip} />}</div>
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
