"use client";

import * as React from "react";
import { CheckIcon, PlayIcon } from "lucide-react";
import { NetworkMark } from "@/components/workspace/prospects/network-mark";
import { ClipThumb } from "@/components/workspace/thumb";
import { useI18n } from "@/lib/i18n/client";
import { formatDate, formatLength } from "@/lib/i18n/format";
import { typeset } from "@/lib/typeset";
import { cn } from "@/lib/utils";
import { holesIn, initialOf, noticeOf, type Network, type Writing } from "@/lib/workspace/prospects";

/** One line of the conversation, as the account sees it where it writes: its own words on the right. */
export type Said = {
  key: string;
  side: "us" | "them";
  text: string;
  subject?: string;
  note?: string | null;
  /** The clip that left with it. */
  film?: { still: string | null | undefined; seconds: number } | null;
};

const CLOCK_MS = 20_000;

/** The time it is, once the browser is there: the server does not know the one of the reader. */
function useNow(): Date | null {
  const [now, setNow] = React.useState<Date | null>(null);
  React.useEffect(() => {
    setNow(new Date());
    const timer = setInterval(() => setNow(new Date()), CLOCK_MS);
    return () => clearInterval(timer);
  }, []);
  return now;
}

/**
 * First the locked phone of the person written to, over a picture of their own video: the beginning
 * of each writing is all they see before they open, so it is there that one is chosen. Then the
 * conversation of the account with them, as it will find it where it pastes: the whole message is
 * read and corrected in its bubble.
 * Bubbles after @siteplane/bubble (proportions) and @hextaui/bubble (joined corners); sides and
 * tints after WhatsApp, where a long text is read on a pale ground.
 */
export function TheirPhone({
  who,
  from,
  network,
  still,
  choices,
  chosen = 0,
  onChoose,
  more,
  thread,
  folded = true,
  tool,
  children,
}: {
  who: string;
  /** Who writes, as they will read it. */
  from: string;
  network: Network;
  /** A picture of their video, behind the locked screen. */
  still: string | null;
  /**
   * Left out: nothing is to be chosen, only the conversation shows. "coming": they are being
   * written. "none": nothing can be written yet.
   */
  choices?: Array<Pick<Writing, "text" | "subject">> | "coming" | "none";
  chosen?: number;
  /** Left out: they are shown, and nothing is asked. */
  onChoose?: (index: number) => void;
  /** Under the choices, on the locked screen. */
  more?: React.ReactNode;
  thread: Said[];
  /** What was said before the last exchange is one press away: the message to deal with stays near the top. */
  folded?: boolean;
  /** What acts on the message being written, across from where it is read. */
  tool?: React.ReactNode;
  /** The message being written, at the end of the conversation. */
  children?: React.ReactNode;
}) {
  const { t } = useI18n();
  const [whole, setWhole] = React.useState(!folded);
  const place = network === "email" || network === "other" ? network : "network";
  const ours = thread.findLastIndex((said) => said.side === "us");
  const start = whole ? 0 : Math.max(0, children ? ours + 1 : ours);
  if (!choices && thread.length === 0 && !children) return null;
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-surface">
      {choices ? (
        <LockedScreen
          from={from}
          network={network}
          still={still}
          choices={choices}
          chosen={chosen}
          onChoose={onChoose}
          more={more}
          legend={typeof choices === "string" ? t(`ws.prospects.phone.${choices}`) : t("ws.prospects.phone.before", { who })}
        />
      ) : null}
      {thread.length > 0 || children ? (
        <div className="px-4 pt-3 pb-4">
          <div className="flex min-h-7 items-center justify-between gap-3">
            <p className="flex min-w-0 items-center gap-2 text-[13px] text-muted-foreground">
              <NetworkMark network={network} className="size-3.5" />
              {t(`ws.prospects.phone.${thread.length > 0 ? "talk" : "whole"}.${place}`, {
                network: t(`ws.prospects.networks.${network}`),
              })}
            </p>
            {tool}
          </div>
          {start > 0 ? (
            <button
              type="button"
              onClick={() => setWhole(true)}
              className="mx-auto mt-1 block rounded-sm px-2 py-1 text-[13px] text-muted-foreground underline underline-offset-4 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring max-md:py-3"
            >
              {t("ws.prospects.phone.earlier", { count: start })}
            </button>
          ) : null}
          <ol className="mt-2 space-y-3">
            {thread.slice(start).map((said) => (
              <li key={said.key}>
                <Bubble said={said} who={who} />
              </li>
            ))}
            {children ? (
              <li>
                <Line side="us" who={who}>
                  {children}
                </Line>
              </li>
            ) : null}
          </ol>
        </div>
      ) : null}
    </div>
  );
}

