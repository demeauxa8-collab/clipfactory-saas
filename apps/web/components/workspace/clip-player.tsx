"use client";

import * as React from "react";
import { LoaderCircleIcon, RefreshCwIcon } from "lucide-react";
import { VideoPlayer } from "@/components/ui/video-player";
import { WayOut } from "@/components/workspace/problem";
import { Button } from "@/components/workspace/ui/button";
import { ApiError, apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";

type Preview = { url: string; poster_url: string; expires_in_seconds: number };
type State =
  | { status: "loading" }
  | { status: "ready"; url: string; poster: string }
  | { status: "error"; error: DescribedError };

/**
 * The rendered clip, on every plan: previews are never counted as downloads. On the
 * trial it is a marked copy: give the player another `key` once the account has a plan.
 * Playback links expire; one that dies after its lifetime is renewed once,
 * at the same second.
 */
export function ClipPlayer({
  clipId,
  version,
  revision = 0,
  title,
  watchOnly,
  mediaRef,
  onTime,
  onPlay,
}: {
  clipId: string;
  /** Left out for a clip that was made before there were several. */
  version?: number;
  /** Goes up when the film was made again: the new one takes its place, at the same second. */
  revision?: number;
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
  const resume = React.useRef({ at: 0, playing: false });

  React.useEffect(() => {
    const controller = new AbortController();
    const film = mediaRef.current;
    if (film) resume.current = { at: film.currentTime, playing: !film.paused && !film.ended };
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
          error:
            error instanceof ApiError && error.status === 402
              ? { message: t("player.needsPlan") }
              : error instanceof ApiError && error.status === 403
                ? { message: t("player.accessLost") }
                : describeApiError(error, t),
        });
      });
    return () => controller.abort();
  }, [clipId, version, revision, attempt, mediaRef, t]);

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
            const { at, playing } = resume.current;
            if (at && duration) {
              resume.current = { at: 0, playing: false };
              if (mediaRef.current) mediaRef.current.currentTime = at;
              if (playing) void mediaRef.current?.play().catch(() => undefined);
              return;
            }
            onTime(seconds, duration);
          }}
          onPlay={onPlay}
          onPlaybackError={() => {
            if (Date.now() >= expiresAt.current) setAttempt((value) => value + 1);
            else {
              setState({ status: "error", error: { message: t("player.linkFailed") } });
            }
          }}
        />
      </div>
    );

  if (state.status === "error")
    return (
      <div role="alert" className={`${frame} flex flex-col items-center justify-center gap-2 p-6 text-center`}>
        <p className="text-[15px] font-semibold">{t("player.errorTitle")}</p>
        <p className="text-[14px] leading-relaxed text-film-foreground/80">{state.error.message}</p>
        {state.error.signIn ? (
          <WayOut error={state.error} className="mt-2 text-[14px]" />
        ) : (
          <Button
            variant="outline"
            className="mt-2 text-foreground"
            onClick={() => setAttempt((value) => value + 1)}
          >
            <RefreshCwIcon aria-hidden="true" />
            {t("player.retry")}
          </Button>
        )}
      </div>
    );

  return (
    <div role="status" className={`${frame} flex items-center justify-center`}>
      <LoaderCircleIcon aria-hidden="true" className="size-6 animate-spin motion-reduce:animate-none" />
      <span className="sr-only">{t("player.loadingTitle")}</span>
    </div>
  );
}
