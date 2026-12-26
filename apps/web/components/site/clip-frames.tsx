// One small vertical frame per clip: lit when it is there, unlit when it is not.
// The drawing repeats what the text beside it says, so it is hidden from readers.

import type { CSSProperties } from "react";

import s from "./clip-frames.module.css";

const LIGHT_STEP_MS = 24;

export function ClipFrames({
  lit,
  total = lit,
  columns,
  open = false,
}: {
  lit: number;
  total?: number;
  columns: number;
  /** No fixed number: every frame is dashed. */
  open?: boolean;
}) {
  return (
    <span className={s.frames} data-open={open ? "" : undefined} style={{ "--columns": columns } as CSSProperties} aria-hidden="true">
      {Array.from({ length: total }, (_, index) => (
        <i
          key={index}
          data-lit={index < lit ? "" : undefined}
          style={index < lit ? { transitionDelay: `${index * LIGHT_STEP_MS}ms` } : undefined}
        />
      ))}
    </span>
  );
}
