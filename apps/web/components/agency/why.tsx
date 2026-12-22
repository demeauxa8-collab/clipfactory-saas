"use client";

import * as React from "react";
import { CheckIcon, ChevronDownIcon, XIcon } from "lucide-react";
import { formatClock, formatLength } from "@/lib/i18n/format";
import { cn } from "@/lib/utils";
import { useAgency } from "./context";
import { copy } from "./copy";
import type { EditSheet } from "./sheet";
import type { Clip } from "./types";

const t = copy.why;
const seconds = (value: number) => `${value.toLocaleString("fr-FR", { maximumFractionDigits: 1 })}\u00a0s`;

/** The second review of the editor, in one sentence: what a stranger did, and what was changed. */
function reviewOf(sheet: EditSheet) {
  const fix = sheet.watched.find((look) => look.fixed);
  if (!fix || fix.leaves_at_s === null) return t.clean;
  return t.fixed(seconds(fix.leaves_at_s), fix.because ?? "", fix.fixed ?? "");
}

/**
 * Why this clip exists, from the editor's sheet: who it is for, the shape it took,
 * what a stranger's look changed. Three short lines; the ideas that lost stay folded.
 */
export function Why({
  clip,
  open: forced = false,
  dense = false,
  className,
}: {
  clip: Clip;
  /** Shows the ideas straight away. */
  open?: boolean;
  /** One line less: where the list already shows the words. */
  dense?: boolean;
  className?: string;
}) {
  const agency = useAgency();
  const [open, setOpen] = React.useState(forced);
  const id = React.useId();
  React.useEffect(() => setOpen(forced), [clip.id, forced]);
  const sheet = clip.sheet;
  const form = agency.fileOf(clip.campaignId)?.forms.find((entry) => entry.id === sheet?.form);
  const dropped = sheet?.ideas.filter((idea) => idea.dropped_because) ?? [];

  return (
    <section aria-labelledby={id} className={cn("text-[14px] leading-relaxed", className)}>
      <h3 id={id} className="text-[13px] font-medium text-muted-foreground">
        {t.title}
      </h3>
      {sheet ? (
        <>
          <p className="mt-1">
            {t.sendsTo(sheet.sends_to)}
            {form ? ` ${form.what}.` : null}
          </p>
          {dense ? null : <p className="mt-1 text-muted-foreground">{reviewOf(sheet)}</p>}
          {dropped.length ? (
            <>
              <button
                type="button"
                aria-expanded={open}
                aria-controls={`${id}-ideas`}
                onClick={() => setOpen((now) => !now)}
                className="mt-1 -ml-1 flex min-h-7 items-center gap-1 rounded-sm px-1 text-left text-muted-foreground underline decoration-foreground/25 underline-offset-4 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-11"
              >
                {t.ideas(dropped.length)}
                <ChevronDownIcon
                  aria-hidden="true"
                  className={cn("size-4 transition-transform duration-150 motion-reduce:transition-none", open && "rotate-180")}
                />
              </button>
              <ul id={`${id}-ideas`} hidden={!open} className="mt-2 space-y-2">
                {sheet.ideas.map((idea) => (
                  <li key={idea.title} className="flex gap-2">
                    {idea.dropped_because ? (
                      <XIcon aria-hidden="true" className="mt-1 size-3.5 shrink-0 text-muted-foreground" />
                    ) : (
                      <CheckIcon aria-hidden="true" className="mt-1 size-3.5 shrink-0" />
                    )}
                    <span className={idea.dropped_because ? "text-muted-foreground" : undefined}>
                      <span className={idea.dropped_because ? undefined : "font-medium"}>«&nbsp;{idea.title}&nbsp;»</span>
                      <span className="block text-[13px]">
                        {idea.dropped_because ? t.dropped(idea.dropped_because) : t.kept}
                      </span>
                    </span>
                  </li>
                ))}
                <li className="pl-5.5 text-[13px] text-muted-foreground">
                  {t.cut(formatLength(sheet.seconds), sheet.pictures, seconds(sheet.longest_picture_s))}{" "}
                  {t.from(clip.video, formatClock(clip.at))}.
                </li>
              </ul>
            </>
          ) : null}
        </>
      ) : (
        <p className="mt-1 text-muted-foreground">{t.none}</p>
      )}
    </section>
  );
}
