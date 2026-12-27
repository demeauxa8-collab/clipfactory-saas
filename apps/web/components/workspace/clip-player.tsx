"use client";

import * as React from "react";
import { LoaderCircleIcon, RefreshCwIcon } from "lucide-react";
import { VideoPlayer } from "@/components/ui/video-player";
import { Button } from "@/components/workspace/ui/button";
import { ApiError, apiFetch } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";

type Preview = { url: string; poster_url: string; expires_in_seconds: number };
type State =
  | { status: "loading" }
  | { status: "ready"; url: string; poster: string }
  | { status: "error"; message: string };

/**
 * The rendered clip, on every plan: previews are never counted as downloads. On the
 * trial it is a marked copy: give the player another `key` once the account has a plan.
 * Playback links expire; one that dies after its lifetime is renewed once,
 * at the same second.
 */
export function ClipPlayer({
  clipId,
  version,
  title,
  watchOnly,
  mediaRef,
  onTime,
  onPlay,
}: {
  clipId: string;
  /** Left out for a clip that was made before there were several. */
  version?: number;
  title: string;
  watchOnly: boolean;
  mediaRef: React.RefObject<HTMLVideoElement | null>;
  onTime: (seconds: number, duration: number) => void;
  onPlay?: () => void;
}) {
  const { t } = useI18n();
  const [state, setState] = React.useState<State>({ status: "loading" });
  const [attempt, setAttempt] = React.useState(0);
  const expiresAt = React.useRef(0);
  const resumeAt = React.useRef(0);

  React.useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    const query = version ? `?version=${version}` : "";
    apiFetch<Preview>(`/clips/${clipId}/preview${query}`, { signal: controller.signal })
      .then(({ url, poster_url, expires_in_seconds }) => {
        if (controller.signal.aborted) return;
        if (!url) throw new Error("missing_preview_url");
        expiresAt.current = Date.now() + expires_in_seconds * 1000;
        setState({ status: "ready", url, poster: poster_url });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setState({
          status: "error",
          message:
            error instanceof ApiError && error.status === 402
              ? t("player.needsPlan")
              : error instanceof ApiError && error.status === 403
                ? t("player.accessLost")
                : describeApiError(error, t).message,
        });
      });
    return () => controller.abort();
  }, [clipId, version, attempt, t]);

  // Cut in one go, black ground and picture together: rounded one after the other, a light video keeps a dark edge.
  const frame = "aspect-[9/16] w-full [clip-path:inset(0_round_var(--radius-clip))] bg-film text-film-foreground";

  if (state.status === "ready")
    return (
      <div className={frame} data-player>
        <VideoPlayer
          // An iPhone shows nothing before it plays, unless it is asked for a first picture.
          src={`${state.url}#t=0.001`}
          poster={state.poster}
          title={title}
          watchOnly={watchOnly}
          mediaRef={mediaRef}
          onTime={(seconds, duration) => {
            if (resumeAt.current && duration) {
              const target = resumeAt.current;
              resumeAt.current = 0;
              if (mediaRef.current) mediaRef.current.currentTime = target;
              return;
            }
            onTime(seconds, duration);
          }}
          onPlay={onPlay}
          onPlaybackError={() => {
            if (Date.now() >= expiresAt.current) {
              resumeAt.current = mediaRef.current?.currentTime ?? 0;
              setAttempt((value) => value + 1);
            } else {
              setState({ status: "error", message: t("player.linkFailed") });
            }
          }}
        />
      </div>
    );

  if (state.status === "error")
    return (
      <div role="alert" className={`${frame} flex flex-col items-center justify-center gap-2 p-6 text-center`}>
        <p className="text-[15px] font-semibold">{t("player.errorTitle")}</p>
        <p className="text-[14px] leading-relaxed text-film-foreground/80">{state.message}</p>
        <Button
          variant="outline"
          className="mt-2 text-foreground"
          onClick={() => setAttempt((value) => value + 1)}
        >
          <RefreshCwIcon aria-hidden="true" />
          {t("player.retry")}
        </Button>
      </div>
    );

  return (
    <div role="status" className={`${frame} flex items-center justify-center`}>
      <LoaderCircleIcon aria-hidden="true" className="size-6 animate-spin motion-reduce:animate-none" />
      <span className="sr-only">{t("player.loadingTitle")}</span>
    </div>
  );
}
