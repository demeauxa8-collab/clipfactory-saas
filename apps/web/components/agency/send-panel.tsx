"use client";

import * as React from "react";
import { CopyIcon, LinkIcon, MailIcon, MessageCircleIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { Textarea } from "@/components/workspace/ui/input";
import { useAgency } from "./context";
import { copy, watchTime } from "./copy";
import type { Campaign, Channel, Clip } from "./types";

const t = copy.send;
const CHANNELS = [
  { id: "whatsapp", icon: MessageCircleIcon },
  { id: "email", icon: MailIcon },
  { id: "copy", icon: CopyIcon },
] as const;

/**
 * Everything that leaves for a client goes through here: new clips, a reminder,
 * corrected clips, a video to unlock. The message is already written; one press
 * opens the app where the agency already talks to them. The message leaves from
 * there, so the panel says what is left to do and waits for a yes.
 */
export function SendPanel({
  campaign,
  clips,
  tone,
  more = false,
  autoFocus = false,
  onSent,
}: {
  campaign: Campaign;
  clips: Clip[];
  tone: keyof typeof t.text;
  /** Other clips of this campaign are still being sorted: the message says they will follow. */
  more?: boolean;
  /** In a dialog, start on the button that opens the app: the message is already written. */
  autoFocus?: boolean;
  onSent: () => void;
}) {
  const agency = useAgency();
  const id = React.useId();
  const fieldRef = React.useRef<HTMLTextAreaElement>(null);
  const sentRef = React.useRef<HTMLButtonElement>(null);
  const openedAt = React.useRef(0);
  /** Null until edited: the ready-made message then follows the number of clips. */
  const [edited, setText] = React.useState<string | null>(null);
  const text = edited ?? t.text[tone](campaign, clips.length, watchTime(clips), more);
  const [download, setDownload] = React.useState(false);
  const [opened, setOpened] = React.useState<Channel | null>(null);
  const [refused, setRefused] = React.useState(false);
  // Where the keyboard picks up when coming back from the other app.
  React.useEffect(() => {
    if (!opened) return;
    openedAt.current = Date.now();
    sentRef.current?.focus();
  }, [opened]);
  // An Enter key held down a little long must not say « sent » before anything left.
  const confirm = () => {
    if (Date.now() - openedAt.current > 400) onSent();
  };
  const withLink = tone === "first" || tone === "again";
  // The one used last time goes first: nobody changes app for each client.
  const favourite = agency.channel ?? "whatsapp";
  const order = [...CHANNELS].sort((a, b) => Number(b.id === favourite) - Number(a.id === favourite));

  const link = () =>
    tone === "again"
      ? (agency.linkOf(campaign.id) ?? "")
      : agency.share(
          campaign.id,
          clips.map((clip) => clip.id),
          download,
        );

  const open = async (channel: Channel) => {
    const address = withLink ? link() : "";
    const message = text.includes(address) ? text.trim() : `${text.trim()}\n${address}`;
    if (channel === "whatsapp") window.open(`https://wa.me/?text=${encodeURIComponent(message)}`, "_blank", "noopener");
    if (channel === "email")
      window.open(
        `mailto:?subject=${encodeURIComponent(t.subject(clips.length))}&body=${encodeURIComponent(message)}`,
        "_self",
      );
    if (channel === "copy") {
      try {
        await navigator.clipboard.writeText(message);
      } catch {
        // No access to the clipboard: the whole message, link included, is there to copy by hand.
        setText(message);
        setRefused(true);
        requestAnimationFrame(() => fieldRef.current?.select());
        return;
      }
    }
    setRefused(false);
    agency.setChannel(channel);
    setOpened(channel);
  };

  const steps = opened
    ? [...t.steps[opened](campaign), ...(tone === "fixed" ? [t.addFiles(clips.length)] : []), t.press]
    : [];

  if (opened)
    return (
      <div>
        <div id={`${id}-then`}>
          <p className="text-[17px] leading-snug font-semibold tracking-[-0.01em]">{t.then[opened]}</p>
          <ol className="mt-3 space-y-2 text-[15px] leading-snug">
            {steps.map((step, index) => (
              <li key={step} className="flex items-baseline gap-3">
                <span className="w-4 shrink-0 text-muted-foreground">{index + 1}.</span>
                {step}
              </li>
            ))}
          </ol>
          <p className="mt-4 text-[14px] leading-relaxed text-muted-foreground">{t.thenBody}</p>
        </div>
        <Button ref={sentRef} aria-describedby={`${id}-then`} size="lg" className="mt-4 w-full" onClick={confirm}>
          {t.sent}
        </Button>
        <div className="mt-2 flex flex-wrap gap-2 [&>*]:flex-auto">
          <Button variant="outline" onClick={() => void open(opened)}>
            {t.reopen[opened]}
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              setOpened(null);
              requestAnimationFrame(() => fieldRef.current?.focus());
            }}
          >
            {t.rewrite}
          </Button>
        </div>
      </div>
    );

  return (
    <div>
      <label htmlFor={id} className="text-[13px] font-medium">
        {t.message}
      </label>
      <div className="mt-1.5 rounded-md border border-input bg-surface transition-colors duration-150 focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/30">
        <Textarea
          ref={fieldRef}
          id={id}
          value={text}
          onChange={(event) => setText(event.target.value)}
          className="min-h-20 resize-none border-0 bg-transparent focus-visible:ring-0"
        />
        {withLink ? (
          <div className="mx-3 flex items-center gap-2.5 border-t border-border py-2.5 text-[13px] leading-snug">
            <LinkIcon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
            <p className="min-w-0 flex-1">
              <span className="font-medium">{t.link(clips.length)}</span>
              <span className="block text-muted-foreground">{t.linkHint}</span>
            </p>
            <Button
              variant="link"
              size="sm"
              aria-label={t.previewLabel(campaign)}
              title={t.previewLabel(campaign)}
              onClick={() => window.open(`${link()}?apercu=1`, "_blank")}
            >
              {t.preview}
            </Button>
          </div>
        ) : null}
      </div>
      {/* Said in full and outside the message: nothing here may look like an attachment. */}
      {tone === "fixed" ? <p className="mt-3 text-[14px] leading-relaxed">{t.files(clips.length)}</p> : null}
      {refused ? (
        <p role="alert" className="mt-2 text-[13px] leading-relaxed text-destructive">
          {t.refused}
        </p>
      ) : null}
      {tone === "first" ? (
        <label className="mt-3 flex min-h-6 items-center gap-2 text-[13px] max-md:min-h-11">
          <input
            type="checkbox"
            checked={download}
            onChange={(event) => setDownload(event.target.checked)}
            className="size-4 accent-(--color-action)"
          />
          {t.download(campaign)}
        </label>
      ) : null}
      <div role="group" aria-label={t.by} className="mt-4 grid grid-cols-[auto_1fr] gap-2">
        {order.map(({ id: channel, icon: Icon }, index) => (
          <Button
            key={channel}
            size={index ? "default" : "lg"}
            variant={index ? "outline" : "default"}
            className={index ? undefined : "col-span-2"}
            autoFocus={autoFocus && index === 0}
            onClick={() => void open(channel)}
          >
            <Icon aria-hidden="true" />
            {index ? t.short[channel] : t.open[channel]}
          </Button>
        ))}
      </div>
    </div>
  );
}
