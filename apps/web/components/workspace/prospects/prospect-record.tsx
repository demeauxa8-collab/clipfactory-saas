"use client";

import * as React from "react";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { ArrowRightIcon, BellIcon, ChevronLeftIcon, ChevronRightIcon, PenLineIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { Step } from "@/components/workspace/clip-bench";
import { DownloadClip } from "@/components/workspace/download-clip";
import { ButtonLink, Disclosure, Notice } from "@/components/workspace/parts";
import { Problem } from "@/components/workspace/problem";
import { ActButton } from "@/components/workspace/prospects/act-button";
import { Bar } from "@/components/workspace/prospects/bar";
import { ForgetProspect } from "@/components/workspace/prospects/forget-prospect";
import { MessageToSend } from "@/components/workspace/prospects/message-to-send";
import { FilmsComing, FilmStills, ProspectFilms, type Travels } from "@/components/workspace/prospects/prospect-films";
import { ProspectQuestions } from "@/components/workspace/prospects/prospect-questions";
import { StoppedVideo } from "@/components/workspace/prospects/stopped-video";
import { TheirAnswer, WriteElsewhere } from "@/components/workspace/prospects/their-answer";
import { dayOf, TheirPhone, type Said } from "@/components/workspace/prospects/their-phone";
import { TurnBadge } from "@/components/workspace/prospects/turn-badge";
import { useProspect } from "@/components/workspace/prospects/use-prospect";
import { RefreshWhile } from "@/components/workspace/refresh";
import { PageHeader } from "@/components/workspace/shell";
import { SourceLink } from "@/components/workspace/source-link";
import { Button } from "@/components/workspace/ui/button";
import { Textarea } from "@/components/workspace/ui/input";
import { LIVE } from "@/content/launch";
import { useI18n } from "@/lib/i18n/client";
import { useEvent } from "@/lib/use-event";
import { cn } from "@/lib/utils";
import type { Admission } from "@/lib/workspace/admission";
import { usePosters } from "@/lib/workspace/posters";
import type { ProspectDetail } from "@/lib/workspace/prospect-queries";
import {
  calledOf,
  canWriteAgain,
  clipGoesAlong,
  draftsOf,
  handleOf,
  YOURS,
  type Letter,
  type Sender,
  type Turn,
} from "@/lib/workspace/prospects";
import { shortSource, videoStill } from "@/lib/workspace/video";

/** A message is written in less than a minute: the page looks for it at the pace of somebody waiting. */
const WRITING_EVERY_MS = 4000;

export type ProspectNav = {
  previous: string | null;
  next: string | null;
  position: number;
  total: number;
  /** Somebody else who waits for the account. */
  waiting: { href: string; who: string } | null;
};

/**
 * Somebody to win, on one page: the clip of their video on one side, and on the other the message
 * as they will read it, with the one thing left to do about them.
 */
export function ProspectRecord({
  detail,
  turn,
  sender,
  nav,
  minutes,
  admission,
  locked,
  plan,
}: {
  detail: ProspectDetail;
  turn: Turn;
  sender: Sender | null;
  nav: ProspectNav;
  minutes: number | null;
  admission: Admission;
  locked: boolean;
  plan: PaywallPlan | null;
}) {
  const { prospect, video, letters, clip, clips } = detail;
  const { locale, t } = useI18n();
  const router = useRouter();
  const act = useProspect(prospect.id);
  const who = calledOf(prospect);
  const drafts = draftsOf(letters);
  // Another message was asked for, and the one before it was better after all.
  const [preferred, setPreferred] = React.useState<string | null>(null);
  const draft = drafts.find((one) => one.id === preferred) ?? drafts.at(-1) ?? null;
  const last = letters.findLast((letter) => letter.sent_at) ?? null;
  const mine = clip?.chosen_version ?? 1;
  const versions = clip?.versions.length ?? 0;

  const films = React.useMemo(
    () => (clip?.versions ?? []).map(() => React.createRef<HTMLVideoElement>()),
    [clip?.id, versions],
  );
  // Both versions stay side by side: choosing the other one asks for no picture again, and moves none.
  const [asked, ask] = React.useState({ clip: clip?.id, version: mine });
  if (asked.clip !== clip?.id) ask({ clip: clip?.id, version: mine });
  const stills = usePosters(clip ? [{ id: clip.id, chosen_version: asked.version }] : []).get(clip?.id ?? "");
  const stillOf = (version: number) => (version === asked.version ? stills?.shown : stills?.other);
  // Until it has left, a first message brings the version its account uses, whichever it was written about.
  const brought = (letter: Letter) => (letter.sent_at || letter.kind !== "first" ? letter.version : mine);
  const film = (letter: Letter) => {
    const version = brought(letter);
    if (!clip || !version || letter.clip_id !== clip.id || !clipGoesAlong(letter.network, letter.kind)) return null;
    return {
      still: stillOf(version),
      seconds: clip.versions[version - 1]?.seconds ?? 0,
    };
  };
  const thread = letters.flatMap((letter): Said[] => {
    if (letter !== draft && !letter.sent_at) return [];
    const theirs: Said[] = letter.answer ? [{ key: `${letter.id}-answer`, side: "them", text: letter.answer }] : [];
    const ours = letter.letters.find((one) => one.sent);
    if (!letter.sent_at || !ours) return theirs;
    const note = t("ws.prospects.sentOn", { day: dayOf(letter.sent_at, locale) });
    return [...theirs, { key: letter.id, side: "us", text: ours.text, subject: ours.subject, film: film(letter), note }];
  });
  const phone = {
    who,
    from: sender?.name ?? t("ws.prospects.ask.you"),
    still: video && videoStill(video.source_url),
    thread,
  };
  // Their video gave nothing: where the clip would stand, the page says why and takes another one.
  const blocked = turn === "stopped" && clip === null;

  const theirs = letters.flatMap((letter) =>
    letter.sent_at && clipGoesAlong(letter.network, letter.kind) ? [letter.version] : [],
  );
  const travels = (version: number): Travels => {
    if (theirs.includes(version)) return "gone";
    const spoken = draft?.status === "ready" ? brought(draft) : null;
    if (prospect.state === "no") return null;
    if (version !== (spoken ?? mine)) return theirs.length > 0 ? "unseen" : null;
    if (draft) return clipGoesAlong(draft.network, draft.kind) ? "now" : draft.kind === "first" ? "later" : null;
    return last && !clipGoesAlong(last.network, last.kind) ? "later" : theirs.length > 0 ? "unseen" : null;
  };

  const onKey = useEvent((event: KeyboardEvent) => {
    if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
    const target = event.target as HTMLElement;
    if (target.closest("input, textarea, select, video, [role=dialog]") || document.fullscreenElement) return;
    const key = event.key.toLowerCase();
    const href = key === "escape" ? "/app/prospects" : key === "j" ? nav.next : key === "k" ? nav.previous : null;
    if (href) router.push(href as Route);
  });
  React.useEffect(() => {
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onKey]);

  // Whoever has just dealt with somebody goes on with the next one: the list is not on the way.
  const [came] = React.useState(turn);
  const goOn =
    nav.waiting && !YOURS.has(turn) ? (
      <NextPerson {...nav.waiting} strong={YOURS.has(came) || turn === "making"} />
    ) : null;

  // A press that changes what there is to do shows it from the top: its button was often at the bottom.
  const panel = React.useRef<HTMLElement>(null);
  const shown = `${turn} ${draft?.id ?? ""}`;
  const pressed = React.useRef<string | null>(null);
  React.useEffect(() => {
    if (act.busy) {
      pressed.current ??= shown;
      return;
    }
    if (pressed.current !== null && pressed.current !== shown) {
      window.scrollTo({ top: 0, behavior: "instant" });
      panel.current?.focus({ preventScroll: true });
    }
    pressed.current = null;
  }, [act.busy, shown]);

  const questions = (
    <ProspectQuestions prospect={prospect} sender={sender} channel={video?.source_channel ?? null} draft={draft} act={act} />
  );
  const corrections = (
    <Disclosure label={t("ws.prospects.ask.corrected")}>
      <div className="pt-3 pb-2">{questions}</div>
    </Disclosure>
  );
  const goodbye = (
    <div className="flex flex-wrap items-center gap-x-4 border-t border-border pt-3">
      {turn === "no" || turn === "ask" || turn === "stopped" ? null : (
        <ActButton
          act={act}
          name="no"
          variant="link"
          className="text-[13px] font-normal text-muted-foreground hover:text-foreground"
          onClick={() => void act.run("no", () => act.change({ state: "no" }))}
        >
          {t("ws.prospects.stop")}
        </ActButton>
      )}
      <ForgetProspect who={who} act={act} />
    </div>
  );

  function whatToDo() {
    if (turn === "no")
      return (
        <>
          <Notice
            tone="still"
            title={t("ws.prospects.no.title")}
            action={
              <ActButton
                act={act}
                name="undo"
                variant="outline"
                size="sm"
                onClick={() => void act.run("undo", () => act.change({ state: last ? "sent" : "open" }))}
              >
                {t("ws.prospects.no.undo")}
              </ActButton>
            }
          >
            {t("ws.prospects.no.body")}
          </Notice>
          {last ? <div className="mt-5"><TheirPhone {...phone} network={last.network} /></div> : null}
        </>
      );
    if (turn === "ask") return questions;
    if (draft?.status === "ready")
      return (
        <>
          <MessageToSend
            key={draft.id}
            letter={draft}
            prospect={prospect}
            {...phone}
            source={video?.source_url ?? null}
            film={film(draft)}
            stale={
              draft.version !== null && draft.version !== brought(draft)
                ? {
                    said: t("ws.prospects.message.stale", { number: draft.version, mine }),
                    again: (
                      <ActButton
                        act={act}
                        name="again"
                        size="sm"
                        variant="outline"
                        onClick={() => void act.run("again", () => act.write({ kind: draft.kind, network: draft.network }))}
                      >
                        {t("ws.prospects.message.rewrite")}
                      </ActButton>
                    ),
                  }
                : null
            }
            file={
              film(draft) ? (
                <DownloadClip
                  clipId={clip!.id}
                  version={clip!.older ? undefined : brought(draft)!}
                  name={who}
                  locked={locked}
                  plan={plan}
                  label={t("ws.prospects.message.download")}
                  className="h-10 w-full max-md:h-11"
                />
              ) : null
            }
            act={act}
          >
            <div className="mt-4 mb-5 space-y-1">
              <AnotherMessage draft={draft} drafts={drafts} act={act} onPrefer={setPreferred} />
              {corrections}
              {goodbye}
            </div>
          </MessageToSend>
        </>
      );
    if (turn === "making" || (draft && turn === "stopped" && clip)) {
      const kept = drafts.findLast((one) => one !== draft && one.status === "ready");
      return (
        <>
          <TheirPhone
            {...phone}
            network={draft?.network ?? prospect.network}
            choices={turn === "making" ? "coming" : undefined}
          />
          {turn === "stopped" ? (
            <div className="mt-4 first:mt-0">
              <Notice
                tone="bad"
                title={t("ws.prospects.making.failed")}
                action={
                  <ActButton
                    act={act}
                    name="again"
                    size="sm"
                    onClick={() =>
                      void act.run("again", () =>
                        act.write({ kind: draft!.kind, network: draft!.network, answer: draft!.answer }),
                      )
                    }
                  >
                    {t("ws.prospects.making.retry")}
                  </ActButton>
                }
              >
                {t("ws.prospects.making.failedBody")}
              </Notice>
            </div>
          ) : (
            <p className="mt-4 text-[14px] leading-relaxed text-pretty text-muted-foreground">
              {t(clip ? "ws.prospects.making.letter" : "ws.prospects.making.clip")}
            </p>
          )}
          <div className="mt-4 space-y-1">
            {kept ? (
              <Button variant="link" className="text-[13px]" onClick={() => setPreferred(kept.id)}>
                {t("ws.prospects.message.before")}
              </Button>
            ) : null}
            {corrections}
            {goodbye}
          </div>
        </>
      );
    }
    if (blocked)
      return (
        <>
          <TheirPhone {...phone} network={prospect.network} choices="none" />
          <div className="mt-4 space-y-1">
            {corrections}
            {goodbye}
          </div>
        </>
      );
    // What was sent, and what they said of it.
    return (
      <>
        {turn === "remind" && last && versions > 1 ? (
          <div className="mb-5">
            <Notice
              icon={BellIcon}
              title={t("ws.prospects.remind.title", { day: dayOf(last.sent_at!, locale) })}
              action={
                <ActButton
                  act={act}
                  name="remind"
                  icon={<PenLineIcon aria-hidden="true" />}
                  onClick={() => void act.run("remind", () => act.write({ kind: "again", network: last.network }))}
                >
                  {t("ws.prospects.remind.write")}
                </ActButton>
              }
            >
              {t("ws.prospects.remind.body")}
            </Notice>
          </div>
        ) : null}
        {last ? (
          <>
            <TheirPhone {...phone} network={last.network} />
            <div className="mt-2 flex flex-wrap items-center justify-between gap-x-4 text-[13px] text-muted-foreground">
              <p>
                {prospect.state === "sent" && prospect.remind_on && turn === "waiting"
                  ? t("ws.prospects.remind.on", { day: dayOf(prospect.remind_on, locale) })
                  : null}
              </p>
              <ActButton
                act={act}
                name="notSent"
                variant="link"
                className="text-[13px] font-normal text-muted-foreground hover:text-foreground"
                onClick={() => void act.run("notSent", () => act.notSent(last.id))}
              >
                {t("ws.prospects.road.notSent")}
              </ActButton>
            </div>
            <TheirAnswer
              key={`${prospect.state}-${last.id}`}
              prospect={prospect}
              last={last}
              versions={versions}
              sender={sender ?? { name: "", does: "", offers: "" }}
              act={act}
            />
          </>
        ) : null}
        <div className="mt-6 space-y-1">
          {last && prospect.state === "sent" && !canWriteAgain(last.network) ? (
            <Disclosure label={t("ws.prospects.elsewhere.label")}>
              <p className="pt-1 text-[13px] leading-relaxed text-muted-foreground">
                {t("ws.prospects.elsewhere.body", { network: t(`ws.prospects.networks.${last.network}`) })}
              </p>
              <WriteElsewhere prospect={prospect} act={act} />
            </Disclosure>
          ) : null}
          {corrections}
          {goodbye}
        </div>
      </>
    );
  }

  const aside = (
    <section
      ref={panel}
      tabIndex={-1}
      aria-label={t("ws.prospects.panel")}
      className={cn(
        // uikit-disable outline-none: never reached with the keyboard, only told to a screen reader when it changes
        "outline-none",
        "flex min-w-0 flex-col px-4 pt-5 pb-8 @min-[960px]:col-start-2 @min-[960px]:row-span-2 @min-[960px]:row-start-1 @min-[960px]:border-l @min-[960px]:border-border @min-[960px]:bg-surface @min-[960px]:px-6 @min-[960px]:pt-6",
        blocked && "@max-[959px]:border-t @max-[959px]:border-border",
      )}
    >
      {act.error && (turn === "remind" || turn === "no" || turn === "making") ? (
        <Problem error={act.error} className="mb-4 text-[14px]" />
      ) : null}
      {whatToDo()}
      {goOn}
    </section>
  );

  return (
    <>
      <PageHeader crumbs={[{ label: t("ws.prospects.title"), href: "/app/prospects" }, { label: who }]}>
        <span className="mr-1 text-[13px] text-muted-foreground tabular-nums max-sm:hidden">
          {t("ws.bench.position", { index: nav.position, total: nav.total })}
        </span>
        <Step href={nav.previous} label={t("ws.prospects.previous")} shortcut="K">
          <ChevronLeftIcon aria-hidden="true" />
        </Step>
        <Step href={nav.next} label={t("ws.prospects.next")} shortcut="J">
          <ChevronRightIcon aria-hidden="true" />
        </Step>
      </PageHeader>
      <RefreshWhile moving={turn === "making" && clip !== null} every={WRITING_EVERY_MS} />

      {/* On a phone: who, the message, then the films. On a computer the films stay in sight on
          the left while the message beside them is read. */}
      <main id="main-content" className="@container flex-1">
        <div className="grid @max-[959px]:grid-cols-[minmax(0,1fr)] @min-[960px]:min-h-[calc(100dvh-48px)] @min-[960px]:grid-cols-[minmax(0,1fr)_420px] @min-[960px]:grid-rows-[auto_1fr]">
          <div className="flex min-w-0 items-start gap-4 px-4 pt-4 @min-[960px]:px-6 @min-[960px]:pt-6">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                {/* A name goes to the line between its words; a handle has none, and is in full just below. */}
                <h1
                  className={cn(
                    "min-w-0 text-[24px] leading-tight font-semibold tracking-[-0.02em]",
                    prospect.name ? "[overflow-wrap:anywhere]" : "max-w-full truncate",
                  )}
                >
                  {who}
                </h1>
                <TurnBadge turn={turn} />
              </div>
              <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1 [&_a]:text-[14px]">
                <SourceLink url={prospect.profile.startsWith("https://") ? prospect.profile : null} label={handleOf(prospect.profile)} />
                {video ? <SourceLink url={video.source_url} label={video.source_title ?? shortSource(video.source_url)} /> : null}
              </div>
            </div>
            {clip ? (
              <FilmStills films={films} stills={stillOf} travels={travels} className="pt-0.5 pr-0.5 @min-[960px]:hidden" />
            ) : null}
          </div>

          {blocked ? null : aside}

          <div
            className={cn(
              "min-w-0 @min-[960px]:col-start-1 @min-[960px]:row-start-2",
              !blocked && "@max-[959px]:border-t @max-[959px]:border-border",
            )}
          >
            <div className="@min-[960px]:sticky @min-[960px]:top-12">
              {clip ? (
                <ProspectFilms
                  key={clip.id}
                  clip={clip}
                  clips={clips}
                  title={clip.title ?? who}
                  films={films}
                  travels={travels}
                  open={last === null && turn !== "no"}
                  locked={locked}
                  plan={plan}
                  act={act}
                />
              ) : blocked ? (
                <div className="max-w-[640px] px-4 pt-5 pb-8 @min-[960px]:px-6 @min-[960px]:pt-6">
                  <StoppedVideo prospect={prospect} video={video} admission={admission} plan={plan} act={act} />
                </div>
              ) : video ? (
                <FilmsComing video={video} minutes={minutes} twice={LIVE.twoVersions} />
              ) : null}
            </div>
          </div>

          {blocked ? aside : null}
        </div>
      </main>
    </>
  );
}

/** A second tap this soon belongs to the button that was there before. */
const SAME_PRESS_MS = 350;

/** The next one who waits for the account, in the place of the button that dealt with this one. */
function NextPerson({ href, who, strong }: { href: string; who: string; strong: boolean }) {
  const { t } = useI18n();
  const [since] = React.useState(() => Date.now());
  return (
    <Bar>
      <ButtonLink
        href={href}
        size="lg"
        variant={strong ? "default" : "outline"}
        className="w-full min-w-0 px-4"
        onClick={(event) => {
          if (Date.now() - since < SAME_PRESS_MS) event.preventDefault();
        }}
      >
        <span className="truncate">{t("ws.prospects.goOn", { who })}</span>
        <ArrowRightIcon aria-hidden="true" />
      </ButtonLink>
    </Bar>
  );
}

/** Not this one: what should change is said in a few words, and the one before stays at hand. */
function AnotherMessage({
  draft,
  drafts,
  act,
  onPrefer,
}: {
  draft: Letter;
  drafts: Letter[];
  act: ReturnType<typeof useProspect>;
  onPrefer: (id: string | null) => void;
}) {
  const { t } = useI18n();
  const id = React.useId();
  const [wish, setWish] = React.useState("");
  const ready = drafts.filter((one) => one.status === "ready");
  const place = ready.indexOf(draft);
  return (
    <>
      {ready.length > 1 ? (
        <p className="flex items-center gap-2 pb-1 text-[13px] text-muted-foreground tabular-nums">
          {t("ws.prospects.message.place", { index: place + 1, total: ready.length })}
          {[place - 1, place + 1].map((to, side) => (
            <Button
              key={side}
              variant="ghost"
              size="icon"
              disabled={!ready[to]}
              aria-label={t(side === 0 ? "ws.prospects.message.older" : "ws.prospects.message.newer")}
              onClick={() => onPrefer(ready[to]!.id)}
            >
              {side === 0 ? <ChevronLeftIcon aria-hidden="true" /> : <ChevronRightIcon aria-hidden="true" />}
            </Button>
          ))}
        </p>
      ) : null}
      <Disclosure label={t("ws.prospects.message.another")}>
        <form
          className="pt-2 pb-3"
          onSubmit={(event) => {
            event.preventDefault();
            onPrefer(null);
            void act.run("again", () =>
              act.write({ kind: draft.kind, network: draft.network, wish: wish.trim(), answer: draft.answer }),
            );
          }}
        >
          <label htmlFor={id} className="block text-[14px] font-medium">
            {t("ws.prospects.message.wish")}
          </label>
          <Textarea
            id={id}
            maxLength={200}
            value={wish}
            onChange={(event) => setWish(event.target.value)}
            placeholder={t("ws.prospects.message.wishExample")}
            className="mt-1.5"
          />
          <ActButton act={act} name="again" type="submit" variant="outline" className="mt-2">
            {t("ws.prospects.message.rewrite")}
          </ActButton>
        </form>
      </Disclosure>
    </>
  );
}
