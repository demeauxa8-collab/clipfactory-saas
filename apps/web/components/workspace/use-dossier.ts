"use client";

import * as React from "react";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { readDossier, type Dossier, type DossierChanges } from "@/lib/workspace/dossier";

/**
 * What was found about a video, as its owner corrects it. The page may bring a fresher one
 * while the video is being made: it replaces what is shown, never a form being filled.
 */
export function useDossier(videoId: string, found: Dossier) {
  const { t } = useI18n();
  const [corrections, setCorrections] = React.useState<DossierChanges>({});
  const dossier = readDossier(found, corrections) ?? found;

  return {
    dossier,
    /** Null once saved, else what to tell: the form stays as it was typed. */
    async save(changes: DossierChanges): Promise<DescribedError | null> {
      try {
        await apiFetch(`/jobs/${videoId}/dossier`, { method: "PATCH", json: changes });
        setCorrections((before) => ({ ...before, ...changes }));
        return null;
      } catch (caught) {
        return describeApiError(caught, t);
      }
    },
  };
}

export type SaveDossier = ReturnType<typeof useDossier>["save"];
