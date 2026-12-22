"use client";

import * as React from "react";
import { motion, useReducedMotion } from "motion/react";
import { CheckIcon, MinusIcon, PlusIcon } from "lucide-react";
import { Key } from "@/components/agency/clip-desk";
import { Button } from "@/components/workspace/ui/button";
import { ANSWERS, type JudgeClip } from "../_data/clips";
import { changedWords, lengthOf, lineAt, useBack, useDoneKey, type Back } from "./back";
import { Remark, Replace } from "./bench";
import { Film } from "./film";
import { Mark, MarkerText } from "./marker-text";
import { EASE_OUT, Place } from "./pieces";
import { Return, State } from "./return";
import { useWords } from "./words";

/**
 * The page after the client read it. What they want changed is corrected in the text
 * itself: a word is retyped where it stands, a silence is a word one adds at the end.
 */
export function LinesBack() {
  const { w } = useWords();
  const back = useBack();
  useDoneKey(back);
  return (
    <div className="grid h-dvh grid-cols-[minmax(0,1fr)_300px] overflow-hidden bg-background text-foreground">
      <div className="flex min-w-0 flex-col">
        <header className="flex h-14 shrink-0 items-center pl-12">
          <Place line={<p className="text-[15px] text-muted-foreground">{w.sent(back.sent.length)}</p>} />
        </header>
        <main id="main-content" className="min-h-0 flex-1 overflow-y-auto pt-4 pr-10 pb-6 pl-12">
          <ol className="flex min-h-full flex-col gap-5">
            {back.sent.map((clip) => (
              <Row key={clip.id} clip={clip} back={back} />
            ))}
          </ol>
        </main>
      </div>
      <Return back={back} shape="column" />
    </div>
  );
}

function Row({ clip, back }: { clip: JudgeClip; back: Back }) {
  const { w } = useWords();
  const answer = ANSWERS[clip.id]!;
  const place = back.todo.findIndex((one) => one.id === clip.id);
  if (clip.id === back.clip.id) return <Open back={back} />;
  const fix = back.fixes[clip.id];
  const good = answer.state === "ok" || fix?.done;
  const retyped = fix?.done ? changedWords(lineAt(clip, 0, answer.at ?? 0), fix.line) : [];
  return (
    <li className="grid grid-cols-[104px_minmax(0,1fr)] items-center gap-5">
      <Film clip={clip} start={0} className="ml-auto h-14 w-[74px] rounded-sm" />
      <div className="min-w-0">
        <MarkerText show={answer.state !== "change" || good} className="text-[20px] leading-[1.25] font-semibold tracking-[-0.01em]">
          {answer.state === "no" ? (
            <Mark type="strike" className="text-muted-foreground">
              {clip.starts[0]!.say}
            </Mark>
          ) : good ? (
            <Mark type="underline">{clip.starts[0]!.say}</Mark>
          ) : (
            clip.starts[0]!.say
          )}
        </MarkerText>
        <p className="mt-1.5 flex items-center gap-2 text-[15px]">
          <State clip={clip} back={back} />
          {answer.note && !good ? <span className="truncate text-foreground/80">{answer.note}</span> : null}
          {retyped.map(([was, now]) => (
            <span key={was} className="text-foreground/80">
              <s className="text-muted-foreground decoration-destructive decoration-2">{was}</s> {now}
            </span>
          ))}
          {place >= 0 ? (
            <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => back.go(place)}>
              {w.openIt}
            </Button>
          ) : null}
        </p>
      </div>
    </li>
  );
}

