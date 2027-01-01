"use client";

import * as React from "react";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { AlertTriangleIcon, ArrowRightIcon, CheckIcon, ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { ClipChecks } from "@/components/workspace/clip-checks";
import { ClipList } from "@/components/workspace/clip-list";
import { ClipRefusal } from "@/components/workspace/clip-refusal";
import { CaptionToPost, ClipTexts } from "@/components/workspace/clip-texts";
import { ClipVersionFilm } from "@/components/workspace/clip-version";
import { CorrectionHint, CorrectionStatus, useCorrections, Words } from "@/components/workspace/clip-words";
import { DownloadClip } from "@/components/workspace/download-clip";
import { ButtonLink } from "@/components/workspace/parts";
import { Problem } from "@/components/workspace/problem";
import { RefreshWhile } from "@/components/workspace/refresh";
import { ReportProblem } from "@/components/workspace/report-problem";
import { PageHeader } from "@/components/workspace/shell";
import { SourceStrip } from "@/components/workspace/source-strip";
import { Button } from "@/components/workspace/ui/button";
import { Segmented } from "@/components/workspace/ui/segmented";
import { useDecision } from "@/components/workspace/use-decision";
import { useI18n } from "@/lib/i18n/client";
import { formatClock, formatLength } from "@/lib/i18n/format";
import { useEvent } from "@/lib/use-event";
import { breaksItsBrief, captionOf, tagsOf } from "@/lib/workspace/brief";
import { clipTimeOf, segmentsOf, sourcePosition, type ClipDetail, type ClipRow } from "@/lib/workspace/clip";
import { arriveAt, leaveFrom } from "@/lib/workspace/morph";
import { cn } from "@/lib/utils";
import { byPassage, notesOf, textOf, type StoredWords } from "@/lib/workspace/words";

/** Somebody waits for the film in front of the page. */
const CORRECTED_EVERY_MS = 4000;

export type ClipNav = {
  back: string;
  previous: string | null;
  next: string | null;
  position: number;
  total: number;
};

/** One clip, its versions side by side, and the one question it asks: which one gets posted. */
export function ClipBench({
  clip,
  title,
  video,
  clips,
  campaign,
  briefUnread,
  nav,
  locked,
  plan,
  words,
}: {
  clip: ClipDetail;
  title: string;
  video: { name: string; url: string; duration: number | null };
  /** Every clip of the same video, this one included. */
  clips: ClipRow[];
  /** Left out when the campaign is the video itself. */
  campaign: { id: string; name: string } | null;
  /** A brief was pasted for this video, and nobody could read it. */
  briefUnread: boolean;
  nav: ClipNav;
  locked: boolean;
  plan: PaywallPlan | null;
  /** What every clip of the video writes on its pictures. Null: closed to this account. */
  words: StoredWords[] | null;
}) {
  const { t } = useI18n();
  const router = useRouter();
  const { versions } = clip;
  const alone = versions.length === 1;
  const choice = useDecision(clip);
  const { decision, busy, keep, refuse } = choice;
  const [position, setPosition] = React.useState<{ index: number; seconds: number } | null>(null);
  const [films] = React.useState(() => versions.map(() => React.createRef<HTMLVideoElement>()));
  const state = decision.refused ? "none" : decision.kept ? "kept" : "open";
  // A clip that breaks its brief is not paid: the page opens on one that can be posted.
  const fits = versions.filter(({ checks }) => !breaksItsBrief(checks));
  const judged = versions.some(({ checks }) => checks.length > 0);
  const [active, setActive] = React.useState(decision.kept ?? fits[0]?.number ?? 1);
  const shown = versions[active - 1] ?? versions[0]!;
  const advice =
    state !== "open" || fits.length === versions.length
      ? null
      : alone
        ? t("ws.bench.offBriefAlone")
        : fits[0]
          ? t("ws.bench.offBrief", { number: versions.find((one) => !fits.includes(one))!.number, other: fits[0].number })
          : t("ws.bench.offBriefBoth");

  const corrections = useCorrections(words, clip.id, shown.number, (word, play) => {
    const film = films[shown.number - 1]?.current;
    if (!film) return;
    if (play) return playFrom(film, Math.max(0, word.at / 1000 - 1));
    film.pause();
    film.currentTime = word.at / 1000 + 0.05; // the word is on the picture by then
  });
  const editable = corrections?.film?.closed === null ? corrections : null;
  const written = editable?.film?.words ?? [];
  const top = written.filter((word) => word.kind === "title");
  const passages = byPassage(written, shown.segments, shown.seconds);

  /** One version at a time is heard, and the page beside it speaks of that one. */
  function show(number: number) {
    films.forEach((film, index) => {
      if (index !== number - 1) film.current?.pause();
    });
    if (number === active) return;
    setActive(number);
    setPosition(null);
  }

  /** On a phone the versions are side by side under the thumb: this brings one of them to the middle. */
  function slideTo(number: number) {
    show(number);
    films[number - 1]?.current?.closest("[data-version]")?.scrollIntoView({
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      block: "nearest",
      inline: "center",
    });
  }

  function playFrom(film: HTMLVideoElement, seconds: number) {
    film.currentTime = seconds;
    void film.play().catch(() => undefined);
    // On a phone the film is above: bring it back into view.
    film.scrollIntoView({ block: "nearest", inline: "center" });
  }

  function seek(index: number) {
    const film = films[shown.number - 1]?.current;
    if (!film) return;
    const length = Number.isFinite(film.duration) ? film.duration : shown.seconds;
    playFrom(film, clipTimeOf(shown.segments, index, length));
  }

  const onKey = useEvent((event: KeyboardEvent) => {
    // The player uses the space bar and K when it has the focus, and says so.
    if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
    const target = event.target as HTMLElement;
    if (target.closest("input, textarea, [role=dialog]") || document.fullscreenElement) return;
    const key = event.key.toLowerCase();
    if (versions[Number(key) - 1]) {
      slideTo(Number(key));
      keep(Number(key));
      return;
    }
    if (key === " " && !target.closest("button, a, summary")) {
      event.preventDefault();
      const film = films[shown.number - 1]?.current;
      if (film?.paused) void film.play().catch(() => undefined);
      else film?.pause();
      return;
    }
    const href = key === "escape" ? nav.back : key === "j" ? nav.next : key === "k" ? nav.previous : null;
    if (!href) return;
    if (key === "escape") leaveFrom(clip.id, films[(decision.kept ?? 1) - 1]?.current);
    router.push(href as Route);
  });
  React.useEffect(() => {
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onKey]);

  const rendersOf = (number: number) =>
    words?.find((row) => row.clip_id === clip.id && row.version === number)?.renders ?? 0;
  const next = nav.next ? (
    <ButtonLink href={nav.next} variant="outline" size="lg" className="flex-1">
      {t("ws.bench.next")}
      <ArrowRightIcon aria-hidden="true" />
    </ButtonLink>
  ) : null;
  const file = decision.kept ? (
    <DownloadClip
      clipId={clip.id}
      version={clip.older ? undefined : decision.kept}
      revision={rendersOf(decision.kept)}
      name={title}
      locked={locked}
      plan={plan}
    />
  ) : null;
  const kept = versions.find(({ number }) => number === decision.kept);
  const caption = kept && !locked ? captionOf(kept) : null;
  const panel = "px-4 @min-[960px]:col-start-2 @min-[960px]:border-l @min-[960px]:border-border @min-[960px]:bg-surface @min-[960px]:px-6";

  return (
    <>
      <PageHeader
        campaignId={campaign?.id}
        crumbs={[
          { label: t("ws.home.title"), href: "/app" },
          { label: campaign?.name ?? video.name, href: nav.back },
          { label: t("clip.fallbackTitle", { index: clip.idx + 1 }) },
        ]}
      >
        <span className="mr-1 text-[13px] text-muted-foreground tabular-nums max-sm:hidden">
          {t("ws.bench.position", { index: nav.position, total: nav.total })}
        </span>
        <Step href={nav.previous} label={t("ws.bench.previous")} shortcut="K">
          <ChevronLeftIcon aria-hidden="true" />
        </Step>
        <Step href={nav.next} label={t("ws.bench.next")} shortcut="J">
          <ChevronRightIcon aria-hidden="true" />
        </Step>
      </PageHeader>

      {/* On a phone: what to do, the films, then the rest. On a computer the films stay in
          sight on the left while the panel beside them is read. */}
      <RefreshWhile
        moving={corrections?.films.some((film) => film.clipId === clip.id && film.waiting) ?? false}
        every={CORRECTED_EVERY_MS}
      />
      <main id="main-content" className="@container flex-1">
        <div className="grid @max-[959px]:grid-cols-[minmax(0,1fr)] @min-[960px]:grid-cols-[minmax(0,1fr)_360px] @min-[960px]:grid-rows-[auto_1fr]">
          <div className={`pt-4 @min-[960px]:pt-6 ${panel}`}>
            <h1 className="text-[20px] leading-tight font-semibold tracking-[-0.015em] [overflow-wrap:anywhere]">
              {title}
            </h1>
            <p
              role="status"
              className={cn(
                "mt-1 flex items-start gap-1.5 text-[14px] leading-relaxed",
                advice ? "font-medium" : "text-muted-foreground",
              )}
            >
              {state === "kept" ? <CheckIcon aria-hidden="true" className="mt-1 size-4 shrink-0 text-ok" /> : null}
              {advice && fits.length === 0 ? (
                <AlertTriangleIcon aria-hidden="true" className="mt-1 size-4 shrink-0 text-destructive" />
              ) : null}
              {state === "open"
                ? (advice ?? t(alone ? "ws.bench.chooseAlone" : "ws.bench.choose"))
                : state === "kept"
                  ? t(alone ? "ws.bench.keptLineAlone" : "ws.bench.keptLine", { number: decision.kept ?? 1 })
                  : t(alone ? "ws.bench.noneLineAlone" : "ws.bench.noneLine")}
            </p>
            {choice.error ? <Problem error={choice.error} className="mt-1" /> : null}
          </div>

          <div className="min-w-0 @min-[960px]:row-span-2 @min-[960px]:row-start-1">
            <div className="@min-[960px]:sticky @min-[960px]:top-12">
              {alone ? null : (
                <div className="flex justify-center pt-3 md:hidden">
                  <Segmented
                    legend={t("ws.bench.shown")}
                    legendHidden
                    name="version"
                    options={versions.map(({ number }) => ({
                      value: number,
                      label: (
                        <span className="flex items-center gap-1.5 px-3">
                          {advice && !fits.some((one) => one.number === number) ? (
                            <AlertTriangleIcon aria-hidden="true" className="size-3.5 shrink-0 text-destructive" />
                          ) : null}
                          {t("ws.bench.version", { number })}
                        </span>
                      ),
                    }))}
                    value={active}
                    onChange={slideTo}
                  />
                </div>
              )}
              <Films clipId={clip.id} first={active} judged={judged} onShow={show}>
                {versions.map((version, index) => (
                  <ClipVersionFilm
                    key={version.number}
                    clipId={clip.id}
                    older={clip.older}
                    title={title}
                    version={version}
                    revision={rendersOf(version.number)}
                    alone={alone}
                    kept={decision.kept === version.number}
                    open={state === "open"}
                    offBrief={!fits.includes(version)}
                    aside={decision.kept !== null && decision.kept !== version.number}
                    busy={busy}
                    locked={locked}
                    plan={plan}
                    mediaRef={films[index]!}
                    onTime={(seconds, duration) => {
                      // The first picture is asked for before anyone presses play: not a position yet.
                      if (version.number === active && seconds > 0.05)
                        setPosition(
                          sourcePosition(
                            version.segments,
                            seconds,
                            Number.isFinite(duration) ? duration : version.seconds,
                          ),
                        );
                    }}
                    onPlay={() => show(version.number)}
                    onKeep={() => {
                      // Kept without being played: the texts to copy are those of this one too.
                      show(version.number);
                      keep(version.number);
                    }}
                  />
                ))}
              </Films>
              {/* The third answer, beside the two others and never as loud. */}
              <div className="flex justify-center px-4 pb-4 max-md:pt-1 max-md:pb-0">
                <Button
                  variant={advice && fits.length === 0 ? "outline" : "ghost"}
                  aria-pressed={state === "none"}
                  inactive={busy}
                  onClick={() => {
                    if (state !== "none") void refuse(null);
                  }}
                  className="text-muted-foreground hover:text-foreground aria-disabled:opacity-100 aria-pressed:bg-muted aria-pressed:text-foreground"
                >
                  {state === "none" ? <CheckIcon aria-hidden="true" /> : null}
                  {t(alone ? "ws.bench.noneAlone" : "ws.bench.none")}
                </Button>
              </div>
            </div>
          </div>

          <div className={`space-y-7 pt-5 pb-8 @min-[960px]:pt-4 ${panel}`}>
            {state === "kept" ? (
              <div className="flex flex-col gap-2 @max-[959px]:hidden">
                {file}
                {next ? <div className="flex">{next}</div> : null}
              </div>
            ) : state === "none" ? (
              <div className="space-y-4">
                <ClipRefusal decision={choice} />
                <p className="text-[13px] leading-relaxed text-muted-foreground">{t("ws.bench.noneChange")}</p>
                {next ? <div className="flex">{next}</div> : null}
              </div>
            ) : fits.length === 0 && next ? (
              <div className="flex">{next}</div>
            ) : null}
            <ClipChecks
              key={`brief-${shown.number}`}
              version={shown}
              alone={alone}
              unread={briefUnread}
              posting={decision.kept === shown.number}
            />
            {shown.question ? (
              <section aria-labelledby="bench-question">
                <h2 id="bench-question" className="text-[13px] font-semibold">
                  {t("ws.bench.question")}
                </h2>
                <p className="mt-1 text-[14px] leading-relaxed [overflow-wrap:anywhere]">{shown.question}</p>
              </section>
            ) : null}
            <div className="space-y-3">
              {/* Once a word was corrected here, the answer is next to it. */}
              {!corrections ? null : editable && editable.last !== null ? (
                <CorrectionHint />
              ) : (
                <CorrectionStatus corrections={corrections} />
              )}
              <ClipTexts
                key={shown.number}
                text={textOf(top.filter((word) => word.text)) || shown.text}
                written={
                  editable && top.length > 0 ? (
                    <Words words={top} label={t("ws.words.top")} corrections={editable} />
                  ) : undefined
                }
                others={shown.otherTexts}
                wanted={tagsOf(shown.checks)}
              >
                {editable && written.some((word) => word.kind === "added") ? (
                  <>
                    <h3 className="mt-3 text-[13px] text-muted-foreground">{t("ws.words.added")}</h3>
                    <ul className="mt-1 divide-y divide-border">
                      {notesOf(written).map((note) => (
                        <li key={note[0]?.n} className="py-1.5 text-[14px] leading-snug">
                          <Words words={note} label={t("ws.words.note")} corrections={editable} />
                        </li>
                      ))}
                    </ul>
                  </>
                ) : null}
              </ClipTexts>
            </div>
            <section aria-labelledby="bench-said">
              <h2 id="bench-said" className="text-[13px] font-semibold">
                {t("ws.bench.said")}
                {alone ? null : (
                  <span className="font-normal text-muted-foreground">
                    {", "}
                    {t("ws.bench.saidOf", { number: shown.number })}
                  </span>
                )}
              </h2>
              <ol className="mt-1 -mx-2">
                {shown.segments.map((segment, index) => {
                  const said = passages[index] ?? [];
                  return editable && said.length > 0 ? (
                    <li
                      key={index}
                      aria-current={position?.index === index && editable.open === null ? "true" : undefined}
                      className="grid grid-cols-[minmax(36px,auto)_minmax(0,1fr)] gap-x-1 px-2 py-1 text-[14px] leading-snug aria-[current=true]:text-primary"
                    >
                      <button
                        type="button"
                        onClick={() => seek(index)}
                        title={t("ws.bench.playFrom")}
                        aria-label={`${t("ws.bench.playFrom")}, ${formatClock(segment.start)}`}
                        className="-ml-2 self-start rounded-md px-2 py-1 text-left text-[13px] text-muted-foreground outline-none transition-colors duration-150 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring in-aria-[current=true]:text-primary max-md:min-h-11 max-md:min-w-11"
                      >
                        {formatClock(segment.start)}
                      </button>
                      <div className="min-w-0 py-0.5 max-md:py-1.5">
                        <Words
                          words={said}
                          label={t("ws.words.passage", { at: formatClock(segment.start) })}
                          corrections={editable}
                        />
                      </div>
                    </li>
                  ) : (
                    <li key={index}>
                      <button
                        type="button"
                        onClick={() => seek(index)}
                        title={t("ws.bench.playFrom")}
                        aria-current={position?.index === index ? "true" : undefined}
                        className="group grid w-full grid-cols-[minmax(36px,auto)_minmax(0,1fr)] gap-x-3 rounded-md px-2 py-1.5 text-left text-[14px] leading-snug outline-none transition-colors duration-150 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring aria-[current=true]:text-primary max-md:py-3"
                      >
                        <span className="pt-px text-[13px] text-muted-foreground group-aria-[current=true]:text-primary">
                          {formatClock(segment.start)}
                        </span>
                        <span className="[overflow-wrap:anywhere]">
                          {segment.transcript_excerpt ?? (
                            <span className="text-muted-foreground">{t("ws.bench.noTranscript")}</span>
                          )}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ol>
            </section>
            {clips.length > 1 ? <ClipList clips={clips} current={clip.id} decision={decision} /> : null}
            <ReportProblem subject={{ clipId: clip.id }}>
              <Button variant="link" className="text-[13px] font-normal text-muted-foreground hover:text-foreground">
                {t("ws.report.clip")}
              </Button>
            </ReportProblem>
          </div>

          <section
            aria-labelledby="bench-strip"
            className="border-t border-border px-4 pt-6 pb-10 @min-[960px]:col-span-2 @min-[960px]:px-6"
          >
            <h2 id="bench-strip" className="mb-3 flex flex-wrap items-baseline gap-x-3 text-[15px] font-semibold">
              {t("ws.bench.strip")}
              <span className="min-w-0 truncate text-[13px] font-normal text-muted-foreground">
                {[video.name, video.duration ? formatLength(video.duration) : null].filter(Boolean).join(", ")}
              </span>
            </h2>
            <SourceStrip
              source={video.url}
              segments={shown.segments}
              others={clips.filter((other) => other.id !== clip.id).flatMap(segmentsOf)}
              duration={video.duration}
              clipLength={shown.seconds}
              active={position?.index ?? null}
              playhead={position?.seconds ?? null}
              onSeek={seek}
            />
            {video.duration && clips.length > 1 ? (
              <p className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-muted-foreground">
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden="true" className="h-3 w-2 bg-primary" />
                  {t("ws.bench.thisClip")}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden="true" className="h-3 w-2 bg-tick" />
                  {t("ws.bench.others")}
                </span>
              </p>
            ) : null}
          </section>
        </div>
        {state === "kept" ? (
          <div className="sticky bottom-0 z-20 space-y-3 border-t border-border bg-surface p-3 pb-[max(12px,env(safe-area-inset-bottom))] @min-[960px]:hidden">
            {caption ? <CaptionToPost key={caption} caption={caption} /> : null}
            <div className="flex gap-2 max-[359px]:flex-col">
              <div className="min-w-0 flex-1">{file}</div>
              {next ? <div className="flex shrink-0">{next}</div> : null}
            </div>
          </div>
        ) : null}
      </main>
    </>
  );
}

/** The versions side by side; on a phone, one after the other under the thumb. */
export function Films({
  clipId,
  first,
  judged = false,
  onShow,
  className,
  children,
}: {
  clipId: string;
  /** The version the page opens on: the one that was kept, or the first that can be posted. */
  first: number;
  /** Each one has a verdict under it: the films leave it its room, and the buttons stay in sight. */
  judged?: boolean;
  /** The version that a swipe brought to the middle. */
  onShow: (number: number) => void;
  className?: string;
  children: React.ReactNode;
}) {
  const ref = React.useRef<HTMLDivElement>(null);
  const shown = useEvent(onShow);
  const [start] = React.useState(first);
  // A row starts at its left end, whatever the page says beside it. Moved by hand: scrollIntoView
  // would move the page too.
  React.useLayoutEffect(() => {
    const row = ref.current;
    const film = row?.children[start - 1];
    if (!row || !film) return;
    const place = film.getBoundingClientRect();
    const room = row.getBoundingClientRect();
    row.scrollLeft += place.left + place.width / 2 - (room.left + room.width / 2);
    // The still of a list is this film, smaller: it grows from there, once it is in its place.
    arriveAt(clipId, film.querySelector<HTMLElement>("[data-film]"));
  }, [clipId, start]);
  React.useEffect(() => {
    const row = ref.current;
    if (!row) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (row.scrollWidth <= row.clientWidth) return; // they are all there: nothing was swiped
        const seen = entries.find((entry) => entry.isIntersecting);
        if (seen) shown([...row.children].indexOf(seen.target) + 1);
      },
      { root: row, threshold: 0.75 },
    );
    for (const film of row.children) observer.observe(film);
    return () => observer.disconnect();
  }, [shown]);

  return (
    <div className="@container">
      {/* Relative: the words for screen readers of the second film stay in the row. Outside of it, they widen
          the page of a phone, and what is stuck at its bottom leaves the screen. */}
      <div
        ref={ref}
        className={cn(
          "relative flex snap-x snap-mandatory gap-5 overflow-x-auto px-6 pt-6 pb-2 [scrollbar-width:none] md:justify-center max-md:gap-3 max-md:px-4 max-md:pt-3 max-md:pb-1",
          judged ? "[--around:324px] max-md:[--around:332px]" : "[--around:260px] max-md:[--around:264px]",
          className,
        )}
      >
        {React.Children.map(children, (film) => (
          // As tall as the window allows: never wider than half of the room, or than one and a bit on a phone.
          // --around: the height taken by what stands above and under them.
          <div className="w-[clamp(200px,calc((100dvh-var(--around))*0.5625),calc((100cqw-68px)/2))] shrink-0 snap-center max-md:w-[clamp(200px,calc((100dvh-var(--around))*0.5625),78cqw)]">
            {film}
          </div>
        ))}
      </div>
    </div>
  );
}

export function Step({
  href,
  label,
  shortcut,
  children,
}: {
  href: string | null;
  label: string;
  shortcut: string;
  children: React.ReactNode;
}) {
  const props = {
    variant: "outline" as const,
    size: "icon" as const,
    "aria-label": label,
    title: `${label} (${shortcut})`,
  };
  return href ? (
    <ButtonLink href={href} {...props}>
      {children}
    </ButtonLink>
  ) : (
    <Button disabled {...props}>
      {children}
    </Button>
  );
}
