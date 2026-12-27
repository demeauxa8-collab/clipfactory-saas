"use client";

import * as React from "react";
import { CheckIcon, CopyIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { writeClipboard } from "@/lib/clipboard";
import { useI18n } from "@/lib/i18n/client";

const COPIED_MS = 1900;

/** The text on the picture, then the ones left aside: a caption is written from them. */
export function ClipTexts({ text, others }: { text: string | null; others: string[] }) {
  const { t } = useI18n();
  const [copied, setCopied] = React.useState<string | null>(null);
  const [failed, setFailed] = React.useState(false);

  React.useEffect(() => {
    if (copied === null) return;
    const timer = setTimeout(() => setCopied(null), COPIED_MS);
    return () => clearTimeout(timer);
  }, [copied]);

  async function copy(value: string) {
    try {
      await writeClipboard(value);
      setFailed(false);
      setCopied(value);
    } catch {
      setFailed(true);
    }
  }

  const row = (value: string) => (
    <li key={value} className="flex items-start gap-2 py-1">
      <span className="min-w-0 flex-1 py-1 text-[14px] leading-snug [overflow-wrap:anywhere]">{value}</span>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => void copy(value)}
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

  if (!text && others.length === 0) return null;
  return (
    <section aria-labelledby="bench-texts">
      <h2 id="bench-texts" className="text-[13px] font-semibold">
        {t("ws.bench.texts")}
      </h2>
      {text ? <ul className="mt-1">{row(text)}</ul> : null}
      {others.length > 0 ? (
        <>
          <h3 className="mt-3 text-[13px] text-muted-foreground">{t("ws.bench.textsOther")}</h3>
          <ul className="mt-1 divide-y divide-border">{others.map(row)}</ul>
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
