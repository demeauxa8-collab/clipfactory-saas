"use client";

import * as React from "react";
import { ChevronRightIcon, CopyIcon, MailIcon, MessageCircleIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { Textarea } from "@/components/workspace/ui/input";
import { useAgency } from "./context";
import { copy, watchTime } from "./copy";
import type { Campaign, Channel, Clip } from "./types";

const CHANNELS = [
  { id: "whatsapp", icon: MessageCircleIcon, label: copy.send.whatsapp },
  { id: "email", icon: MailIcon, label: copy.send.email },
  { id: "copy", icon: CopyIcon, label: copy.send.copy },
] as const;

/**
 * Everything that leaves for a client goes through here: new clips, a reminder,
 * a video to unlock. The message is already written; one press creates the link
 * and opens the app where the agency already talks to them.
 */
export function SendPanel({
  campaign,
  clips,
  tone,
  autoFocus = false,
  onSent,
}: {
  campaign: Campaign;
  clips: Clip[];
  tone: "first" | "again" | "unlock";
  /** In a dialog, start on the button that sends: the message is already written. */
  autoFocus?: boolean;
  onSent: (channel: Channel) => void;
}) {
  const agency = useAgency();
  const id = React.useId();
  const time = watchTime(clips);
  const [text, setText] = React.useState(() =>
    tone === "unlock" ? copy.send.unlock(campaign) : copy.send[tone](campaign, clips.length, time),
  );
  const withLink = tone !== "unlock";
  // The one used last time goes first: nobody changes app for each client.
  const favourite = agency.channel ?? "whatsapp";
  const order = [...CHANNELS].sort((a, b) => Number(b.id === favourite) - Number(a.id === favourite));

  const send = (channel: Channel) => {
    const link = withLink
      ? tone === "again"
        ? (agency.linkOf(campaign.id) ?? "")
        : agency.share(
            campaign.id,
            clips.map((clip) => clip.id),
          )
      : "";
    const message = [text.trim(), link].filter(Boolean).join("\n");
    if (channel === "whatsapp") window.open(`https://wa.me/?text=${encodeURIComponent(message)}`, "_blank", "noopener");
    if (channel === "email")
      window.open(
        `mailto:?subject=${encodeURIComponent(copy.send.subject(clips.length))}&body=${encodeURIComponent(message)}`,
        "_self",
      );
    if (channel === "copy") void navigator.clipboard?.writeText(message).catch(() => undefined);
    agency.setChannel(channel);
    onSent(channel);
  };

  return (
    <div>
      <label htmlFor={id} className="text-[13px] font-medium">
        {copy.send.message}
      </label>
      <Textarea id={id} value={text} onChange={(event) => setText(event.target.value)} className="mt-1.5 min-h-20" />
      {withLink ? (
        <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">{copy.send.how(campaign)}</p>
      ) : null}
      <div role="group" aria-label={copy.send.by} className="mt-4 grid grid-cols-2 gap-2">
        {order.map(({ id: channel, icon: Icon, label }, index) => (
          <Button
            key={channel}
            size="lg"
            variant={index ? "outline" : "default"}
            className={index ? undefined : "col-span-2"}
            autoFocus={autoFocus && index === 0}
            onClick={() => send(channel)}
          >
            <Icon aria-hidden="true" />
            {index ? label : copy.send.via(label)}
          </Button>
        ))}
      </div>
      {withLink && tone !== "again" ? (
        <details className="group mt-4 text-[13px]">
          <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring max-md:py-3">
            <ChevronRightIcon
              aria-hidden="true"
              className="size-3.5 transition-transform duration-150 group-open:rotate-90"
            />
            {copy.send.options}
          </summary>
          <div className="mt-2 space-y-2 pl-4.5">
            <label className="flex min-h-6 items-center gap-2 max-md:min-h-11">
              <input type="checkbox" className="size-4 accent-(--color-action)" />
              {copy.send.download(campaign)}
            </label>
            <p className="text-muted-foreground">{copy.send.valid}</p>
          </div>
        </details>
      ) : null}
    </div>
  );
}