/** How many writings are asked for: as many places wait for them. */
const COMING = 2;

function LockedScreen({
  from,
  network,
  still,
  choices,
  chosen,
  onChoose,
  more,
  legend,
}: {
  from: string;
  network: Network;
  still: string | null;
  choices: Array<Pick<Writing, "text" | "subject">> | "coming" | "none";
  chosen: number;
  onChoose?: (index: number) => void;
  more?: React.ReactNode;
  legend: string;
}) {
  const { locale, t } = useI18n();
  const now = useNow();
  const name = React.useId();
  return (
    <OnTheirVideo still={still} className="px-3 pt-4 pb-4">
      <div aria-hidden="true" className="min-h-[62px] text-center">
        <p className="text-[13px] leading-snug font-medium">
          {now ? now.toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" }) : null}
        </p>
        <p className="text-[40px] leading-[1.05] font-semibold tracking-[-0.02em]">
          {now ? now.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" }) : null}
        </p>
      </div>
      {choices === "none" ? (
        <p className="mx-auto mt-6 mb-10 max-w-[28ch] text-center text-[14px] leading-relaxed text-balance">{legend}</p>
      ) : choices === "coming" ? (
        <div className="mt-3">
          <p role="status" className="mb-2 text-center text-[13px] font-medium">
            {legend}
          </p>
          <div aria-hidden="true" className="space-y-2">
            {Array.from({ length: COMING }, (_, index) => (
              <Notification key={index} from={from} network={network} />
            ))}
          </div>
        </div>
      ) : !onChoose ? (
        <div className="mt-3 space-y-2">
          <p className="text-center text-[13px] font-medium">{legend}</p>
          {choices.map((choice, index) => (
            <Notification key={index} from={from} network={network}>
              {noticeOf(choice.subject || choice.text)}
            </Notification>
          ))}
        </div>
      ) : (
        <fieldset className="mt-3 min-w-0">
          <legend className="mb-2 w-full text-center text-[13px] font-medium">{legend}</legend>
          <div className="space-y-2">
            {choices.map((choice, index) => (
              <label key={index} className="group/notice relative block cursor-pointer">
                <input
                  type="radio"
                  name={name}
                  checked={index === chosen}
                  onChange={() => onChoose(index)}
                  className="peer absolute inset-0 size-full cursor-pointer opacity-0"
                />
                <Notification from={from} network={network} chosen={index === chosen}>
                  {noticeOf(choice.subject || choice.text)}
                </Notification>
              </label>
            ))}
          </div>
          {more}
        </fieldset>
      )}
    </OnTheirVideo>
  );
}

/** What is laid over a picture of their video, blurred. */
export function OnTheirVideo({
  still,
  className,
  children,
}: {
  still: string | null;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={cn("relative isolate overflow-hidden bg-film text-film-foreground", className)}>
      {still ? (
        <>
          {/* eslint-disable-next-line @next/next/no-img-element -- uikit-disable img-no-dimensions: fills the screen it is behind */}
          <img
            src={still}
            alt=""
            aria-hidden="true"
            referrerPolicy="no-referrer"
            className="absolute inset-0 -z-10 size-full scale-110 object-cover blur-xs"
          />
          {/* Darker where words are read straight on the picture, whatever it shows. */}
          <span
            aria-hidden="true"
            className="absolute inset-0 -z-10 bg-linear-to-b from-film/65 from-40% via-film/35 via-70% to-film/65"
          />
        </>
      ) : null}
      {children}
    </div>
  );
}

/** One notification. Two lines whatever it says, like on a phone: a choice never moves the other one. */
export function Notification({
  from,
  network,
  chosen,
  children,
}: {
  from: string;
  network: Network;
  /** Left out: there is nothing to choose. */
  chosen?: boolean;
  /** Left out: it is being written. */
  children?: string;
}) {
  const { t } = useI18n();
  return (
    <span
      className={cn(
        "flex gap-3 rounded-lg p-3 text-foreground transition-[background-color] duration-150 ease-out peer-focus-visible:ring-2 peer-focus-visible:ring-film-foreground peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-film",
        chosen || (chosen === undefined && children) ? "bg-surface" : "bg-surface/80 group-hover/notice:bg-surface/90",
      )}
    >
      <span
        aria-hidden="true"
        className="mt-0.5 grid size-9 shrink-0 place-items-center rounded-sm bg-film text-film-foreground"
      >
        <NetworkMark network={network} className="size-[18px]" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline justify-between gap-2 text-[13px] leading-snug">
          <span className="truncate font-semibold">{from}</span>
          {chosen === undefined ? null : chosen ? (
            <span className="inline-flex shrink-0 items-baseline gap-1 font-semibold text-primary">
              <CheckIcon aria-hidden="true" className="size-3.5 self-center" strokeWidth={2.75} />
              {t("ws.prospects.phone.chosen")}
            </span>
          ) : (
            <span className="shrink-0">{t("ws.prospects.phone.choose")}</span>
          )}
        </span>
        {children === undefined ? (
          // uikit-disable infinite-decoration: this message is being written
          <span className="mt-1.5 block animate-pulse space-y-2 motion-reduce:animate-none">
            <span className="block h-3 w-full rounded-sm bg-foreground/15" />
            <span className="block h-3 w-3/5 rounded-sm bg-foreground/15" />
          </span>
        ) : (
          <span className="mt-0.5 line-clamp-2 min-h-[2lh] text-[14px] leading-snug [overflow-wrap:anywhere]">
            <WithHoles text={typeset(children)} />
          </span>
        )}
      </span>
    </span>
  );
}

/** A line of the conversation: ours stops short of the left edge, theirs starts with who speaks. */
function Line({ side, who, children }: { side: Said["side"]; who: string; children: React.ReactNode }) {
  if (side === "us") return <div className="ml-9 flex min-w-0 flex-col items-end gap-1">{children}</div>;
  return (
    <div className="mr-4 flex items-end gap-2">
      <span
        aria-hidden="true"
        className="grid size-7 shrink-0 place-items-center rounded-full bg-track text-[13px] font-semibold text-foreground"
      >
        {initialOf(who)}
      </span>
      <div className="flex min-w-0 flex-1 flex-col items-start gap-1">{children}</div>
    </div>
  );
}

export const BUBBLE = "rounded-lg px-4 py-2.5 text-[15px] leading-[1.45] whitespace-pre-wrap [overflow-wrap:anywhere]";
/** What the account writes. */
export const OURS = "rounded-br-sm bg-primary-soft";

/** One line said. Exported for the example of the first visit. */
export function Bubble({ said, who }: { said: Said; who: string }) {
  const { side, text, subject, film, note } = said;
  return (
    <>
      <Line side={side} who={who}>
        {text ? (
          <div className={cn("w-fit max-w-full rounded-lg", side === "us" ? OURS : "rounded-bl-sm bg-muted")}>
            {subject ? (
              <p className="border-b border-border px-4 pt-2.5 pb-2 text-[15px] font-semibold">{typeset(subject)}</p>
            ) : null}
            <p className={BUBBLE}>{typeset(text)}</p>
          </div>
        ) : null}
        {film ? <FilmBubble {...film} /> : null}
      </Line>
      {note ? (
        <p className={cn("mt-1 px-1 text-[13px] text-muted-foreground", side === "us" ? "text-right" : "ml-9")}>{note}</p>
      ) : null}
    </>
  );
}

/** What nobody told the one who wrote, "[ton prix]": it is seen before it is read. */
export function WithHoles({ text }: { text: string }) {
  let from = 0;
  return (
    <>
      {holesIn(text).map(({ said, at }) => {
        const before = text.slice(from, at);
        from = at + said.length;
        return (
          <React.Fragment key={at}>
            {before}
            <mark className="rounded-sm bg-wait-soft box-decoration-clone text-inherit ring-2 ring-wait-soft">{said}</mark>
          </React.Fragment>
        );
      })}
      {text.slice(from)}
    </>
  );
}

/** The clip as it sits under the message. */
export function FilmBubble({ still, seconds }: { still: string | null | undefined; seconds: number }) {
  return (
    <span className="relative block w-28 overflow-hidden rounded-lg rounded-tr-sm">
      <ClipThumb url={still} className="w-full" />
      <span className="absolute inset-0 grid place-items-center">
        <span className="grid size-9 place-items-center rounded-full bg-film/70 text-film-foreground">
          <PlayIcon aria-hidden="true" className="size-4 fill-current" />
        </span>
      </span>
      <span className="absolute right-1.5 bottom-1.5 rounded-sm bg-film/90 px-1 py-0.5 text-[12px] leading-none font-medium text-film-foreground tabular-nums">
        {formatLength(seconds)}
      </span>
    </span>
  );
}

export const dayOf = (value: string, locale: "fr" | "en") => formatDate(value, locale, { day: "numeric", month: "long" });
