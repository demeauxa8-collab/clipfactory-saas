"use client";

import * as React from "react";
import { motion, useReducedMotion } from "motion/react";
import { CheckIcon, FilmIcon, UploadIcon } from "lucide-react";
import { Key } from "@/components/agency/clip-desk";
import { Button } from "@/components/workspace/ui/button";
import { Input } from "@/components/workspace/ui/input";
import { cn } from "@/lib/utils";
import { CLIENT } from "../_data/clips";
import { lengthOf, type Back } from "./back";
import { EASE_OUT } from "./pieces";
import { clock, Trimmer } from "./trimmer";
import { useWords } from "./words";

/**
 * The client's words, pinned to the second they are about. From SmoothUI's Figma Comment
 * (`npx shadcn@latest add @smoothui/figma-comment`): the bubble with its square corner on
 * the pinned point. Always open here, since it is the reason one is on this screen.
 */
export function Remark({ note, at, className, big = false }: { note: string; at: number; className?: string; big?: boolean }) {
  const { w } = useWords();
  return (
    <figure className={cn("text-left", className)}>
      <figcaption className="flex items-center gap-2 text-[15px]">
        <span
          aria-hidden="true"
          className="flex size-7 items-center justify-center rounded-full rounded-bl-none bg-foreground text-[13px] font-semibold text-background"
        >
          {CLIENT.first[0]}
        </span>
        <span className="font-semibold">{CLIENT.first}</span>
        <span className="text-muted-foreground">{w.at(clock(at))}</span>
      </figcaption>
      <blockquote
        className={cn(
          "mt-2.5 text-pretty",
          big ? "text-[34px] leading-[1.1] font-[650] tracking-[-0.026em]" : "text-[20px] leading-[1.28] font-medium tracking-[-0.012em]",
        )}
      >
        {note}
      </blockquote>
    </figure>
  );
}

/**
 * The editor's own export instead of ours. From Arc UI's File dropzone
 * (`npx shadcn@latest add @uiarc/file-dropzone`): one target that takes a click or a drop,
 * tells it is being aimed at, and turns into the file it received.
 */
export function Replace({ back, className }: { back: Back; className?: string }) {
  const { w } = useWords();
  const [over, setOver] = React.useState(false);
  const input = React.useRef<HTMLInputElement>(null);
  const depth = React.useRef(0);
  const take = (file: File | undefined) => file && back.change({ file: file.name });
  return (
    <div
      onDragEnter={(event) => {
        event.preventDefault();
        depth.current++;
        setOver(true);
      }}
      onDragOver={(event) => event.preventDefault()}
      onDragLeave={() => {
        depth.current--;
        if (depth.current <= 0) setOver(false);
      }}
      onDrop={(event) => {
        event.preventDefault();
        depth.current = 0;
        setOver(false);
        take(event.dataTransfer.files[0]);
      }}
      className={className}
    >
      <button
        type="button"
        onClick={() => input.current?.click()}
        className={cn(
          "flex min-h-14 w-full items-center gap-3 rounded-md border border-dashed border-foreground/35 px-4 py-2.5 text-left outline-none hover:border-foreground/70 hover:bg-foreground/4 focus-visible:ring-2 focus-visible:ring-ring",
          over && "border-solid border-primary bg-primary/10",
        )}
      >
        {back.fix.file ? (
          <FilmIcon aria-hidden="true" className="size-5 shrink-0 text-primary" />
        ) : (
          <UploadIcon aria-hidden="true" className="size-5 shrink-0 text-muted-foreground" />
        )}
        <span className="min-w-0">
          <span className="block truncate text-[15px] font-medium">{back.fix.file ?? w.replace}</span>
          <span className="block text-[13px] text-muted-foreground">{back.fix.file ? w.replaced : w.replaceHint}</span>
        </span>
      </button>
      <input
        ref={input}
        type="file"
        accept="video/mp4,video/quicktime"
        className="sr-only"
        tabIndex={-1}
        aria-label={w.replace}
        onChange={(event) => take(event.target.files?.[0])}
      />
    </div>
  );
}

/** The caption the client was reading at that second. One line, corrected in place. */
export function Caption({ back, className }: { back: Back; className?: string }) {
  const { w } = useWords();
  const id = React.useId();
  return (
    <div className={className}>
      <label htmlFor={id} className="text-[14px] text-muted-foreground">
        {w.caption}
      </label>
      <Input
        id={id}
        value={back.fix.line}
        onChange={(event) => back.change({ line: event.target.value })}
        className="mt-1.5 h-11 text-[16px]"
      />
    </div>
  );
}

/** Beside the film: what was asked, the clip's two ends, the words of that second, or one's own file. */
export function Bench({ back, className }: { back: Back; className?: string }) {
  const { w } = useWords();
  const reduced = useReducedMotion();
  const { clip, answer, fix } = back;
  return (
    <motion.section
      key={clip.id}
      initial={reduced ? { opacity: 0 } : { opacity: 0, x: -16 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ duration: 0.24, ease: EASE_OUT }}
      className={cn("flex flex-col", className)}
    >
      <Remark note={answer.note ?? ""} at={answer.at ?? 0} />
      {/* The tool this remark needs comes first. */}
      <div className={cn("flex gap-6", answer.misheard ? "flex-col-reverse" : "flex-col")}>
        <div className="mt-12 px-4">
          <Trimmer
            seconds={lengthOf(clip)}
            cut={fix.cut}
            onCut={(cut) => back.change({ cut })}
            strip={clip.strip}
            pin={answer.at}
          />
        </div>
        <Caption back={back} className={answer.misheard ? "mt-8" : undefined} />
      </div>
      <Button className="mt-6 h-12 self-start px-6 text-[16px]" onClick={() => back.done()}>
        <CheckIcon aria-hidden="true" />
        {w.done}
        <Key>G</Key>
      </Button>
      <Replace back={back} className="mt-auto" />
    </motion.section>
  );
}
