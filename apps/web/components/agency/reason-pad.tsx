"use client";

import * as React from "react";
import { ChevronLeftIcon, XIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { cn } from "@/lib/utils";
import { Key } from "./clip-desk";
import { copy } from "./copy";
import { FIRST_REASONS, MORE_REASONS, reasonLabel, type ReasonCode } from "./reasons";

const t = copy.reason;

/**
 * The reasons, where the two buttons were: seven that never change place, each with
 * its digit, and an eighth that opens the rest of the closed list. One press answers
 * and moves on; Escape goes back to the clip, undecided.
 */
export function ReasonPad({
  onPick,
  onCancel,
  columns = 2,
  dense = false,
  note,
  className,
}: {
  /** `undefined` is "set aside without a reason": allowed, never the first thing offered. */
  onPick: (code: ReasonCode | undefined) => void;
  onCancel: () => void;
  columns?: 1 | 2;
  /** Inside a tile: shorter rows. */
  dense?: boolean;
  /** Where the answer goes, said at the moment it is asked for. */
  note?: string;
  className?: string;
}) {
  const [more, setMore] = React.useState(false);
  const id = React.useId();
  const group = React.useRef<HTMLDivElement>(null);
  const pick = React.useRef(onPick);
  const cancel = React.useRef(onCancel);
  pick.current = onPick;
  cancel.current = onCancel;

  // The keyboard lands on the question, not on an answer: none of them may look chosen already.
  React.useEffect(() => group.current?.focus({ preventScroll: true }), [more]);

  React.useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if ((event.target as HTMLElement).closest("input,textarea")) return;
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        if (more) setMore(false);
        else cancel.current();
        return;
      }
      if (more || event.repeat) return;
      const digit = Number(event.key);
      if (!Number.isInteger(digit) || digit < 1 || digit > FIRST_REASONS.length + 1) return;
      event.preventDefault();
      event.stopPropagation();
      if (digit === FIRST_REASONS.length + 1) setMore(true);
      else pick.current(FIRST_REASONS[digit - 1]);
    };
    // Before the page's own keys: while the question is open, G and E wait.
    window.addEventListener("keydown", listen, true);
    return () => window.removeEventListener("keydown", listen, true);
  }, [more]);

  const choice = cn(
    "h-auto justify-start gap-2 text-left leading-tight whitespace-normal",
    dense ? "min-h-9 px-2.5 py-1.5 text-[13px] max-md:min-h-11" : "min-h-13 px-3 py-2 text-[14px]",
  );

  return (
    <div
      ref={group}
      tabIndex={-1}
      role="group"
      aria-labelledby={id}
      data-reasons
      // The question holds the focus while no answer has it: the ring sits around the whole pad.
      className={cn(
        "rounded-md outline-none ring-offset-8 ring-offset-background focus-visible:ring-2 focus-visible:ring-ring",
        className,
      )}
    >
      <div className="mb-2 flex min-h-7 items-center justify-between gap-3">
        <p id={id} className={cn("font-semibold", dense ? "text-[14px]" : "text-[15px]")}>
          {more ? t.more : t.ask}
        </p>
        {more ? (
          <Button variant="ghost" size="sm" className="-mr-2" onClick={() => setMore(false)}>
            <ChevronLeftIcon aria-hidden="true" />
            {t.back}
          </Button>
        ) : dense ? (
          <Button variant="ghost" size="icon" className="-mr-1.5 shrink-0" aria-label={t.cancel} onClick={onCancel}>
            <XIcon aria-hidden="true" />
          </Button>
        ) : (
          <Button variant="ghost" size="sm" className="-mr-2 shrink-0 text-muted-foreground" onClick={onCancel}>
            {t.cancel}
            <Key className="ml-1 w-auto px-1">{t.escape}</Key>
          </Button>
        )}
      </div>
      {more ? (
        <ul className={cn("grid gap-1.5", columns === 2 ? "grid-cols-2" : "grid-cols-1")}>
          {MORE_REASONS.map((code, index) => (
            <li key={code} className={code === "autre" && columns === 2 ? "col-span-2" : undefined}>
              <Button
                variant="outline"
                className={cn(choice, "min-h-9 w-full max-md:min-h-11")}
                onClick={() => onPick(code)}
              >
                {reasonLabel(code)}
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <>
          <ol className={cn("grid", dense ? "gap-1.5" : "gap-2", columns === 2 ? "grid-cols-2" : "grid-cols-1")}>
            {FIRST_REASONS.map((code, index) => (
              <li key={code}>
                <Button
                  variant="outline"
                  className={cn(choice, "w-full")}
                  onClick={() => onPick(code)}
                  aria-keyshortcuts={String(index + 1)}
                >
                  <span className="flex-1">{reasonLabel(code)}</span>
                  <Key>{index + 1}</Key>
                </Button>
              </li>
            ))}
            <li>
              <Button
                variant="outline"
                className={cn(choice, "w-full text-muted-foreground")}
                onClick={() => setMore(true)}
                aria-keyshortcuts={String(FIRST_REASONS.length + 1)}
              >
                <span className="flex-1">{t.more}</span>
                <Key>{FIRST_REASONS.length + 1}</Key>
              </Button>
            </li>
          </ol>
          {note ? (
            <p className="mt-3 text-[13px] leading-relaxed text-muted-foreground max-md:hidden">{note}</p>
          ) : null}
          <Button
            variant="ghost"
            size="sm"
            className="mt-1 -ml-2 text-muted-foreground"
            onClick={() => onPick(undefined)}
          >
            {t.skip}
          </Button>
        </>
      )}
    </div>
  );
}
