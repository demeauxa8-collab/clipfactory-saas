"use client";

import * as React from "react";
import { ArrowLeftIcon, CheckIcon, PencilIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { Input, Textarea } from "@/components/workspace/ui/input";
import { cn } from "@/lib/utils";
import { ClipDesk, DeskProgress, TwoWays } from "./clip-desk";
import { ClipFrame } from "./clip-frame";
import { ClipStage, useLeaving, type Release } from "./clip-stage";
import { useAgency } from "./context";
import { copy, watchTime } from "./copy";
import type { Step } from "./progress";
import type { Clip } from "./types";

const t = copy.client;
type Answer = { yes: true } | { yes: false; text: string };

/**
 * The page behind the link. Whoever opens it has never seen ClipFactory, is
 * probably on a phone and between two things: no account, no menu, two buttons.
 */
export function ClientReview({ campaignId, send }: { campaignId: string; send?: () => Promise<boolean> }) {
  const agency = useAgency();
  const campaign = agency.campaigns.find((entry) => entry.id === campaignId);
  const link = agency.links.find((entry) => entry.campaignId === campaignId);
  const clips = (link?.clipIds ?? []).flatMap((id) => agency.clips.filter((clip) => clip.id === id));
  const [name, setName] = React.useState(campaign?.contact.first ?? "");
  const [started, setStarted] = React.useState(false);
  /** A clip opened on purpose: going back one, changing an answer, or one that did not go through. */
  const [at, setAt] = React.useState<string | null>(null);
  const [failed, setFailed] = React.useState<{ id: string; answer: Answer } | null>(null);

  if (!campaign || !link || !clips.length)
    return (
      <Frame agency={agency.name} center>
        <h1 className="text-[24px] font-semibold tracking-[-0.02em]">{t.expired.title}</h1>
        <p className="mt-1 text-muted-foreground">{t.expired.body(agency.name)}</p>
      </Frame>
    );

  const open = clips.find((entry) => entry.state === "sent");
  const clip = clips.find((entry) => entry.id === at) ?? open;

  // The next clip shows at once; an answer that did not go through brings its clip back.
  const answer = async (reply: Answer) => {
    if (!clip) return;
    agency.answer(clip.id, reply);
    setAt(null);
    setFailed(null);
    if (send && !(await send())) {
      agency.answer(clip.id, null);
      setAt(clip.id);
      setFailed({ id: clip.id, answer: reply });
    }
  };

  if (!clip)
    return (
      <End
        agency={agency.name}
        clips={clips}
        name={name}
        onEdit={(id) => {
          setStarted(true);
          setAt(id);
        }}
      />
    );
  if (!started && !at)
    return (
      <Intro
        agency={agency.name}
        clips={clips}
        done={clips.filter((entry) => entry.state !== "sent").length}
        name={name}
        onName={setName}
        onStart={() => setStarted(true)}
      />
    );
  return (
    <Review
      agency={agency.name}
      clips={clips}
      clip={clip}
      failed={failed?.id === clip.id ? failed.answer : undefined}
      onBack={setAt}
      onAnswer={(reply) => void answer(reply)}
    />
  );
}

function Brand({ children, className }: { children: string; className?: string }) {
  return <p className={cn("flex h-14 shrink-0 items-center px-6 text-[15px] font-semibold", className)}>{children}</p>;
}

function Frame({ agency, center = false, children }: { agency: string; center?: boolean; children: React.ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <Brand>{agency}</Brand>
      <main
        className={`mx-auto flex w-full max-w-[468px] flex-1 flex-col px-6 pb-[max(2rem,env(safe-area-inset-bottom))] text-[16px] leading-relaxed ${center ? "justify-center" : "pt-6"}`}
      >
        {children}
      </main>
    </div>
  );
}

function Intro({
  agency,
  clips,
  done,
  name,
  onName,
  onStart,
}: {
  agency: string;
  clips: Clip[];
  done: number;
  name: string;
  onName: (name: string) => void;
  onStart: () => void;
}) {
  const id = React.useId();
  const [missing, setMissing] = React.useState(false);
  return (
    <Frame agency={agency} center>
      <div aria-hidden="true" className="flex gap-1.5">
        {clips.slice(0, 5).map((clip) => (
          <ClipFrame key={clip.id} clip={clip} className="max-w-24 min-w-0 flex-1" />
        ))}
      </div>
      <h1 className="mt-6 text-[30px] leading-tight font-semibold tracking-[-0.025em]">{t.title(clips.length)}</h1>
      <p className="mt-1 text-muted-foreground">{t.how(clips.length)}</p>
      <form
        className="mt-6"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          if (name.trim()) onStart();
          else setMissing(true);
        }}
      >
        <label htmlFor={id} className="text-[14px] font-medium">
          {t.name}
        </label>
        <Input
          id={id}
          value={name}
          autoComplete="given-name"
          aria-invalid={missing || undefined}
          aria-describedby={`${id}-hint`}
          onChange={(event) => {
            onName(event.target.value);
            setMissing(false);
          }}
          className="mt-1.5 h-11 text-[16px]"
        />
        <p
          id={`${id}-hint`}
          role={missing ? "alert" : undefined}
          className={`mt-1.5 text-[13px] ${missing ? "text-destructive" : "text-muted-foreground"}`}
        >
          {missing ? t.nameError : t.nameHint(agency)}
        </p>
        <Button type="submit" className="mt-5 h-13 w-full text-[16px] max-md:h-13">
          {done ? t.resume(done + 1) : t.start(clips.length)}
        </Button>
      </form>
      <p className="mt-3 text-center text-[14px] text-muted-foreground">{t.footnote(watchTime(clips))}</p>
    </Frame>
  );
}

