"use client";

import * as React from "react";
import { Button } from "@/components/workspace/ui/button";
import { copy } from "./copy";

export type Status = { id: number; text: string; undo?: () => void };

/**
 * What just happened, said once, with a way back. Leaves alone, waits while pointed at.
 * Under the top bar on a phone: the bottom is where the next button waits for the thumb.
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
      className="pointer-events-none fixed inset-x-4 z-40 flex justify-center max-md:top-17 md:bottom-4"
    >
      {status ? (
        <div
          key={status.id}
          onPointerEnter={() => setHeld(true)}
          onPointerLeave={() => setHeld(false)}
          onFocus={() => setHeld(true)}
          onBlur={() => setHeld(false)}
          className="ag-rise pointer-events-auto flex min-h-11 items-center justify-between gap-3 rounded-md bg-popover px-4 py-1.5 text-[14px] text-popover-foreground shadow-md ring-1 ring-foreground/10 has-[button]:pr-1.5 max-md:w-full md:max-w-[520px]"
        >
          <span>{status.text}</span>
          {status.undo ? (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                status.undo?.();
                onDone();
              }}
            >
              {copy.nav.undo}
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
  const say = React.useCallback((text: string, undo?: () => void) => {
    count.current += 1;
    setStatus({ id: count.current, text, undo });
  }, []);
  const clear = React.useCallback(() => setStatus(null), []);
  return { status, say, clear };
}
