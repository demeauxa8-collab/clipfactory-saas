"use client";

import * as React from "react";
import { CheckIcon, CopyIcon, ExternalLinkIcon, MailIcon } from "lucide-react";
import { Problem } from "@/components/workspace/problem";
import { ActButton } from "@/components/workspace/prospects/act-button";
import { Bar } from "@/components/workspace/prospects/bar";
import { CorrectMessage, MessageEditor, useDrafts } from "@/components/workspace/prospects/message-editor";
import { FilmBubble, TheirPhone, type Said } from "@/components/workspace/prospects/their-phone";
import type { ActOnProspect } from "@/components/workspace/prospects/use-prospect";
import { Button } from "@/components/workspace/ui/button";
import { Input } from "@/components/workspace/ui/input";
import { copySelection } from "@/lib/clipboard";
import { useI18n } from "@/lib/i18n/client";
import { plain } from "@/lib/typeset";
import { cn } from "@/lib/utils";
import {
  clipGoesAlong,
  holesIn,
  isEmail,
  minutesIn,
  mostCharacters,
  roadTo,
  type Letter,
  type Prospect,
  type Road,
  type Writing,
} from "@/lib/workspace/prospects";
import { sourceUrlAt } from "@/lib/workspace/video";

/** The two best writings; the ones left aside come when they are asked for. */
const OFFERED = 2;

/**
 * A message on their phone, until it has left. One writing is chosen on the locked screen,
 * corrected in its bubble, copied while the place it is sent from opens, then said to be sent.
 */
