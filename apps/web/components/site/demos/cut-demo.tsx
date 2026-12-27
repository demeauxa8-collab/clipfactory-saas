"use client";

// The cut, on the words. The transcript is KokonutUI's Synced Transcript (MIT):
// speaker turns with a timecode, words in ink or in grey. Its playback is dropped. The
// strip under it is strip.tsx. The look is the site's own editing table (home
// page). The dialogue is invented and says so; no face goes with it.

import { Check, X } from "lucide-react";
import Image from "next/image";
import { useMemo, useState, type MouseEvent } from "react";

import type { CutDemoCopy } from "@/content/article";
import { clock, lengthOf, moveEdge, pullTo, sentenceNear, unitsOf, verdictAt, type Cut, type Edge } from "@/lib/cut";

import s from "./cut-demo.module.css";
import { Presets } from "./presets";
import { Stage } from "./stage";
import { Strip } from "./strip";

const TICK = 5;
/** Words on screen at once, as burned-in captions show them. */
const CAPTION = 5;
const EDGES = ["start", "end"] as const;

export function CutDemo({ copy }: { copy: CutDemoCopy }) {
  const units = useMemo(() => unitsOf(copy.turns), [copy.turns]);
  const total = units.at(-1)?.to ?? 1;
  const first = copy.presets[0];
  const [cut, setCut] = useState<Cut>({ start: first?.start ?? 0, end: first?.end ?? units.length - 1 });
  /** The edge moved last: its verdict is the one read out, and shown on a phone. */
  const [moved, setMoved] = useState<Edge>("start");

  const verdict = { start: verdictAt(copy.entries, cut.start), end: verdictAt(copy.exits, cut.end) };
  const label = { start: copy.inLabel, end: copy.outLabel };
  const seconds = { start: units[cut.start]!.from, end: units[cut.end]!.to };
  const at = (time: number) => (time / total) * 100;
  const length = lengthOf(units, cut);
  const preset = copy.presets.find((item) => item.start === cut.start && item.end === cut.end);

  const move = (edge: Edge, index: number) => {
    setMoved(edge);
    setCut((now) => moveEdge(now, edge, index, units.length));
  };
  const onPick = (event: MouseEvent) => {
    const touched = (event.target as HTMLElement).closest<HTMLElement>("[data-unit]");
    if (!touched) return;
    const next = pullTo(cut, Number(touched.dataset.unit));
    setMoved(next.start === cut.start ? "end" : "start");
    setCut(next);
  };

  /** What the viewer reads on that frame: the first words of the clip, or its last ones. */
  const caption = (edge: Edge) => {
    const words = units[cut[edge]]!.text.split(" ");
    return (edge === "start" ? words.slice(0, CAPTION) : words.slice(-CAPTION)).join(" ");
  };

  let index = -1;
  return (
    <Stage
      title={copy.title}
      label={copy.label}
      controls={
        <Presets
          label={copy.presetsLabel}
          options={copy.presets}
          value={preset?.id}
          onChange={(id) => {
            const chosen = copy.presets.find((item) => item.id === id);
            if (!chosen) return;
            // Say first what is wrong with the example, if something is.
            setMoved(verdictAt(copy.entries, chosen.start).ok ? "end" : "start");
            setCut({ start: chosen.start, end: chosen.end });
          }}
        />
      }
    >
      <div className={s.table}>
        {/* uikit-disable div-button: a shortcut for the pointer; the two sliders give the keyboard the same action. */}
        <div className={s.script} onClick={onPick}>
          {copy.turns.map((turn, i) => (
            <p key={i} className={s.turn}>
              <span className={s.time}>{clock(turn.units[0]!.from)}</span>
              <span className={s.who}>{copy.speakers[turn.who]}</span>
              <span className={s.words}>
                {turn.units.map((unit) => {
                  index += 1;
                  const here = index;
                  return (
                    <span
                      key={here}
                      data-unit={here}
                      data-kept={(here >= cut.start && here <= cut.end) || undefined}
                      data-in={here === cut.start || undefined}
                      data-out={here === cut.end || undefined}
                    >
                      {unit.text}
                      {here === cut.end ? null : " "}
                    </span>
                  );
                })}
              </span>
            </p>
          ))}
        </div>

        <div className={s.frames}>
          {EDGES.map((edge) => (
            <figure key={edge} className={s.frame} data-edge={edge}>
              <div className={s.screen}>
                <Image
                  src={`/media/podcast/mic-${units[cut[edge]]!.who}.jpg`}
                  alt=""
                  fill
                  sizes={edge === "end" ? "340px" : "240px"}
                  className={s.cover}
                />
                <span className={s.tag}>{edge === "start" ? copy.firstFrame : copy.lastFrame}</span>
                <p className={s.caption}>{caption(edge)}</p>
              </div>
              <figcaption>
                <span className={s.state} data-ok={verdict[edge].ok}>
                  {verdict[edge].ok ? <Check aria-hidden="true" /> : <X aria-hidden="true" />}
                  {label[edge]}
                </span>
                <span className={s.verdict}>{verdict[edge].text}</span>
              </figcaption>
            </figure>
          ))}
        </div>

        {/* It holds to the foot of the screen on a phone, where the start bar would cover the two handles: marked, the bar steps aside. */}
        <div className={s.timeline} data-start="">
          <div className={s.reading}>
            <p className={s.length}>
              <strong>{length} s</strong>
              <span>
                {copy.of} {Math.round(total)} s
              </span>
            </p>
            <p className={s.said} role="status">
              {verdict.start.ok && verdict.end.ok ? `${copy.good} ` : null}
              {verdict[moved].text}
            </p>
          </div>
          <Strip
            lit={[at(seconds.start), at(seconds.end)]}
            grips={EDGES.map((edge) => ({
              id: edge,
              at: at(seconds[edge]),
              label: label[edge],
              text: `${clock(seconds[edge])}, ${units[cut[edge]]!.text}`,
              chip: clock(seconds[edge]),
              now: cut[edge] + 1,
              min: 1,
              max: units.length,
            }))}
            ticks={Array.from({ length: Math.floor(total / TICK) + 1 }, (_, i) => ({
              at: at(i * TICK),
              label: i % 2 === 0 ? clock(i * TICK) : undefined,
            }))}
            onDrag={(edge, place) => move(edge as Edge, sentenceNear(units, edge as Edge, (place / 100) * total))}
            onStep={(edge, step) =>
              move(edge as Edge, step === "first" ? 0 : step === "last" ? units.length - 1 : cut[edge as Edge] + step)
            }
          >
            {units.map((unit) => (
              <i
                key={unit.index}
                className={s.block}
                data-who={unit.who}
                data-kept={(unit.index >= cut.start && unit.index <= cut.end) || undefined}
                style={{ left: `${at(unit.from)}%`, width: `${at(unit.to - unit.from)}%` }}
              />
            ))}
          </Strip>
        </div>
      </div>
    </Stage>
  );
}
