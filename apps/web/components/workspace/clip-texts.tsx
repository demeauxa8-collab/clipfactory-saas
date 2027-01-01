"use client";

import * as React from "react";
import { CheckIcon, CopyIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { writeClipboard } from "@/lib/clipboard";
import { useI18n } from "@/lib/i18n/client";
import { withTags } from "@/lib/workspace/brief";

const COPIED_MS = 1900;

/** What was just copied, said for a moment, and whether the clipboard refused it. */
function useCopied() {
  const [copied, setCopied] = React.useState<string | null>(null);
  const [failed, setFailed] = React.useState(false);

  React.useEffect(() => {
    if (copied === null) return;
    const timer = setTimeout(() => setCopied(null), COPIED_MS);
    return () => clearTimeout(timer);
  }, [copied]);

  async function copy(value: string, posted = value) {
    try {
      await writeClipboard(posted);
      setFailed(false);
      setCopied(value);
    } catch {
      setFailed(true);
    }
  }
  return { copied, failed, copy };
}

/** On a phone, over the button of the file: a clip posted without the tags of its campaign is not paid. */
export function CaptionToPost({ caption }: { caption: string }) {
  const { t } = useI18n();
  const { copied, failed, copy } = useCopied();
  const [words, ...wanted] = caption.split("\n\n");
  return (
    <div>
      <div className="flex items-center gap-3">
        <p className="min-w-0 flex-1 text-[14px] leading-snug">
          <span className="block truncate">{words}</span>
          <span className="block truncate text-[13px] text-muted-foreground empty:hidden">{wanted.join(" ")}</span>
        </p>
        <Button variant="outline" size="sm" onClick={() => void copy(caption)} className="min-w-40">
          {copied ? <CheckIcon aria-hidden="true" className="text-ok" /> : <CopyIcon aria-hidden="true" />}
          {t(copied ? "ws.bench.captionCopied" : "ws.bench.copyCaption")}
        </Button>
      </div>
      <p role="status" className="sr-only">
        {copied ? t("ws.bench.captionCopied") : null}
      </p>
      {failed ? (
        <p role="alert" className="mt-1 text-[13px] text-destructive">
          {t("ws.bench.copyFailed")}
        </p>
      ) : null}
    </div>
  );
}

/** The text on the picture, then the ones left aside: a caption is written from them. */
export function ClipTexts({
  text,
  written,
  others,
  wanted,
  children,
}: {
  text: string | null;
  /** The same text, word by word, when they can be corrected. */
  written?: React.ReactNode;
  others: string[];
  /** What their campaign wants in the post: it goes with every copied text. */
  wanted: string[];
  /** What else is written on the picture. */
  children?: React.ReactNode;
}) {
  const { t } = useI18n();
  const { copied, failed, copy } = useCopied();

  const row = (value: string, shown: React.ReactNode = value) => (
    <li key={value} className="flex items-start gap-2 py-1">
      <span className="min-w-0 flex-1 py-1 text-[14px] leading-snug [overflow-wrap:anywhere]">
        {shown}
        {wanted.length > 0 ? (
          <span className="mt-0.5 block text-[13px] text-muted-foreground">{wanted.join(" ")}</span>
        ) : null}
      </span>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => void copy(value, withTags(value, wanted))}
        aria-label={`${t(copied === value ? "ws.bench.copied" : "ws.bench.copy")} (${value})`}
        title={t(copied === value ? "ws.bench.copied" : "ws.bench.copy")}
        className="text-muted-foreground hover:text-foreground"
      >
        {copied === value ? (
          <CheckIcon aria-hidden="true" className="text-ok" />
        ) : (
          <CopyIcon aria-hidden="true" />
        )}
      </Button>
    </li>
  );

  if (!text && others.length === 0 && !children) return null;
  // For a campaign they are all captions, shown as they are copied: one of them is posted.
  const alsoReady = wanted.length > 0 ? others : [];
  return (
    <section aria-labelledby="bench-texts">
      <h2 id="bench-texts" className="text-[13px] font-semibold">
        {t(wanted.length > 0 ? "ws.bench.captions" : "ws.bench.texts")}
      </h2>
      {text || alsoReady.length > 0 ? (
        <ul className="mt-1 divide-y divide-border">
          {text ? row(text, written) : null}
          {alsoReady.map((other) => row(other))}
        </ul>
      ) : null}
      {children}
      {others.length > 0 && wanted.length === 0 ? (
        <>
          <h3 className="mt-3 text-[13px] text-muted-foreground">{t("ws.bench.textsOther")}</h3>
          <ul className="mt-1 divide-y divide-border">{others.map((other) => row(other))}</ul>
        </>
      ) : null}
      <p role="status" className="sr-only">
        {copied === null ? null : t("ws.bench.copied")}
      </p>
      {failed ? (
        <p role="alert" className="mt-1 text-[13px] text-destructive">
          {t("ws.bench.copyFailed")}
        </p>
      ) : null}
    </section>
  );
}