export function MessageToSend({
  letter,
  prospect,
  who,
  from,
  source,
  still,
  thread,
  film,
  file,
  stale,
  act,
  children,
}: {
  letter: Letter;
  prospect: Prospect;
  who: string;
  from: string;
  /** The video the clip comes from. */
  source: string | null;
  still: string | null;
  thread: Said[];
  /** The clip that travels with the message, as they see it. */
  film: Said["film"];
  /** How the account takes that clip: it is joined by hand. */
  file: React.ReactNode;
  /** It speaks of the version that stays: said beside the button that would send it, which is in sight from the films. */
  stale: { said: string; again: React.ReactNode } | null;
  act: ActOnProspect;
  /** Between the phone and the bar: what else can be done about this message. */
  children?: React.ReactNode;
}) {
  const { t } = useI18n();
  const id = React.useId();
  const { drafts, state, change, save } = useDrafts(letter);
  const [at, setAt] = React.useState(0);
  const [all, setAll] = React.useState(false);
  const [copied, setCopied] = React.useState(false);
  const [wrong, setWrong] = React.useState<string | null>(null);
  const leaving = React.useRef(false);
  const writing = drafts[at]!;
  const { network, kind } = letter;
  const most = mostCharacters(network, kind);
  const said = { text: plain(writing.text), subject: plain(writing.subject) };
  const road = roadTo(prospect, network, said);
  const spare = drafts.length - OFFERED;
  const hole = holesIn(writing.text)[0];

  function edit(words: Partial<Writing>) {
    change(at, words);
    setWrong(null);
    setCopied(false);
  }

  /** Puts the cursor on what they should not receive as it is: a hole, the end of a note too long. */
  function holdBack(): boolean {
    const { text } = writing;
    const [message, start, end] = !text.trim()
      ? [t("ws.prospects.message.empty"), 0, 0]
      : hole
        ? [t("ws.prospects.message.hole", { hole: hole.said }), hole.at, hole.at + hole.said.length]
        : most && text.length > most
          ? [t("ws.prospects.message.tooLong", { most, count: text.length - most }), most, text.length]
          : [null, 0, 0];
    setWrong(message);
    if (!message) return false;
    const field = document.getElementById(id) as HTMLTextAreaElement;
    field.focus();
    field.setSelectionRange(start, end);
    return true;
  }

  function leave(event: React.MouseEvent) {
    if (holdBack()) return event.preventDefault();
    if (road.place !== "mail" && !copySelection(said.text)) {
      event.preventDefault();
      return setWrong(t("ws.bench.copyFailed"));
    }
    setCopied(true);
  }

  async function sent() {
    if (leaving.current || holdBack()) return;
    leaving.current = true;
    try {
      // What left is what is kept, down to the last word typed.
      const problem = await save();
      if (problem) return setWrong(problem.message);
      await act.run("sent", () => act.sent({ network, letter_id: letter.id, at }));
    } finally {
      leaving.current = false;
    }
  }

  return (
    <>
      <TheirPhone
        who={who}
        from={from}
        network={network}
        still={still}
        choices={all ? drafts : drafts.slice(0, OFFERED)}
        chosen={at}
        onChoose={(index) => {
          setAt(index);
          setWrong(null);
          setCopied(false);
        }}
        more={
          spare > 0 && !all ? (
            <button
              type="button"
              onClick={() => setAll(true)}
              className="mx-auto mt-2 block rounded-sm px-2 py-1 text-[13px] font-medium underline underline-offset-4 outline-none hover:no-underline focus-visible:ring-2 focus-visible:ring-film-foreground max-md:py-3"
            >
              {t("ws.prospects.message.more", { count: spare })}
            </button>
          ) : null
        }
        thread={thread}
        tool={<CorrectMessage id={id} state={state} />}
      >
        <MessageEditor
          key={at}
          id={id}
          writing={writing}
          mail={network === "email"}
          wrong={wrong !== null}
          onChange={edit}
          onLeave={() => void save()}
        />
        {most ? (
          <p
            className={cn(
              "px-1 text-right text-[13px] text-muted-foreground tabular-nums",
              writing.text.length > most && "font-medium text-destructive",
            )}
          >
            {t("ws.prospects.message.room", { count: writing.text.length, most })}
          </p>
        ) : null}
        {film ? <FilmBubble {...film} /> : null}
      </TheirPhone>

      <div className="mt-3 space-y-1 text-[13px] leading-relaxed text-pretty text-muted-foreground">
        {state !== null && typeof state === "object" ? (
          <p role="alert" className="text-destructive">
            {state.message}
          </p>
        ) : null}
        {!clipGoesAlong(network, kind) && kind === "first" ? (
          <p>{t("ws.prospects.message.words", { network: t(`ws.prospects.networks.${network}`) })}</p>
        ) : null}
        {source ? <ToCheck source={source} text={writing.text} /> : null}
      </div>

      {children}

      <Bar>
        {road.place === "address" ? (
          <TheirAddress road={road} act={act} />
        ) : (
          <>
            <div className="mb-2 flex items-center gap-3">
              <p role="status" className="min-w-0 flex-1 text-[13px] leading-relaxed text-pretty text-muted-foreground">
                {wrong ? (
                  <span className="text-destructive">{wrong}</span>
                ) : copied && road.place !== "mail" ? (
                  t("ws.prospects.road.copied")
                ) : hole ? (
                  t("ws.prospects.message.hole", { hole: hole.said })
                ) : stale ? (
                  <span className="font-medium text-foreground">{stale.said}</span>
                ) : (
                  t(`ws.prospects.road.how.${howTo(road, letter)}`, { who })
                )}
              </p>
              {stale?.again}
            </div>
            {act.error ? <Problem error={act.error} className="mb-2" /> : null}
            {file ? <div className="mb-2">{file}</div> : null}
            <div className="flex gap-2">
              <Button
                asChild
                size="lg"
                variant={copied ? "outline" : "default"}
                className={cn("min-w-0 px-4", !copied && "flex-1")}
              >
                <Leave href={road.href} onClick={leave}>
                  {road.place === "mail" ? (
                    <MailIcon aria-hidden="true" />
                  ) : (
                    <CopyIcon aria-hidden="true" />
                  )}
                  <span className="truncate">
                    {copied
                      ? t(road.place === "mail" ? "ws.prospects.road.mailAgain" : "ws.prospects.road.again")
                      : road.place === "mail"
                        ? t("ws.prospects.road.mail")
                        : road.href
                          ? t("ws.prospects.road.open", { network: t(`ws.prospects.networks.${network}`) })
                          : t("ws.prospects.road.copy")}
                  </span>
                </Leave>
              </Button>
              <ActButton
                act={act}
                name="sent"
                icon={copied ? <CheckIcon aria-hidden="true" /> : null}
                size="lg"
                variant={copied ? "default" : "outline"}
                className={cn("min-w-0 px-4", copied && "flex-1")}
                onClick={() => void sent()}
              >
                {t("ws.prospects.road.sent")}
              </ActButton>
            </div>
          </>
        )}
      </Bar>
    </>
  );
}

