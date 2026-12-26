"use client";

// Copies a text and says so. Feedback from Arc UI's Copy Button (MIT): the label
// changes in a fixed width, the change is announced, and a refused clipboard is
// said instead of hidden.

import { Check, Copy } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import s from "./copy-button.module.css";

const HOLD = 2000;

export function CopyButton({ text, labels }: { text: string; labels: { idle: string; done: string; failed: string } }) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setState("done");
    } catch {
      setState("failed");
    }
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setState("idle"), HOLD);
  };

  return (
    <button type="button" className={s.copy} onClick={copy} aria-label={labels.idle}>
      {state === "done" ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
      {/* Every label holds its place, so the button keeps one width. */}
      <span className={s.labels} aria-hidden="true">
        {(["idle", "done", "failed"] as const).map((key) => (
          <span key={key} data-on={key === state || undefined}>
            {labels[key]}
          </span>
        ))}
      </span>
      <span className={s.said} role="status">
        {state === "idle" ? null : labels[state]}
      </span>
    </button>
  );
}