function Open({ back }: { back: Back }) {
  const { w } = useWords();
  const reduced = useReducedMotion();
  const { clip, now, answer, fix } = back;
  const late = (answer.at ?? 0) > lengthOf(clip) / 2;
  const text = `${clip.starts[0]!.say} ${clip.rest}`;
  const line = lineAt(clip, 0, answer.at ?? 0);
  const from = text.indexOf(line);
  return (
    <motion.li
      key={clip.id}
      initial={reduced ? { opacity: 0 } : { opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.24, ease: EASE_OUT }}
      className="grid grid-cols-[208px_minmax(0,1fr)] gap-x-8 py-2"
    >
      <Film clip={now} start={0} full captions around={answer.at} className="aspect-[9/16] w-52 rounded-md" />
      <div className="grid min-w-0 grid-cols-[minmax(0,1fr)_232px] gap-x-8">
        <p className="text-[21px] leading-[1.55] tracking-[-0.006em]">
          {text.slice(0, from)}
          <Passage back={back} was={line} />
          {text.slice(from + line.length)}
          {late ? <Silence back={back} /> : null}
        </p>
        <Remark note={answer.note ?? ""} at={answer.at ?? 0} className={late ? "self-end" : "self-start"} />
        <div className="col-span-2 mt-6 flex items-stretch gap-3 self-end">
          <Button className="h-auto px-6 text-[16px]" onClick={() => back.done()}>
            <CheckIcon aria-hidden="true" />
            {w.done}
            <Key>G</Key>
          </Button>
          <Replace back={back} className="w-[340px]" />
        </div>
      </div>
    </motion.li>
  );
}

/** The words of that second. Pressing one retypes it; the old one stays, struck, until it is sent. */
function Passage({ back, was }: { back: Back; was: string }) {
  const { w } = useWords();
  const [typing, setTyping] = React.useState<number | null>(null);
  const before = was.split(" ");
  const after = back.fix.line.split(" ");
  const write = (index: number, word: string) => {
    setTyping(null);
    if (word.trim()) back.change({ line: after.map((one, at) => (at === index ? word.trim() : one)).join(" ") });
  };
  return (
    <span className="rounded-sm bg-primary/12 box-decoration-clone px-1 py-0.5">
      {after.map((word, index) => (
        <React.Fragment key={index}>
          {typing === index ? (
            <input
              autoFocus
              defaultValue={word}
              aria-label={w.caption}
              onBlur={(event) => write(index, event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") write(index, event.currentTarget.value);
                if (event.key === "Escape") setTyping(null);
              }}
              className="field-sizing-content rounded-sm bg-surface px-1 outline-2 outline-ring"
            />
          ) : (
            <>
              {before[index] !== word && before.length === after.length ? (
                <>
                  <s className="text-muted-foreground decoration-destructive decoration-2">{before[index]}</s>{" "}
                </>
              ) : null}
              <button
                type="button"
                onClick={() => setTyping(index)}
                className="rounded-sm outline-none hover:bg-primary/20 focus-visible:ring-2 focus-visible:ring-ring"
              >
                {before[index] !== word ? <strong className="font-semibold">{word}</strong> : word}
              </button>
            </>
          )}{" "}
        </React.Fragment>
      ))}
    </span>
  );
}

/** A silence is a word like another: it sits in the text, and it can be longer or shorter. */
function Silence({ back }: { back: Back }) {
  const { w } = useWords();
  const end = lengthOf(back.clip);
  const seconds = Math.round((back.fix.cut.end - end) * 2) / 2;
  const set = (value: number) => back.change({ cut: { ...back.fix.cut, end: end + Math.min(4, Math.max(0, value)) } });
  if (!seconds)
    return (
      <button
        type="button"
        onClick={() => set(1)}
        className="ml-1 inline-flex h-8 items-center gap-1 rounded-md border border-dashed border-foreground/35 px-2.5 align-middle text-[15px] text-foreground/80 outline-none hover:border-foreground/70 focus-visible:ring-2 focus-visible:ring-ring"
      >
        <PlusIcon aria-hidden="true" className="size-4" />
        {w.addSilence}
      </button>
    );
  return (
    <span className="ml-1 inline-flex h-8 items-center gap-0.5 rounded-md bg-action pr-1 pl-3 align-middle text-[15px] font-medium text-action-foreground">
      {w.silence(w.seconds(seconds))}
      {([-0.5, 0.5] as const).map((by) => (
        <button
          key={by}
          type="button"
          aria-label={by < 0 ? w.shorter : w.longer}
          onClick={() => set(seconds + by)}
          className="flex size-6 items-center justify-center rounded-sm outline-none first-of-type:ml-1.5 hover:bg-action-foreground/20 focus-visible:ring-2 focus-visible:ring-action-foreground"
        >
          {by < 0 ? <MinusIcon aria-hidden="true" className="size-4" /> : <PlusIcon aria-hidden="true" className="size-4" />}
        </button>
      ))}
    </span>
  );
}
