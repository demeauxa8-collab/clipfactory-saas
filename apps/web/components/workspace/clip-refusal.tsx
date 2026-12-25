"use client";

import * as React from "react";
import { Button } from "@/components/workspace/ui/button";
import { Textarea } from "@/components/workspace/ui/input";
import type { ClipDecision } from "@/components/workspace/use-decision";
import { useI18n } from "@/lib/i18n/client";

const NOTE_MAX = 500;

/** Why no version is kept, when the owner wants to say it. */
export function ClipRefusal({ decision: { decision, busy, refuse } }: { decision: ClipDecision }) {
  const { t } = useI18n();
  const [note, setNote] = React.useState(decision.note ?? "");
  const [sent, setSent] = React.useState(false);
  const id = React.useId();
  const written = note.trim();

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void refuse(written).then(setSent);
      }}
    >
      <label htmlFor={id} className="mb-1.5 block text-[13px] font-medium">
        {t("ws.bench.noteLabel")}{" "}
        <span className="font-normal text-muted-foreground">({t("ws.bench.noteOptional")})</span>
      </label>
      <Textarea
        id={id}
        rows={2}
        maxLength={NOTE_MAX}
        value={note}
        onChange={(event) => {
          setNote(event.target.value);
          setSent(false);
        }}
        aria-describedby={`${id}-state`}
      />
      <div className="mt-2 flex items-center justify-between gap-3">
        <span id={`${id}-state`} role="status" className="text-[13px] text-muted-foreground">
          {sent
            ? t("ws.bench.noteSent")
            : note.length > NOTE_MAX - 100
              ? t("ws.bench.noteLeft", { count: NOTE_MAX - note.length })
              : null}
        </span>
        <Button type="submit" size="sm" variant="outline" disabled={busy || !written || written === decision.note}>
          {t(busy ? "ws.bench.noteSending" : "ws.bench.noteSend")}
        </Button>
      </div>
    </form>
  );
}