/** Which of the gestures is to be explained: they are not the same everywhere. */
function howTo(road: Road, { network, kind }: Letter) {
  if (road.place === "mail") return clipGoesAlong(network, kind) ? "mail" : "mailAlone";
  if (clipGoesAlong(network, kind)) return "withClip";
  if (network === "linkedin" && kind === "first") return "invitation";
  return road.place === "profile" && kind === "first" ? "profile" : "thread";
}

/** A link where there is somewhere to go: the press that copies is also the one that opens. */
function Leave({ href, children, ...props }: { href: string | null } & Omit<React.ComponentProps<"a">, "href">) {
  if (!href)
    return (
      <button type="button" {...(props as React.ComponentProps<"button">)}>
        {children}
      </button>
    );
  return (
    <a href={href} {...(href.startsWith("mailto:") ? {} : { target: "_blank", rel: "noreferrer" })} {...props}>
      {children}
    </a>
  );
}

/** The minutes a message speaks of: each one is a press away from the moment it tells. */
function ToCheck({ source, text }: { source: string; text: string }) {
  const { t } = useI18n();
  const minutes = minutesIn(text);
  if (minutes.length === 0) return null;
  return (
    <p className="flex flex-wrap items-center gap-x-2">
      {t("ws.prospects.message.check")}
      {minutes.map(({ said, seconds }) => (
        <a
          key={seconds}
          href={sourceUrlAt(source, seconds) ?? undefined}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 rounded-sm font-medium text-primary underline underline-offset-4 outline-none hover:no-underline focus-visible:ring-2 focus-visible:ring-ring max-md:py-3"
        >
          {said}
          <ExternalLinkIcon aria-hidden="true" className="size-3" />
        </a>
      ))}
    </p>
  );
}

/** Nobody can be written to on a channel: their address is found there once, then kept. */
function TheirAddress({ road, act }: { road: Road; act: ActOnProspect }) {
  const { t } = useI18n();
  const id = React.useId();
  const [address, setAddress] = React.useState("");
  const [wrong, setWrong] = React.useState(false);
  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (isEmail(address)) return void act.run("address", () => act.change({ address: address.trim() }));
        setWrong(true);
        document.getElementById(id)?.focus();
      }}
    >
      <label htmlFor={id} className="block text-[14px] font-medium">
        {t("ws.prospects.road.address")}
      </label>
      <p id={`${id}-help`} className="mt-0.5 mb-2 text-[13px] text-muted-foreground">
        {t("ws.prospects.road.addressHelp")}{" "}
        <a
          href={road.href ?? undefined}
          target="_blank"
          rel="noreferrer"
          className="font-medium whitespace-nowrap text-primary underline underline-offset-4 hover:no-underline"
        >
          {t("ws.prospects.road.channel")}
        </a>
      </p>
      <div className="flex gap-2">
        <Input
          id={id}
          type="email"
          inputMode="email"
          autoComplete="off"
          value={address}
          aria-invalid={wrong || undefined}
          aria-describedby={`${id}-help ${id}-error`}
          onChange={(event) => {
            setAddress(event.target.value);
            setWrong(false);
          }}
          className="h-10 flex-1"
        />
        <ActButton act={act} name="address" type="submit" size="lg">
          {t("ws.edit.save")}
        </ActButton>
      </div>
      <p id={`${id}-error`} role="alert" className="mt-1.5 text-[13px] text-destructive empty:hidden">
        {wrong ? t("ws.prospects.road.addressWrong") : null}
      </p>
      {act.error ? <Problem error={act.error} className="mt-1.5" /> : null}
    </form>
  );
}
