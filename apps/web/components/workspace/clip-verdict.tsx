"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { ThumbsDownIcon, ThumbsUpIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { Textarea } from "@/components/workspace/ui/input";
import { apiFetch } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { track } from "@/lib/analytics";
import { useI18n } from "@/lib/i18n/client";
import type { ClipFeedback, Vote } from "@/lib/workspace/clip";

const NOTE_MAX = 500;

/** Good or needs work, with an optional note. Saved to the campaign's feedback. */
export function ClipVerdict({ clipId, initial }: { clipId: string; initial: ClipFeedback | null }) {
  const { t } = useI18n();
  const router = useRouter();
  const [busy, setBusy] = React.useState<null | Vote | "note">(null);
  const [feedback, setFeedback] = React.useState(initial);
  const [note, setNote] = React.useState(initial?.note ?? "");
  const [message, setMessage] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const noteId = React.useId();

  async function send(kind: Vote, saving: Vote | "note") {
    setBusy(saving);
    setError(null);
    setMessage(null);
    const trimmed = note.trim() || null;
    try {
      // The API replaces the note with what is sent: always send the current one.
      await apiFetch(`/clips/${clipId}/feedback`, { method: "POST", json: { kind, note: trimmed } });
      setFeedback({ kind, note: trimmed });
      setMessage(
        t(saving === "note" ? "actions.noteSaved" : kind === "good" ? "actions.markedGood" : "actions.markedBad"),
      );
      router.refresh();
    } catch (caught) {
      setError(describeApiError(caught, t).message);
    } finally {
      setBusy(null);
    }
  }

  function vote(kind: Vote) {
    void track("clip_feedback_clicked", { clip_id: clipId, kind });
    void send(kind, kind);
  }

  const choice =
    "aria-pressed:border-primary aria-pressed:bg-primary-soft aria-pressed:text-primary flex-1";
  return (
    <div>
      <div className="flex gap-2">
        <Button variant="outline" className={choice} aria-pressed={feedback?.kind === "good"} disabled={busy !== null} onClick={() => vote("good")}>
          <ThumbsUpIcon aria-hidden="true" />
          {t("actions.good")}
        </Button>
        <Button variant="outline" className={choice} aria-pressed={feedback?.kind === "bad"} disabled={busy !== null} onClick={() => vote("bad")}>
          <ThumbsDownIcon aria-hidden="true" />
          {t("actions.bad")}
        </Button>
      </div>
      {feedback ? (
        <form
          className="mt-3"
          onSubmit={(event) => {
            event.preventDefault();
            void send(feedback.kind, "note");
          }}
        >
          <label htmlFor={noteId} className="mb-1.5 block text-[13px]">
            {t("actions.noteLabel")}
          </label>
          <Textarea id={noteId} rows={2} maxLength={NOTE_MAX} value={note} onChange={(event) => setNote(event.target.value)} aria-describedby={`${noteId}-hint`} />
          <div className="mt-2 flex items-center justify-between gap-2">
            <span id={`${noteId}-hint`} className="text-[12px] text-muted-foreground">
              {note.length > NOTE_MAX - 100 ? t("actions.noteHint", { count: NOTE_MAX - note.length }) : null}
            </span>
            <Button type="submit" size="sm" variant="outline" disabled={busy !== null || note.trim() === (feedback.note ?? "")}>
              {t(busy === "note" ? "actions.noteSaving" : "actions.noteSave")}
            </Button>
          </div>
        </form>
      ) : null}
      <p role="status" className="mt-1 text-[13px] text-muted-foreground empty:hidden">
        {message}
      </p>
      {error ? (
        <p role="alert" className="mt-1 text-[13px] text-destructive">
          {error}
        </p>
      ) : null}
    </div>
  );
}
