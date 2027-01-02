"use client";

import * as React from "react";
import { AlertTriangleIcon, CheckIcon } from "lucide-react";
import { Disclosure } from "@/components/workspace/parts";
import { useI18n } from "@/lib/i18n/client";
import { formatClock, formatLength } from "@/lib/i18n/format";
import type { Translator } from "@/lib/i18n/translate";
import { typeset } from "@/lib/typeset";
import { byVerdict, type Check } from "@/lib/workspace/brief";
import type { ClipVersion } from "@/lib/workspace/clip";

/** Up to here a length is said in seconds; beyond, as a player shows it. */
const IN_SECONDS = 90;

/** What in the clip shows it: its length, its words, or that they are not there. */
function proofOf({ kind, verdict, words, seconds }: Check, t: Translator): string | null {
  if (kind === "tags" || verdict === "yours") return null;
  if (seconds !== null)
    return t("ws.brief.lasts", { length: seconds < IN_SECONDS ? formatLength(seconds) : formatClock(seconds) });
  if (words.length > 0) return t("ws.brief.found", { words: words.join(", ") });
  return verdict === "broken" ? t("ws.brief.missing") : null;
}

/**
 * Can this one be posted? Said under its film, beside its button: a clip that breaks one rule of
 * its campaign is not paid. Never "it follows the brief" while something is left to look at.
 */
export function ClipVerdict({ checks }: { checks: Check[] }) {
  const { t } = useI18n();
  const { broken, open, kept } = byVerdict(checks);
  const count = open.length + kept.length;
  if (broken.length + count === 0) return null;
  const words = (part: Check[]) => part.map(({ brief }) => brief).join(" · ");
  const [icon, title, detail] =
    broken.length > 0
      ? [
          <AlertTriangleIcon key="off" aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-destructive" />,
          broken.length === 1
            ? t("ws.brief.off", { why: proofOf(broken[0]!, t) ?? "" })
            : t("ws.brief.offMany", { count: broken.length }),
          words(broken),
        ]
      : [
          <CheckIcon key="fits" aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-ok" />,
          open.length === 0
            ? t("ws.brief.holds", { count })
            : kept.length === 0
              ? t("ws.brief.nothingBroken")
              : t("ws.brief.holdsSome", { count: kept.length, total: count }),
          open.length > 0 ? t("ws.brief.checkThese", { rules: words(open) }) : null,
        ];
  return (
    <div className="mt-3 flex items-start gap-1.5 text-[14px] leading-snug [overflow-wrap:anywhere] md:mt-1.5">
      {icon}
      <div className="min-w-0">
        <p className="font-medium">{typeset(title)}</p>
        {detail ? <p className="line-clamp-2 text-muted-foreground">{typeset(detail)}</p> : null}
      </div>
    </div>
  );
}

/**
 * The brief, rule by rule, for one version: what breaks it, what only its owner can see. What they
 * do when they post waits, folded, until they have kept one: then it comes first.
 */
export function ClipChecks({
  version,
  alone,
  unread,
  posting: now,
}: {
  version: ClipVersion;
  alone: boolean;
  /** A brief was pasted, and nobody could read it. */
  unread: boolean;
  /** This version is kept: it is about to be posted. */
  posting: boolean;
}) {
  const { t } = useI18n();
  const { checks } = version;
  if (checks.length === 0 && !unread) return null;
  const { broken, open, kept, posting } = byVerdict(checks);

  const list = (part: Check[], mark?: React.ReactNode) => (
    <ul className="divide-y divide-border">
      {part.map((check, index) => {
        const why = proofOf(check, t);
        return (
          <li key={index} className="flex gap-2 py-2 text-[14px] leading-snug [overflow-wrap:anywhere]">
            {mark}
            <span className="min-w-0">
              {typeset(check.brief)}
              {why ? <span className="mt-0.5 block text-[13px] text-muted-foreground">{typeset(why)}</span> : null}
            </span>
          </li>
        );
      })}
    </ul>
  );
  const part = (title: string, rules: React.ReactNode) => (
    <>
      <h3 className="mt-3 text-[13px] text-muted-foreground">{title}</h3>
      {rules}
    </>
  );

  return (
    <section aria-labelledby="bench-brief">
      <h2 id="bench-brief" className="text-[13px] font-semibold">
        {t("ws.brief.title")}
        {alone || unread ? null : (
          <span className="font-normal text-muted-foreground">
            {", "}
            {t("ws.bench.saidOf", { number: version.number })}
          </span>
        )}
      </h2>
      {checks.length === 0 ? <p className="mt-1 text-[14px] leading-relaxed">{t("ws.brief.unreadClip")}</p> : null}
      {now && posting.length > 0 ? part(t("ws.brief.yours"), list(posting)) : null}
      {broken.length > 0
        ? part(
            t("ws.brief.broken", { count: broken.length }),
            list(broken, <AlertTriangleIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-destructive" />),
          )
        : null}
      {open.length > 0 ? part(t("ws.brief.check"), list(open)) : null}
      <div className="mt-1 empty:hidden">
        {!now && posting.length > 0 ? (
          <Disclosure label={t("ws.brief.posting", { count: posting.length })}>{list(posting)}</Disclosure>
        ) : null}
        {kept.length > 0 ? (
          <Disclosure label={t("ws.brief.kept", { count: kept.length })}>{list(kept)}</Disclosure>
        ) : null}
      </div>
    </section>
  );
}
