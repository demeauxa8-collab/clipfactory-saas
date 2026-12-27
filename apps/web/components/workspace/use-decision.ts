"use client";

import * as React from "react";
import { useRefresh } from "@/components/workspace/refresh";
import { track } from "@/lib/analytics";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { decisionOf, type ClipDetail, type Decision, type Vote } from "@/lib/workspace/clip";

/** The one decision about a clip: keep a version of it, or none. Shown at once, taken back if the save fails. */
export function useDecision(clip: ClipDetail) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const [decision, setDecision] = React.useState(() => decisionOf(clip));
  const [error, setError] = React.useState<DescribedError | null>(null);
  const [busy, setBusy] = React.useState(false);

  async function save(next: Decision, send: () => Promise<unknown>): Promise<boolean> {
    if (busy) return false;
    const before = decision;
    setBusy(true);
    setError(null);
    setDecision(next);
    try {
      await send();
      refresh();
      return true;
    } catch (caught) {
      setDecision(before);
      setError(describeApiError(caught, t));
      return false;
    } finally {
      setBusy(false);
    }
  }
  const say = (kind: Vote, note: string | null) =>
    apiFetch(`/clips/${clip.id}/feedback`, { method: "POST", json: { kind, note } });

  return {
    decision,
    busy,
    error,
    keep(version: number) {
      if (decision.kept === version) return;
      void track("clip_version_kept", { clip_id: clip.id, version });
      void save({ kept: version, refused: false, note: null }, () =>
        clip.older
          ? say("good", null)
          : apiFetch(`/clips/${clip.id}/version`, { method: "POST", json: { version } }),
      );
    },
    refuse(note: string | null) {
      void track("clip_refused", { clip_id: clip.id, has_note: note !== null });
      return save({ kept: null, refused: true, note }, () => say("bad", note));
    },
  };
}

export type ClipDecision = ReturnType<typeof useDecision>;
