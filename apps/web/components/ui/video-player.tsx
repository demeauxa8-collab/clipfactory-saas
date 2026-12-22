"use client";

import * as React from "react";
import {
  Maximize2,
  Minimize2,
  Pause,
  Play,
  Volume2,
  VolumeX,
} from "lucide-react";
import { useI18n } from "@/lib/i18n/client";
import type { Translator } from "@/lib/i18n/translate";
import { cn } from "@/lib/utils";
import styles from "./video-player.module.css";

// Interaction mechanics adapted from https://21st.dev/@preetsuthar17/components/video-player

const SEEK_STEP_SECONDS = 5;
const SPEEDS = [1, 1.5, 2];
/** The speed picked last, kept from clip to clip until the page is left. */
let lastSpeed = 1;

type SafariFullscreenVideo = HTMLVideoElement & {
  webkitDisplayingFullscreen?: boolean;
  webkitEnterFullscreen?: () => void;
  webkitExitFullscreen?: () => void;
};

type ProgressStyle = React.CSSProperties & {
  "--video-progress": string;
};

export type VideoPlayerProps = {
  src: string;
  title: string;
  className?: string;
  poster?: string;
  onPlaybackError?: (error: MediaError | null) => void;
  /** Watch only: no "Save video as", no download button, no picture-in-picture.
   * Deters casual saving of a clip whose download is locked; it is not DRM. */
  watchOnly?: boolean;
  /** Gives the page the media element, to move the playhead from outside. */
  mediaRef?: React.RefObject<HTMLVideoElement | null>;
  onTime?: (seconds: number, duration: number) => void;
  /** `row`: one line that stays in view while a mouse is there, for a clip people judge.
   * On a touch screen it hides while the clip plays, like the default bar. */
  bar?: "auto" | "row";
  /** Offers 1×, 1.5× and 2×. */
  speeds?: boolean;
};