function Review({
  agency,
  clips,
  clip,
  failed,
  onBack,
  onAnswer,
}: {
  agency: string;
  clips: Clip[];
  clip: Clip;
  /** The answer that did not go through: nothing typed is lost. */
  failed?: Answer;
  onBack: (id: string) => void;
  onAnswer: (answer: Answer) => void;
}) {
  const mediaRef = React.useRef<HTMLVideoElement>(null);
  const leaving = useLeaving(mediaRef);
  const [writing, setWriting] = React.useState(false);
  const index = clips.findIndex((entry) => entry.id === clip.id);
  const previous = clips[index - 1];

  React.useEffect(() => setWriting(failed?.yes === false), [clip.id, failed]);

  const yes = (release: Release = { x: 0, velocity: 0 }) => {
    leaving.send("yes", release);
    onAnswer({ yes: true });
  };
  const ask = () => {
    mediaRef.current?.pause();
    setWriting(true);
  };
  const position = copy.triage.progress(index + 1, clips.length);
  const progress = {
    steps: clips.map((entry): Step =>
      entry.id === clip.id ? "current" : entry.state === "approved" ? "yes" : entry.state === "changes" ? "no" : "todo",
    ),
    spoken: position,
    position,
    back: previous ? (
      <Button
        variant="ghost"
        size="icon"
        className="-ml-2"
        aria-label={t.back}
        title={t.back}
        onClick={() => onBack(previous.id)}
      >
        <ArrowLeftIcon aria-hidden="true" />
      </Button>
    ) : null,
  };

  return (
    <div className="flex h-dvh flex-col">
      <div className="flex items-center max-md:hidden">
        <Brand className="flex-1">{agency}</Brand>
        <DeskProgress {...progress} className="w-90 max-lg:w-64" />
        <span className="flex-1" />
      </div>
      <ClipDesk
        heading={t.title(clips.length)}
        progress={progress}
        stage={
          <>
            <ClipStage
              clip={clip}
              next={clips.slice(index + 1).find((entry) => entry.state === "sent")}
              labels={{ yes: t.yes, no: t.change }}
              onDecide={writing ? undefined : (verdict, release) => (verdict === "yes" ? yes(release) : ask())}
              mediaRef={mediaRef}
            />
            {leaving.layer}
          </>
        }
        title={clip.title}
        meta={clip.state === "sent" ? watchTime([clip]) : t.given(clip.state === "changes" ? t.change : t.yes)}
        asking={writing}
      >
        {writing ? (
          <ChangeForm
            key={clip.id}
            initial={failed?.yes === false ? failed.text : (clip.note?.text ?? "")}
            failed={Boolean(failed)}
            onCancel={() => {
              setWriting(false);
              void mediaRef.current?.play().catch(() => undefined);
            }}
            onSubmit={(text) => {
              leaving.send("no");
              onAnswer({ yes: false, text });
            }}
          />
        ) : (
          <>
            <TwoWays
              no={{ label: t.change, icon: PencilIcon, onPress: ask }}
              yes={{ label: t.yes, icon: CheckIcon, onPress: () => yes() }}
            />
            {failed ? (
              <p role="alert" className="mt-3 text-[14px] text-destructive">
                {t.failed}
              </p>
            ) : null}
          </>
        )}
      </ClipDesk>
    </div>
  );
}

