"use client";

import * as React from "react";
import { Download, Lock, ThumbsDown, ThumbsUp } from "lucide-react";
import {
  PaywallDialog,
  type PaywallPlan,
} from "@/components/product/paywall-dialog";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { track } from "@/lib/analytics";
import { useI18n } from "@/lib/i18n/client";
import styles from "./clip-actions.module.css";

type DownloadResponse = { url: string; expires_in_seconds: number };
export type ClipFeedback = { kind: "good" | "bad"; note: string | null };

const NOTE_MAX = 500;

export function ClipActions({
  clipId,
  locked = false,
  initialFeedback = null,
  paywallPlan = null,
}: {
  clipId: string;
  /** Trial account: the file needs a paid plan (the API answers 402 anyway). */
  locked?: boolean;
  initialFeedback?: ClipFeedback | null;
  paywallPlan?: PaywallPlan | null;
}) {
  const { t } = useI18n();
  const [busy, setBusy] = React.useState<null | "download" | "good" | "bad" | "note">(null);
  const [feedback, setFeedback] = React.useState<ClipFeedback | null>(initialFeedback);
  const [note, setNote] = React.useState(initialFeedback?.note ?? "");
  const [message, setMessage] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [paywallOpen, setPaywallOpen] = React.useState(false);
  const noteId = `clip-note-${clipId}`;

  async function handleDownload() {
    setError(null);
    setMessage(null);
    void track("clip_download_clicked", { clip_id: clipId, locked });
    if (locked && paywallPlan) {
      setPaywallOpen(true);
      return;
    }
    setBusy("download");
    try {
      const response = await apiFetch<DownloadResponse>(`/clips/${clipId}/download`);
      // The URL answers with Content-Disposition: attachment, so the browser
      // saves the file and stays here. Unlike window.open after an await,
      // navigation is never blocked by Safari.
      window.location.assign(response.url);
      setMessage(t("actions.downloadStarted"));
    } catch (caught) {
      const described = describeApiError(caught, t);
      if (described.paywall === "upgrade_required" && paywallPlan) setPaywallOpen(true);
      setError(described.message);
    } finally {
      setBusy(null);
    }
  }

  async function sendFeedback(kind: "good" | "bad", nextNote: string, saving: "good" | "bad" | "note") {
    setBusy(saving);
    setError(null);
    setMessage(null);
    try {
      const trimmed = nextNote.trim();
      // The API replaces the note with what is sent: always send the current one.
      await apiFetch(`/clips/${clipId}/feedback`, {
        method: "POST",
        json: { kind, note: trimmed || null },
      });
      setFeedback({ kind, note: trimmed || null });
      setMessage(
        saving === "note"
          ? t("actions.noteSaved")
          : t(kind === "good" ? "actions.markedGood" : "actions.markedBad"),
      );
    } catch (caught) {
      setError(describeApiError(caught, t).message);
    } finally {
      setBusy(null);
    }
  }

  function handleVote(kind: "good" | "bad") {
    void track("clip_feedback_clicked", { clip_id: clipId, kind });
    void sendFeedback(kind, note, kind);
  }

  return (
    <div className={styles.wrapper}>
      <div className={styles.actions}>
        <Button size="sm" onClick={handleDownload} disabled={busy === "download"}>
          {locked ? <Lock aria-hidden="true" /> : <Download aria-hidden="true" />}
          {busy === "download"
            ? t("actions.downloading")
            : locked
              ? t("actions.downloadLocked")
              : t("actions.download")}
        </Button>
        <Button
          size="sm"
          variant={feedback?.kind === "good" ? "primary" : "secondary"}
          onClick={() => handleVote("good")}
          disabled={busy !== null}
          aria-pressed={feedback?.kind === "good"}
        >
          <ThumbsUp aria-hidden="true" />
          {t("actions.good")}
        </Button>
        <Button
          size="sm"
          variant={feedback?.kind === "bad" ? "primary" : "secondary"}
          onClick={() => handleVote("bad")}
          disabled={busy !== null}
          aria-pressed={feedback?.kind === "bad"}
        >
          <ThumbsDown aria-hidden="true" />
          {t("actions.bad")}
        </Button>
      </div>

      {feedback ? (
        <form
          className={styles.note}
          onSubmit={(event) => {
            event.preventDefault();
            void sendFeedback(feedback.kind, note, "note");
          }}
        >
          <label htmlFor={noteId}>{t("actions.noteLabel")}</label>
          <textarea
            id={noteId}
            className="cf-input"
            rows={2}
            maxLength={NOTE_MAX}
            value={note}
            aria-describedby={`${noteId}-hint`}
            onChange={(event) => setNote(event.target.value)}
          />
          <div className={styles.noteFooter}>
            <small id={`${noteId}-hint`}>
              {t("actions.noteHint", { count: NOTE_MAX - note.length })}
            </small>
            <Button
              size="sm"
              variant="secondary"
              type="submit"
              disabled={busy !== null}
            >
              {busy === "note" ? t("actions.noteSaving") : t("actions.noteSave")}
            </Button>
          </div>
        </form>
      ) : null}

      {error ? (
        <p className={styles.error} role="alert">
          {error}
        </p>
      ) : null}
      {message ? (
        <p className={styles.message} role="status">
          {message}
        </p>
      ) : null}
      {paywallOpen && paywallPlan ? (
        <PaywallDialog
          reason="upgrade_required"
          plan={paywallPlan}
          open
          onOpenChange={(open) => setPaywallOpen(open)}
        />
      ) : null}
    </div>
  );
}
