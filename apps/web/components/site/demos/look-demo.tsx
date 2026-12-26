"use client";

// One story, two openings, three looks: what lands in the customer's space. The
// clips are real files from the product's own renderer (apps/worker/app/pipeline/
// tracks), made from an invented story over the site's photographs of an empty
// studio: nothing here imitates a style, and nobody is shown under words they never
// said. Styles in Presets, time on the shared strip; the pair of players is
// hand-written, the libraries swept have single players and carousels.

import { Check, Pause, Play } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import type { LookDemoCopy } from "@/content/article";
import { clock } from "@/lib/cut";

import s from "./look-demo.module.css";
import { Presets } from "./presets";
import { Stage } from "./stage";
import { Strip } from "./strip";

const TICK = 5;
/** Where the demo waits: both clips have words on screen. */
const FIRST = 0.9;
/** How often a playing clip moves the strip, in ms. */
const BEAT = 60;

export function LookDemo({ copy }: { copy: LookDemoCopy }) {
  const [look, setLook] = useState(copy.looks[0]!.id);
  const [at, setAt] = useState(FIRST);
  const [kept, setKept] = useState<string>();
  const [playing, setPlaying] = useState(false);
  // The files weigh more than the page: they come with the first gesture, posters until then.
  const [wanted, setWanted] = useState(false);
  const players = useRef<Record<string, HTMLVideoElement | null>>({});
  const time = useRef(FIRST);

  const tracks = useMemo(
    () =>
      copy.versions.map((version) => {
        let from = 0;
        const phrases = version.phrases.map((phrase) => {
          const start = from;
          from += phrase.seconds;
          return { ...phrase, from: start, to: from };
        });
        return { ...version, phrases, length: from };
      }),
    [copy.versions],
  );
  const total = Math.max(...tracks.map((track) => track.length));
  const share = (seconds: number) => (seconds / total) * 100;
  const shown = (track: (typeof tracks)[number]) => track.phrases.find((phrase) => at < phrase.to) ?? track.phrases.at(-1)!;
  const style = copy.looks.find((item) => item.id === look)!;
  const several = tracks.length > 1;

  const everyPlayer = () => Object.values(players.current).filter((player) => player !== null);
  const seek = (seconds: number) => {
    time.current = Math.min(total - 0.05, Math.max(0, seconds));
    setAt(time.current);
    for (const player of everyPlayer()) if (player.readyState > 0) player.currentTime = time.current;
  };
  const stop = () => {
    setPlaying(false);
    for (const player of everyPlayer()) player.pause();
  };
  const start = () => {
    setWanted(true);
    if (time.current > total - 0.4) seek(0);
    setPlaying(true);
  };

  useEffect(() => {
    if (!playing) return;
    for (const player of everyPlayer()) void player.play().catch(() => setPlaying(false));
    const beat = setInterval(() => {
      const [first, ...others] = everyPlayer();
      if (!first || first.readyState < 2) return;
      if (first.ended || first.currentTime >= total) return stop();
      time.current = first.currentTime;
      setAt(first.currentTime);
      // Two files, one time: whichever drifts is brought back.
      for (const other of others) if (Math.abs(other.currentTime - first.currentTime) > 0.12) other.currentTime = first.currentTime;
    }, BEAT);
    return () => clearInterval(beat);
    // A new style is a new pair of files: play them where the others were.
  }, [playing, look, total]);

  return (
    <Stage
      title={copy.title}
      label={copy.label}
      controls={
        copy.looks.length > 1 ? (
          <Presets
            label={copy.looksLabel}
            options={copy.looks}
            value={look}
            onChange={(id) => {
              setWanted(true);
              setLook(id as typeof look);
            }}
          />
        ) : undefined
      }
    >
      <div className={s.table}>
        <div className={s.versions}>
          {tracks.map((track) => {
            const file = `${copy.files}/${track.id}-${look}`;
            const picture = (
              <span className={s.screen}>
                <video
                  key={file}
                  ref={(player) => {
                    players.current[track.id] = player;
                  }}
                  src={wanted ? `${file}.mp4` : undefined}
                  poster={`${file}.webp`}
                  width={540}
                  height={960}
                  muted
                  playsInline
                  preload="auto"
                  aria-hidden="true"
                  onLoadedMetadata={(event) => {
                    event.currentTarget.currentTime = time.current;
                  }}
                />
              </span>
            );
            return several ? (
              <button
                key={track.id}
                type="button"
                aria-pressed={kept === track.id}
                data-left={(kept !== undefined && kept !== track.id) || undefined}
                onClick={() => setKept(kept === track.id ? undefined : track.id)}
              >
                {picture}
                <span className={s.name}>
                  {track.label}
                  <span>
                    {kept === track.id ? <Check aria-hidden="true" /> : null}
                    {kept === track.id ? copy.kept : copy.keep}
                  </span>
                </span>
              </button>
            ) : (
              <div key={track.id}>{picture}</div>
            );
          })}
        </div>

        <div className={s.time}>
          <button type="button" className={s.play} onClick={playing ? stop : start}>
            {playing ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
            {playing ? copy.pause : copy.play}
          </button>
          <Strip
            lit={[0, 0]}
            grips={[
              {
                id: "time",
                at: wanted ? share(at) : 0,
                label: copy.scrub,
                text: tracks.map((track) => `${track.label}: ${shown(track).text}`).join(" · "),
                chip: clock(at),
                now: Math.round(at),
                min: 0,
                max: Math.floor(total),
              },
            ]}
            ticks={Array.from({ length: Math.floor(total / TICK) + 1 }, (_, i) => ({ at: share(i * TICK), label: clock(i * TICK) }))}
            onDrag={(_, place) => {
              setWanted(true);
              stop();
              seek((place / 100) * total);
            }}
            onStep={(_, step) => {
              setWanted(true);
              stop();
              seek(step === "first" ? 0 : step === "last" ? total : Math.round(time.current) + step);
            }}
          >
            {tracks.map((track, row) => (
              <span key={track.id} className={s.track} data-of={tracks.length} data-row={row} aria-hidden="true">
                {track.phrases.map((phrase) => (
                  <i
                    key={phrase.from}
                    data-strong={phrase.strong || undefined}
                    data-now={phrase === shown(track) || undefined}
                    style={{ left: `${share(phrase.from)}%`, width: `${share(phrase.seconds)}%` }}
                  />
                ))}
              </span>
            ))}
          </Strip>
          <p>{copy.strongLabel}</p>
        </div>

        <div className={s.words}>
          <p>
            <strong>{style.label}.</strong> {style.text}
          </p>
          <div className={s.scripts}>
            {tracks.map((track) => (
              <section key={track.id} data-left={(kept !== undefined && kept !== track.id) || undefined}>
                <h3>{track.label}</h3>
                <p>{track.text}</p>
                <ol>
                  {track.phrases.map((phrase) => (
                    <li key={phrase.from}>
                      {/* A shortcut for the pointer; the keyboard moves the same time on the strip. */}
                      <button
                        type="button"
                        tabIndex={-1}
                        data-strong={phrase.strong || undefined}
                        data-now={phrase === shown(track) || undefined}
                        onClick={() => {
                          setWanted(true);
                          seek(phrase.from + 0.3);
                        }}
                      >
                        {phrase.text}
                      </button>
                    </li>
                  ))}
                </ol>
              </section>
            ))}
          </div>
        </div>
      </div>
    </Stage>
  );
}
