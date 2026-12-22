"use client";

import * as React from "react";
import { Button } from "@/components/workspace/ui/button";
import { copy } from "./copy";

/** `label` names the way back when "Annuler" could be read two ways. */
export type Undo = { label?: string; run: () => void };
export type Status = { id: number; at: number; text: string; undo?: Undo };

/**
 * What just happened, said once, with a way back. Leaves alone, waits while pointed at.
 * In the empty middle of the top bar, or right under it on a phone: it never covers
 * the line it talks about, nor the next button.
 */
export function StatusBar({ status, onDone }: { status: Status | null; onDone: () => void }) {
  const [held, setHeld] = React.useState(false);
  React.useEffect(() => {
    if (!status || held) return;
    const timer = window.setTimeout(onDone, 8000);
    return () => window.clearTimeout(timer);
  }, [status, held, onDone]);

  return (
    <div
      role="status"
      aria-live="polite"
      className="pointer-events-none fixed inset-x-4 z-40 flex justify-center max-md:top-17 md:top-1 md:left-60"
    >
      {status ? (
        <div
          key={status.id}
          onPointerEnter={() => setHeld(true)}
          onPointerLeave={() => setHeld(false)}
          onFocus={() => setHeld(true)}
          onBlur={() => setHeld(false)}
          className="ag-drop pointer-events-auto flex min-h-10 items-center max-md:min-h-11 justify-between gap-3 rounded-md bg-popover px-4 py-1.5 text-[14px] text-popover-foreground shadow-md ring-1 ring-foreground/10 has-[button]:pr-1.5 max-md:w-full md:max-w-[520px]"
        >
          <span>{status.text}</span>
          {status.undo ? (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                status.undo?.run();
                onDone();
              }}
            >
              {status.undo.label ?? copy.nav.undo}
            </Button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function useStatus() {
  const [status, setStatus] = React.useState<Status | null>(null);
  const count = React.useRef(0);
  const say = React.useCallback((text: string, undo?: Undo) => {
    count.current += 1;
    setStatus({ id: count.current, at: Date.now(), text, undo });
  }, []);
  const clear = React.useCallback(() => setStatus(null), []);
  /** Another page was opened: what was said about the one before has been read. */
  const moved = React.useCallback(() => setStatus((now) => (now && Date.now() - now.at > 1500 ? null : now)), []);
  return { status, say, clear, moved };
}
