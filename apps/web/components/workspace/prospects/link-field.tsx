"use client";

import * as React from "react";
import { LinkIcon, XIcon } from "lucide-react";
import { NetworkMark } from "@/components/workspace/prospects/network-mark";
import { VideoThumb } from "@/components/workspace/thumb";
import { Button } from "@/components/workspace/ui/button";
import { useI18n } from "@/lib/i18n/client";
import { withScheme } from "@/lib/workspace/links";
import { isEmail, networkOf } from "@/lib/workspace/prospects";
import { youtubeId } from "@/lib/workspace/video";

/**
 * A pasted link, and at once the proof that it is the right one: the picture of the video, or the
 * mark of the network. The same field as the one that sends a video (launch-form.tsx).
 */
export function LinkField({
  id,
  label,
  example,
  of,
  value,
  error,
  describedBy,
  onChange,
  onPaste,
  className,
}: {
  id: string;
  label: string;
  example: string;
  of: "profile" | "video";
  value: string;
  /** Said right under the link it is about. */
  error?: string | null;
  describedBy?: string;
  onChange: (value: string) => void;
  onPaste?: (event: React.ClipboardEvent) => void;
  className?: string;
}) {
  const { t } = useI18n();
  // A channel is answered by e-mail, but what was pasted is not an address.
  const road = of === "profile" ? networkOf(value) : null;
  const network = road === "email" && !isEmail(value) ? null : road;
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1.5 block text-[14px] font-medium">
        {label}
      </label>
      <div className="flex items-center gap-1 rounded-full border border-input bg-background pr-1 pl-1.5 transition-colors duration-150 focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/30 has-aria-invalid:border-destructive">
        {of === "video" && youtubeId(withScheme(value)) ? (
          <VideoThumb source={withScheme(value)} className="w-16" />
        ) : network ? (
          <NetworkMark network={network} className="ml-1.5" />
        ) : (
          <LinkIcon aria-hidden="true" className="ml-1.5 size-4 shrink-0 text-muted-foreground" />
        )}
        <input
          id={id}
          inputMode="url"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy ? `${id}-error ${describedBy}` : `${id}-error`}
          value={value}
          placeholder={example}
          onPaste={onPaste}
          onChange={(event) => onChange(event.target.value)}
          // uikit-disable outline-none: the frame around it takes the focus ring
          className="h-12 min-w-0 flex-1 bg-transparent px-2 text-[16px] outline-none placeholder:text-muted-foreground"
        />
        {value ? (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("ws.launch.empty")}
            onClick={() => {
              onChange("");
              document.getElementById(id)?.focus();
            }}
            className="text-muted-foreground hover:text-foreground"
          >
            <XIcon aria-hidden="true" />
          </Button>
        ) : null}
      </div>
      <p id={`${id}-error`} role="alert" className="mt-1.5 px-1 text-[13px] text-pretty text-destructive empty:hidden">
        {error}
      </p>
    </div>
  );
}
