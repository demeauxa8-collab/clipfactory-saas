"use client";

import * as React from "react";
import { motion, useReducedMotion } from "motion/react";
import { ArrowDownIcon, CheckIcon } from "lucide-react";
import { Key } from "@/components/agency/clip-desk";
import { Button } from "@/components/workspace/ui/button";
import { ANSWERS } from "../_data/clips";
import { lengthOf, useBack, useDoneKey } from "./back";
import { Caption, Remark, Replace } from "./bench";
import { Slit, SLIT } from "./feed";
import { Film } from "./film";
import { EASE_OUT, Place } from "./pieces";
import { Return } from "./return";
import { Trimmer } from "./trimmer";
import { useWords } from "./words";

/**
 * The feed after the client answered holds only what they want changed. The film plays the
 * second they named, again and again, and its own edge is the ruler that lengthens it.
 */
export function FeedBack() {
  const { w } = useWords();
  const reduced = useReducedMotion();
  const back = useBack();
  const { clip, now, answer, fix, todo, at } = back;
  useDoneKey(back);
  const after = todo[at + 1];
  const before = todo[at - 1];
  const hang = Math.min(1, (answer.at ?? 0) / lengthOf(clip));
  return (
    <main
      id="main-content"
      className="grid h-dvh grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] overflow-hidden bg-background text-foreground"
    >
      <section className="flex min-w-0 flex-col py-6 pr-28 pl-12">
        <Place line={<p className="text-[15px] text-muted-foreground">{w.toFix(at, todo.length)}</p>} />
        {/* Time runs down the film, and the remark hangs at its second. */}
        <div className="relative mt-6 flex-1">
          <motion.div
            key={clip.id}
            initial={reduced ? { opacity: 0 } : { opacity: 0, x: 16 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ duration: 0.24, ease: EASE_OUT }}
            className="absolute inset-x-0"
            style={{ top: `${hang * 100}%`, translate: `0 -${hang * 100}%` }}
          >
            <Remark note={answer.note ?? ""} at={answer.at ?? 0} big />
            {answer.misheard ? <Caption back={back} className="mt-7" /> : null}
            <Button className="mt-8 h-14 w-full text-[17px]" onClick={() => back.done()}>
              <CheckIcon aria-hidden="true" className="size-5!" />
              {w.done}
              <Key className="size-6 text-[12px]">G</Key>
            </Button>
          </motion.div>
        </div>
      </section>

      <section
        className="relative grid gap-2"
        style={{
          gridTemplateRows: `${SLIT}px minmax(0,1fr) ${SLIT}px`,
          width: `calc((100dvh - ${SLIT * 2 + 16}px) * 9 / 16)`,
        }}
      >
        <Slit clip={before} start={0} edge="bottom">
          {before ? (
            <span className="flex items-center gap-2">
              <CheckIcon aria-hidden="true" className="size-4" strokeWidth={3} />
              {w.fixed}
            </span>
          ) : null}
        </Slit>
        <div className="relative">
          <motion.div
            key={clip.id}
            initial={reduced ? { opacity: 0 } : { opacity: 0, y: 60 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.28, ease: EASE_OUT }}
            className="absolute inset-0"
          >
            <Film clip={now} start={0} full captions around={answer.at} className="size-full rounded-md" />
          </motion.div>
          <Trimmer
            axis="y"
            seconds={lengthOf(clip)}
            cut={fix.cut}
            onCut={(cut) => back.change({ cut })}
            strip={clip.strip}
            pin={answer.at}
            className="absolute! inset-y-4 -left-16"
          />
        </div>
        <Slit clip={after} start={0} edge="top">
          {after ? (
            <span className="flex min-w-0 items-center gap-2">
              <ArrowDownIcon aria-hidden="true" className="size-4 shrink-0" />
              <span className="truncate">{ANSWERS[after.id]!.note}</span>
            </span>
          ) : null}
        </Slit>
      </section>

      <section className="flex min-w-0 flex-col items-end justify-between py-6 pr-12 pl-10">
        <Return back={back} shape="corner" />
        <Replace back={back} className="w-full max-w-[340px]" />
      </section>
    </main>
  );
}
