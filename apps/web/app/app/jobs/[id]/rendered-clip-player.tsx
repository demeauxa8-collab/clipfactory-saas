"use client";

import * as React from "react";
import {
  AlertTriangle,
  CirclePlay,
  Clapperboard,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { VideoPlayer } from "@/components/ui/video-player";
import { apiFetch, ApiError } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import styles from "./rendered-clip-player.module.css";

type PreviewResponse = {
  url: string;
  expires_in_seconds: number;
};

type PlayerState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "ready"; url: string }
  | { status: "error"; message: string };

export function RenderedClipPlayer({
  clipId,
  title,
  watchOnly = false,
}: {
  clipId: string;
  title: string;
  /** The download is locked (trial): the player offers no way to save the file. */
  watchOnly?: boolean;
}) {
  const { t } = useI18n();
  const [state, setState] = React.useState<PlayerState>({ status: "idle" });
  const controllerRef = React.useRef<AbortController | null>(null);
  const requestIdRef = React.useRef(0);

  React.useEffect(() => {
    return () => controllerRef.current?.abort();
  }, []);

  async function loadClip() {
    controllerRef.current?.abort();
    const controller = new AbortController();
    const requestId = requestIdRef.current + 1;
    controllerRef.current = controller;
    requestIdRef.current = requestId;
    setState({ status: "loading" });

    try {
      // Inline playback, never counted as a download. On the trial, a marked copy.
      const response = await apiFetch<PreviewResponse>(`/clips/${clipId}/preview`, {
        method: "GET",
        signal: controller.signal,
      });
      if (!response.url) throw new Error("missing_preview_url");
      if (requestIdRef.current === requestId)
        setState({ status: "ready", url: response.url });
    } catch (error) {
      if (controller.signal.aborted || requestIdRef.current !== requestId)
        return;
      setState({
        status: "error",
        message:
          error instanceof ApiError && error.status === 402
            ? t("player.needsPlan")
            : error instanceof ApiError && error.status === 403
              ? t("player.accessLost")
              : describeApiError(error, t).message,
      });
    }
  }

  if (state.status === "ready") {
    return (
      <div className={styles.shell}>
        <VideoPlayer
          className={styles.player}
          src={state.url}
          title={title}
          watchOnly={watchOnly}
          onPlaybackError={() => {
            setState({
              status: "error",
              message: t("player.linkFailed"),
            });
          }}
        />
      </div>
    );
  }

  if (state.status === "loading") {
    return (
      <div className={styles.shell}>
        <div
          className={styles.state}
          role="status"
          aria-live="polite"
          aria-atomic="true"
        >
          <div className={styles.stateIcon}>
            <LoaderCircle className={styles.loadingIcon} aria-hidden="true" />
          </div>
          <span className={styles.kicker}>{t("player.kicker")}</span>
          <h3>{t("player.loadingTitle")}</h3>
          <p>{t("player.loadingBody")}</p>
        </div>
      </div>
    );
  }

  if (state.status === "error") {
    return (
      <div className={styles.shell}>
        <div className={styles.state} data-tone="error" role="alert">
          <div className={styles.stateIcon}>
            <AlertTriangle aria-hidden="true" />
          </div>
          <span className={styles.kicker}>{t("player.errorKicker")}</span>
          <h3>{t("player.errorTitle")}</h3>
          <p>{state.message}</p>
          <Button
            className={styles.action}
            size="md"
            onClick={() => void loadClip()}
          >
            <RefreshCw aria-hidden="true" />
            {t("player.retry")}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className={styles.shell}>
      <div className={styles.state}>
        <div className={styles.stateIcon}>
          <Clapperboard aria-hidden="true" />
        </div>
        <span className={styles.kicker}>{t("player.kicker")}</span>
        <h3>{t("player.idleTitle")}</h3>
        <p>{t("player.idleBody")}</p>
        <Button
          className={styles.action}
          size="md"
          onClick={() => void loadClip()}
        >
          <CirclePlay aria-hidden="true" />
          {t("player.load")}
        </Button>
      </div>
    </div>
  );
}