export function VideoPlayer({
  src,
  title,
  className,
  poster,
  onPlaybackError,
  watchOnly = false,
  mediaRef,
  onTime,
  bar = "auto",
  speeds = false,
}: VideoPlayerProps) {
  const { t, locale } = useI18n();
  const rootRef = React.useRef<HTMLDivElement>(null);
  const ownRef = React.useRef<HTMLVideoElement>(null);
  const videoRef = mediaRef ?? ownRef;
  const instructionsId = React.useId();
  const [isPlaying, setIsPlaying] = React.useState(false);
  const [currentTime, setCurrentTime] = React.useState(0);
  const [duration, setDuration] = React.useState(0);
  const [volume, setVolume] = React.useState(1);
  const [isMuted, setIsMuted] = React.useState(false);
  const [isFullscreen, setIsFullscreen] = React.useState(false);
  const [canFullscreen, setCanFullscreen] = React.useState(true);
  const [announcement, setAnnouncement] = React.useState("");
  const [speed, setSpeed] = React.useState(speeds ? lastSpeed : 1);

  React.useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    setIsPlaying(false);
    setCurrentTime(0);
    setDuration(0);
    setAnnouncement("");
    video.load();
  }, [src, videoRef]);

  // Loading another file falls back to the default speed: set both.
  React.useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    video.defaultPlaybackRate = speed;
    video.playbackRate = speed;
  }, [speed, src, videoRef]);

  React.useEffect(() => {
    const root = rootRef.current;
    const video = videoRef.current as SafariFullscreenVideo | null;
    setCanFullscreen(
      Boolean(root?.requestFullscreen || video?.webkitEnterFullscreen),
    );

    function handleFullscreenChange() {
      setIsFullscreen(document.fullscreenElement === rootRef.current);
    }

    function handleWebkitFullscreenStart() {
      setIsFullscreen(true);
    }

    function handleWebkitFullscreenEnd() {
      setIsFullscreen(false);
    }

    document.addEventListener("fullscreenchange", handleFullscreenChange);
    video?.addEventListener(
      "webkitbeginfullscreen",
      handleWebkitFullscreenStart,
    );
    video?.addEventListener("webkitendfullscreen", handleWebkitFullscreenEnd);

    return () => {
      document.removeEventListener("fullscreenchange", handleFullscreenChange);
      video?.removeEventListener(
        "webkitbeginfullscreen",
        handleWebkitFullscreenStart,
      );
      video?.removeEventListener(
        "webkitendfullscreen",
        handleWebkitFullscreenEnd,
      );
    };
  }, [videoRef]);

  async function togglePlayback() {
    const video = videoRef.current;
    if (!video) return;

    if (video.paused || video.ended) {
      if (video.ended) video.currentTime = 0;
      try {
        await video.play();
      } catch {
        setIsPlaying(false);
        setAnnouncement(t("video.playbackFailed"));
      }
      return;
    }

    video.pause();
  }

  function seekTo(nextTime: number) {
    const video = videoRef.current;
    if (!video) return;

    const mediaDuration = Number.isFinite(video.duration)
      ? video.duration
      : duration;
    const boundedTime = Math.min(
      Math.max(nextTime, 0),
      Math.max(mediaDuration, 0),
    );
    video.currentTime = boundedTime;
    setCurrentTime(boundedTime);
  }

  function skipBy(delta: number) {
    const video = videoRef.current;
    if (!video) return;

    seekTo(video.currentTime + delta);
    setAnnouncement(t(delta > 0 ? "video.skippedForward" : "video.skippedBack"));
  }

  function toggleMuted() {
    const video = videoRef.current;
    if (!video) return;

    if (video.muted || video.volume === 0) {
      if (video.volume === 0) video.volume = 0.5;
      video.muted = false;
      setAnnouncement(t("video.soundOn"));
      return;
    }

    video.muted = true;
    setAnnouncement(t("video.soundMuted"));
  }

  function handleVolumeChange(event: React.ChangeEvent<HTMLInputElement>) {
    const video = videoRef.current;
    if (!video) return;

    const nextVolume = Number(event.currentTarget.value);
    video.volume = nextVolume;
    video.muted = nextVolume === 0;
  }

  async function toggleFullscreen() {
    const root = rootRef.current;
    const video = videoRef.current as SafariFullscreenVideo | null;
    if (!root || !video) return;

    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
      } else if (
        video.webkitDisplayingFullscreen &&
        video.webkitExitFullscreen
      ) {
        video.webkitExitFullscreen();
      } else if (root.requestFullscreen) {
        await root.requestFullscreen();
      } else if (video.webkitEnterFullscreen) {
        video.webkitEnterFullscreen();
      } else {
        setAnnouncement(t("video.fullscreenUnavailable"));
      }
    } catch {
      setAnnouncement(t("video.fullscreenFailed"));
    }
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;

    const target = event.target as HTMLElement;
    if (
      target instanceof HTMLInputElement ||
      target instanceof HTMLTextAreaElement ||
      target.isContentEditable
    ) {
      return;
    }

    const key = event.key.toLowerCase();
    if (target instanceof HTMLButtonElement && (key === " " || key === "enter"))
      return;
    if (
      event.repeat &&
      (key === " " || key === "k" || key === "m" || key === "f")
    )
      return;

    if (key === " " || key === "k") {
      event.preventDefault();
      void togglePlayback();
    } else if (key === "m") {
      event.preventDefault();
      toggleMuted();
    } else if (key === "f") {
      event.preventDefault();
      void toggleFullscreen();
    } else if (key === "arrowleft") {
      event.preventDefault();
      skipBy(-SEEK_STEP_SECONDS);
    } else if (key === "arrowright") {
      event.preventDefault();
      skipBy(SEEK_STEP_SECONDS);
    }
  }

  const safeDuration = Number.isFinite(duration) ? Math.max(duration, 0) : 0;
  const progress =
    safeDuration > 0 ? Math.min(currentTime / safeDuration, 1) : 0;
  const audibleVolume = isMuted ? 0 : volume;
  const seekStyle = {
    "--video-progress": `${progress * 100}%`,
  } as ProgressStyle;
  const volumeStyle = {
    "--video-progress": `${audibleVolume * 100}%`,
  } as ProgressStyle;

  const formatSpeed = (value: number) => `${value.toLocaleString(locale)}×`;

  const seek = (
    <div className={styles.seekRow}>
      <span className={styles.time}>{formatTime(currentTime)}</span>
      <input
        className={styles.range}
        type="range"
        min="0"
        max={safeDuration || 0}
        step="0.01"
        value={Math.min(currentTime, safeDuration || 0)}
        disabled={safeDuration <= 0}
        style={seekStyle}
        aria-label={t("video.seek")}
        aria-valuetext={t("video.seekValue", {
          current: describeTime(currentTime, t),
          total: describeTime(safeDuration, t),
        })}
        onChange={(event) => seekTo(Number(event.currentTarget.value))}
      />
      <span className={styles.time}>{formatTime(safeDuration)}</span>
    </div>
  );
  const play = (
    <button
      className={styles.iconButton}
      type="button"
      aria-label={t(isPlaying ? "video.pause" : "video.play")}
      aria-keyshortcuts="Space K"
      onClick={() => void togglePlayback()}
    >
      {isPlaying ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
    </button>
  );
  const mute = (
    <button
      className={styles.iconButton}
      type="button"
      aria-label={t(isMuted || volume === 0 ? "video.unmute" : "video.mute")}
      aria-keyshortcuts="M"
      aria-pressed={isMuted || volume === 0}
      onClick={toggleMuted}
    >
      {isMuted || volume === 0 ? (
        <VolumeX aria-hidden="true" />
      ) : (
        <Volume2 aria-hidden="true" />
      )}
    </button>
  );
  const fullscreen = (
    <button
      className={cn(styles.iconButton, styles.fullscreen)}
      type="button"
      aria-label={t(isFullscreen ? "video.exitFullscreen" : "video.enterFullscreen")}
      aria-keyshortcuts="F"
      aria-pressed={isFullscreen}
      disabled={!canFullscreen}
      onClick={() => void toggleFullscreen()}
    >
      {isFullscreen ? (
        <Minimize2 aria-hidden="true" />
      ) : (
        <Maximize2 aria-hidden="true" />
      )}
    </button>
  );

  return (
    <div
      ref={rootRef}
      className={cn(styles.root, className)}
      data-playing={isPlaying}
      role="region"
      tabIndex={0}
      aria-label={t("video.region", { title })}
      aria-describedby={instructionsId}
      aria-keyshortcuts="Space K M F ArrowLeft ArrowRight"
      onKeyDown={handleKeyDown}
    >
      <video
        ref={videoRef}
        className={styles.video}
        src={src}
        poster={poster}
        preload="metadata"
        playsInline
        aria-label={title}
        controlsList={watchOnly ? "nodownload" : undefined}
        disablePictureInPicture={watchOnly}
        onContextMenu={watchOnly ? (event) => event.preventDefault() : undefined}
        onClick={() => void togglePlayback()}
        onLoadedMetadata={(event) => {
          const nextDuration = Number.isFinite(event.currentTarget.duration)
            ? event.currentTarget.duration
            : 0;
          setDuration(nextDuration);
          setCurrentTime(event.currentTarget.currentTime);
        }}
        onDurationChange={(event) => {
          const nextDuration = Number.isFinite(event.currentTarget.duration)
            ? event.currentTarget.duration
            : 0;
          setDuration(nextDuration);
        }}
        onTimeUpdate={(event) => {
          setCurrentTime(event.currentTarget.currentTime);
          onTime?.(event.currentTarget.currentTime, event.currentTarget.duration);
        }}
        onPlay={() => setIsPlaying(true)}
        onPause={() => setIsPlaying(false)}
        onEnded={() => {
          setIsPlaying(false);
          setAnnouncement(t("video.ended"));
        }}
        onVolumeChange={(event) => {
          setVolume(event.currentTarget.volume);
          setIsMuted(
            event.currentTarget.muted || event.currentTarget.volume === 0,
          );
        }}
        onError={(event) => {
          setIsPlaying(false);
          setAnnouncement(t("video.error"));
          onPlaybackError?.(event.currentTarget.error);
        }}
      >
        {t("video.unsupported")}
      </video>

      <div
        className={styles.pausedMarker}
        data-visible={!isPlaying}
        aria-hidden="true"
      >
        <Play />
      </div>

      {bar === "row" ? (
        <div className={cn(styles.controls, styles.row)}>
          {play}
          {seek}
          {mute}
          {speeds ? (
            <button
              className={cn(styles.iconButton, styles.speed)}
              type="button"
              aria-label={t("video.speed", { speed: formatSpeed(speed) })}
              onClick={() => {
                lastSpeed = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length]!;
                setSpeed(lastSpeed);
              }}
            >
              {formatSpeed(speed)}
            </button>
          ) : null}
          {fullscreen}
        </div>
      ) : (
        <div className={styles.controls}>
          {seek}
          <div className={styles.transportRow}>
            {play}
            <div className={styles.volumeGroup}>
              {mute}
              <input
                className={cn(styles.range, styles.volumeRange)}
                type="range"
                min="0"
                max="1"
                step="0.05"
                value={audibleVolume}
                style={volumeStyle}
                aria-label={t("video.volume")}
                aria-valuetext={t("video.volumeValue", {
                  percent: Math.round(audibleVolume * 100),
                })}
                onChange={handleVolumeChange}
              />
            </div>
            {fullscreen}
          </div>
        </div>
      )}

      <p id={instructionsId} className={styles.srOnly}>
        {t("video.instructions")}
      </p>
      <p
        className={styles.srOnly}
        role="status"
        aria-live="polite"
        aria-atomic="true"
      >
        {announcement}
      </p>
    </div>
  );
}

function formatTime(seconds: number) {
  const totalSeconds = Math.max(
    0,
    Math.floor(Number.isFinite(seconds) ? seconds : 0),
  );
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const remainder = totalSeconds % 60;

  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
  }

  return `${minutes}:${String(remainder).padStart(2, "0")}`;
}

function describeTime(seconds: number, t: Translator) {
  const totalSeconds = Math.max(
    0,
    Math.floor(Number.isFinite(seconds) ? seconds : 0),
  );
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const remainder = totalSeconds % 60;
  const parts = [];

  if (hours) parts.push(t("video.hours", { count: hours }));
  if (minutes) parts.push(t("video.minutes", { count: minutes }));
  parts.push(t("video.seconds", { count: remainder }));

  return parts.join(" ");
}