/** Four usual answers to press, or a few words. One of the two is enough. */
function ChangeForm({
  initial,
  failed,
  onCancel,
  onSubmit,
}: {
  initial: string;
  failed: boolean;
  onCancel: () => void;
  onSubmit: (text: string) => void;
}) {
  const id = React.useId();
  const [picked, setPicked] = React.useState<string[]>(() => t.quick.filter((reason) => initial.includes(reason)));
  const [text, setText] = React.useState(() =>
    t.quick.reduce<string>((left, reason) => left.replace(reason, ""), initial).replace(/^[\s,.:]+/, ""),
  );
  const [error, setError] = React.useState<string | null>(failed ? t.failed : null);
  const word = picked.includes(t.word);
  const fieldRef = React.useRef<HTMLTextAreaElement>(null);
  return (
    <form
      className="md:mt-6"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        const message = [picked.join(", "), text.trim()]
          .filter(Boolean)
          .join(word && picked.length === 1 ? " : " : ". ");
        if (message && (!word || text.trim())) return onSubmit(message);
        setError(word ? t.wordError : t.commentError);
        fieldRef.current?.focus();
      }}
    >
      <fieldset>
        <legend className="text-[16px] font-semibold">{t.changeTitle}</legend>
        <div className="mt-2 grid grid-cols-2 gap-2">
          {t.quick.map((reason) => {
            const on = picked.includes(reason);
            return (
              <Button
                key={reason}
                type="button"
                variant="outline"
                aria-pressed={on}
                className="justify-start px-3 aria-pressed:border-foreground max-md:px-3"
                onClick={() => {
                  setPicked((now) => (on ? now.filter((entry) => entry !== reason) : [...now, reason]));
                  setError(null);
                  if (reason === t.word && !on) fieldRef.current?.focus();
                }}
              >
                {on ? <CheckIcon aria-hidden="true" /> : null}
                {reason}
              </Button>
            );
          })}
        </div>
      </fieldset>
      <label htmlFor={id} className="mt-3 block text-[14px] font-medium">
        {word ? t.wordLabel : t.comment}
      </label>
      <Textarea
        ref={fieldRef}
        id={id}
        value={text}
        placeholder={word ? t.wordPlaceholder : t.commentPlaceholder}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        onChange={(event) => {
          setText(event.target.value);
          setError(null);
        }}
        className="mt-1.5"
      />
      {error ? (
        <p id={`${id}-error`} role="alert" className="mt-1.5 text-[13px] text-destructive">
          {error}
        </p>
      ) : null}
      <div className="mt-3 grid grid-cols-[auto_1fr] gap-3">
        <Button type="button" variant="outline" className="h-12 max-md:h-12" onClick={onCancel}>
          {t.cancel}
        </Button>
        <Button type="submit" className="h-12 text-[16px] max-md:h-12">
          {t.submit}
        </Button>
      </div>
    </form>
  );
}

/** The end says it is over, repeats what was answered, and lets a change of mind in. */
function End({
  agency,
  clips,
  name,
  onEdit,
}: {
  agency: string;
  clips: Clip[];
  name: string;
  onEdit: (id: string) => void;
}) {
  const asked = clips.filter((clip) => clip.state === "changes");
  const approved = clips.length - asked.length;
  return (
    <Frame agency={agency}>
      <h1 className="text-[30px] leading-tight font-semibold tracking-[-0.025em]">
        {/* A long first name stays in one piece as long as it fits. */}
        {t.end.thanks} <span className="inline-block">{name.trim()},</span> {t.end.over}
      </h1>
      <p className="mt-2 text-muted-foreground">{t.endBody(agency)}</p>
      <h2 className="mt-6 text-[17px] font-medium">
        {[approved ? t.approved(approved) : null, asked.length ? t.asked(asked.length) : null]
          .filter(Boolean)
          .join(", ")}
      </h2>
      <ul className="mt-3 divide-y divide-border border-y border-border">
        {clips.map((clip) => {
          const no = clip.state === "changes";
          const Icon = no ? PencilIcon : CheckIcon;
          return (
            <li key={clip.id} className="flex items-center gap-3 py-2.5">
              <ClipFrame clip={clip} className="w-9 shrink-0" />
              <div className="min-w-0 flex-1 text-[14px] leading-snug">
                <p className="line-clamp-1">{clip.title}</p>
                <p className="mt-0.5 flex items-center gap-1.5 text-[13px] text-muted-foreground">
                  <Icon aria-hidden="true" className="size-3.5 shrink-0" />
                  <span className="line-clamp-1">{no ? clip.note?.text : t.yes}</span>
                </p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                className="-mr-2.5"
                onClick={() => onEdit(clip.id)}
                aria-label={`${t.edit} : ${clip.title}`}
              >
                {t.editShort}
              </Button>
            </li>
          );
        })}
      </ul>
    </Frame>
  );
}
