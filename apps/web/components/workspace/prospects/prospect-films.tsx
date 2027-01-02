"use client";

import * as React from "react";
import { CheckIcon, PlayIcon, SendIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { Films } from "@/components/workspace/clip-bench";
import { ClipVersionFilm } from "@/components/workspace/clip-version";
import { watchWhole } from "@/components/ui/video-player";
import { ActButton } from "@/components/workspace/prospects/act-button";
import type { ActOnProspect } from "@/components/workspace/prospects/use-prospect";
import { ClipThumb } from "@/components/workspace/thumb";
import { Segmented } from "@/components/workspace/ui/segmented";
import { VideoProgress } from "@/components/workspace/video-progress";
import { apiFetch } from "@/lib/api";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";
import type { ClipDetail } from "@/lib/workspace/clip";
import type { ProspectDetail, ProspectVideo } from "@/lib/workspace/prospect-queries";
import { videoStill } from "@/lib/workspace/video";

/** What a version is to the person written to. "unseen": they have the other one. */
export type Travels = "now" | "later" | "gone" | "unseen" | null;
const GOES: ReadonlySet<Travels> = new Set(["now", "later"]);

/** The films of the page, in the order of the versions. */
export type FilmRefs = Array<React.RefObject<HTMLVideoElement | null>>;

/** The clip for them, its versions side by side: which one travels, which one they have. */
export function ProspectFilms({
  clip,
  clips,
  title,
  films,
  travels,
  open,
  locked,
  plan,
  act,
}: {
  clip: ClipDetail;
  clips: ProspectDetail["clips"];
  title: string;
  films: FilmRefs;
  /** For the number of a version. */
  travels: (version: number) => Travels;
  /** Nothing has left: the other version can still go in its place. */
  open: boolean;
  locked: boolean;
  plan: PaywallPlan | null;
  act: ActOnProspect;
}) {
  const { t } = useI18n();
  const { versions } = clip;
  const alone = versions.length === 1;
  const mine = clip.chosen_version ?? 1;

  /** One version at a time is heard. */
  const hush = (number: number) =>
    films.forEach((film, index) => {
      if (index !== number - 1) film.current?.pause();
    });

  return (
    <div>
      {clips.length > 1 && open ? (
        <div className="px-6 pt-5 max-md:px-4 max-md:pt-4">
          <Segmented
            legend={t("ws.prospects.films.which")}
            legendHidden
            name="clip"
            options={clips.map(({ id, idx }) => ({
              value: id,
              label: <span className="px-2">{t("clip.fallbackTitle", { index: idx + 1 })}</span>,
            }))}
            value={clip.id}
            onChange={(id) => void act.run("clip", () => act.change({ clip_id: id }))}
          />
        </div>
      ) : null}
      <Films clipId={clip.id} first={mine} onShow={hush} className="md:justify-start md:[--around:300px]">
        {versions.map((version, index) => (
          <ClipVersionFilm
            key={version.number}
            clipId={clip.id}
            older={clip.older}
            title={title}
            version={version}
            revision={0}
            alone={alone}
            kept={!alone && GOES.has(travels(version.number))}
            open={false}
            aside={false}
            busy={act.busy}
            locked={locked}
            plan={plan}
            mediaRef={films[index]!}
            onTime={() => undefined}
            onPlay={() => hush(version.number)}
            onKeep={() => undefined}
            foot={
              <Foot
                travels={travels(version.number)}
                onTake={
                  open && !alone && !clip.older && version.number !== mine
                    ? () => apiFetch(`/clips/${clip.id}/version`, { method: "POST", json: { version: version.number } })
                    : null
                }
                name={`version-${version.number}`}
                act={act}
              />
            }
          />
        ))}
      </Films>
    </div>
  );
}

/**
 * On a phone the message comes first and the films are under it: their stills stand beside the name,
 * and a press plays one over the whole screen, so nobody loses their place in the page.
 */
export function FilmStills({
  films,
  stills,
  travels,
  className,
}: {
  films: FilmRefs;
  /** For the number of a version. */
  stills: (version: number) => string | null | undefined;
  travels: (version: number) => Travels;
  className?: string;
}) {
  const { t } = useI18n();
  async function watch(film: HTMLVideoElement | null) {
    if (film && !(await watchWhole(film))) film.scrollIntoView({ block: "center" });
  }
  return (
    <div className={cn("flex gap-2.5", className)}>
      {films.map((film, index) => (
        <button
          key={index}
          type="button"
          aria-label={t(films.length === 1 ? "ws.prospects.films.watchOnly" : "ws.prospects.films.watch", { number: index + 1 })}
          onClick={() => void watch(film.current)}
          className={cn(
            "relative rounded-(--radius-clip) ring-offset-2 ring-offset-background transition-transform duration-150 ease-out outline-none focus-visible:ring-2 focus-visible:ring-foreground active:scale-[0.97]",
            // Blue says which one leaves: the keyboard has its own colour here.
            films.length > 1 && GOES.has(travels(index + 1)) && "ring-2 ring-primary",
          )}
        >
          <ClipThumb url={stills(index + 1)} className="w-14 rounded-(--radius-clip)" />
          <span className="absolute inset-0 grid place-items-center">
            <span className="grid size-7 place-items-center rounded-full bg-film text-film-foreground">
              <PlayIcon aria-hidden="true" className="size-3 fill-current" />
            </span>
          </span>
        </button>
      ))}
    </div>
  );
}

function Foot({
  travels,
  onTake,
  name,
  act,
}: {
  travels: Travels;
  onTake: (() => Promise<unknown>) | null;
  name: string;
  act: ActOnProspect;
}) {
  const { t } = useI18n();
  if (onTake)
    return (
      <ActButton act={act} name={name} size="lg" variant="outline" className="min-w-0 flex-1 px-2" onClick={() => void act.run(name, onTake)}>
        <span className="truncate">{t("ws.prospects.films.take")}</span>
      </ActButton>
    );
  if (travels === "unseen")
    return (
      <p className="flex h-10 min-w-0 flex-1 items-center text-[14px] leading-tight text-muted-foreground max-md:h-11">
        {t("ws.prospects.films.unseen")}
      </p>
    );
  const Icon = travels === "gone" ? CheckIcon : SendIcon;
  return (
    <p className="flex h-10 min-w-0 flex-1 items-center gap-1.5 text-[14px] leading-tight font-medium max-md:h-11">
      {travels ? (
        <>
          <Icon aria-hidden="true" className={cn("size-4 shrink-0", travels === "gone" ? "text-ok" : "text-primary")} />
          {t(`ws.prospects.films.${travels}`)}
        </>
      ) : null}
    </p>
  );
}

/** The places of the two versions while they are made, over a picture of the video. */
export function FilmsComing({
  video,
  minutes,
  twice,
}: {
  video: ProspectVideo;
  minutes: number | null;
  /** Each clip is made twice. */
  twice: boolean;
}) {
  const { t } = useI18n();
  const still = videoStill(video.source_url);
  return (
    <div className="px-6 pt-6 pb-8 max-md:px-4 max-md:pt-4">
      <VideoProgress
        videoId={video.id}
        shown={{ status: video.status, step: video.current_step, ready: 0 }}
        clipCount={1}
        minutes={minutes}
      />
      <div aria-hidden="true" className="mt-5 flex gap-5 max-md:gap-3">
        {Array.from({ length: twice ? 2 : 1 }, (_, index) => (
          <span
            key={index}
            className="relative grid aspect-[9/16] w-[min(260px,calc(50%-10px))] place-items-center overflow-hidden rounded-(--radius-clip) bg-film text-[14px] font-medium text-film-foreground"
          >
            {still ? (
              <>
                {/* eslint-disable-next-line @next/next/no-img-element -- uikit-disable img-no-dimensions: fills the place it is in */}
                <img
                  src={still}
                  alt=""
                  referrerPolicy="no-referrer"
                  className="absolute inset-0 size-full scale-110 object-cover blur-xs"
                />
                <span className="absolute inset-0 bg-film/60" />
              </>
            ) : null}
            <span className="relative">{twice ? t("ws.bench.version", { number: index + 1 }) : null}</span>
          </span>
        ))}
      </div>
    </div>
  );
}
