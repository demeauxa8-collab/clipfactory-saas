"use client";

import * as React from "react";
import { CheckIcon, XIcon } from "lucide-react";
import { TwoWays } from "@/components/agency/clip-desk";
import { ClipStage } from "@/components/agency/clip-stage";
import { useAgency } from "@/components/agency/context";
import { copy, watchTime } from "@/components/agency/copy";
import { ReasonPad } from "@/components/agency/reason-pad";
import type { ReasonCode } from "@/components/agency/reasons";
import { useReturnFocus } from "@/components/agency/shell";
import type { Clip } from "@/components/agency/types";
import { Why } from "@/components/agency/why";
import { Dialog, DialogContent, DialogTitle } from "@/components/workspace/ui/dialog";
import { formatClock } from "@/lib/i18n/format";

const t = copy.triage;

/** One clip, large, over the sheet or the list: watch it, read why it exists, decide. */
export function ClipViewer({
  clip,
  onKeep,
  onDiscard,
  onClose,
}: {
  clip: Clip | null;
  onKeep: (clip: Clip) => void;
  onDiscard: (clip: Clip, reason: ReasonCode | undefined) => void;
  onClose: () => void;
}) {
  const agency = useAgency();
  const mediaRef = React.useRef<HTMLVideoElement>(null);
  const [asking, setAsking] = React.useState(false);
  const { remember, giveBack } = useReturnFocus();
  React.useEffect(() => setAsking(false), [clip?.id]);
  const campaign = agency.campaigns.find((entry) => entry.id === clip?.campaignId);

  return (
    <Dialog open={clip !== null} onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent
        closeLabel={copy.nav.close}
        aria-describedby={undefined}
        onOpenAutoFocus={remember}
        onCloseAutoFocus={giveBack}
        className="md:max-w-[760px]"
      >
        {clip && campaign ? (
          <div className="grid grid-cols-[min(320px,56dvh)_1fr] items-start gap-6 max-md:grid-cols-1 max-md:gap-3">
            <div className="relative aspect-[9/16] max-md:mx-auto max-md:w-[min(100%,38dvh)]">
              <ClipStage
                clip={clip}
                next={undefined}
                labels={{ yes: t.keep, no: t.discard }}
                mediaRef={mediaRef}
                speeds
              />
            </div>
            <div className="min-w-0">
              <DialogTitle className="text-[20px] leading-snug max-md:text-[16px]">{clip.title}</DialogTitle>
              <p className="mt-2 text-[14px] leading-relaxed text-muted-foreground max-md:hidden">
                {watchTime([clip])} · {clip.video}, {t.from(formatClock(clip.at))}
              </p>
              {asking ? (
                <ReasonPad
                  columns={1}
                  dense
                  className="mt-4"
                  note={copy.reason.goes(campaign)}
                  onCancel={() => setAsking(false)}
                  onPick={(reason) => onDiscard(clip, reason)}
                />
              ) : (
                <>
                  <TwoWays
                    no={{ label: t.discard, icon: XIcon, onPress: () => setAsking(true) }}
                    yes={{ label: t.keep, icon: CheckIcon, onPress: () => onKeep(clip) }}
                  />
                  <Why clip={clip} className="mt-5 border-t border-border pt-4" />
                </>
              )}
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
