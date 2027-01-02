"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { ChevronRightIcon } from "lucide-react";
import { ButtonLink } from "@/components/workspace/parts";
import { NetworkMark } from "@/components/workspace/prospects/network-mark";
import { dayOf } from "@/components/workspace/prospects/their-phone";
import { RefreshWhile } from "@/components/workspace/refresh";
import { VideoThumb } from "@/components/workspace/thumb";
import { useI18n } from "@/lib/i18n/client";
import type { Locale } from "@/lib/i18n/config";
import { typeset } from "@/lib/typeset";
import type { Translator } from "@/lib/i18n/translate";
import { describeJobFailure } from "@/lib/job-failure";
import { phaseOf, stepText } from "@/lib/workspace/progress";
import type { ProspectLine } from "@/lib/workspace/prospect-queries";
import { calledOf, draftsOf, handleOf, noticeOf, YOURS, type Turn } from "@/lib/workspace/prospects";

export type Person = ProspectLine & { turn: Turn };

/** How much of a message a line shows: enough to know which one it is. */
const SAID_CHARACTERS = 130;

/** Everybody the account wants to win, under what is left to do: what waits for it comes first. */
export function ProspectList({ groups }: { groups: Array<{ turn: Turn; people: Person[] }> }) {
  const { locale, t } = useI18n();
  const first = groups.find(({ turn }) => YOURS.has(turn))?.people[0];
  return (
    <div className="space-y-8">
      <RefreshWhile moving={groups.some(({ turn }) => turn === "making")} />
      {groups.map(({ turn, people }) => (
        <section key={turn} aria-labelledby={`turn-${turn}`}>
          <h2 id={`turn-${turn}`} className="flex items-baseline gap-2 text-[15px] font-semibold">
            {t(`ws.prospects.groups.${turn}`)}
            <span className="text-[13px] font-normal text-muted-foreground tabular-nums">{people.length}</span>
          </h2>
          <ul className="@container mt-2 divide-y divide-border border-y border-border">
            {people.map((person) => (
              <li
                key={person.id}
                className="group relative flex items-center gap-5 py-4 @max-[719px]:gap-3"
              >
                {person.jobs ? (
                  <VideoThumb source={person.jobs.source_url} className="w-32 rounded-md @max-[719px]:w-20 @max-[719px]:self-start" />
                ) : null}
                <div className="min-w-0 flex-1">
                  <div className="flex min-w-0 items-baseline gap-x-2.5">
                    <h3 className="min-w-0 truncate text-[17px] leading-snug font-semibold tracking-[-0.01em]">
                      <Link
                        href={`/app/prospects/${person.id}` as Route}
                        className="outline-none after:absolute after:inset-0 after:rounded-md group-hover:underline group-hover:underline-offset-4 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-offset-2 focus-visible:after:ring-offset-background"
                      >
                        {calledOf(person)}
                      </Link>
                    </h3>
                    <span className="inline-flex min-w-0 shrink items-center gap-1.5 text-[13px] text-muted-foreground">
                      <NetworkMark network={person.network} className="size-3.5 translate-y-px" />
                      {/* In a narrow list the name keeps the room: where they are is on their page. */}
                      <span className="truncate @max-[719px]:sr-only">
                        {person.name ? handleOf(person.profile) : t(`ws.prospects.networks.${person.network}`)}
                      </span>
                    </span>
                  </div>
                  <p className="mt-1 line-clamp-2 text-[14px] leading-relaxed text-pretty text-muted-foreground [overflow-wrap:anywhere]">
                    {lineOf(person, t, locale)}
                  </p>
                </div>
                {/* One button on the page, on the person to start with; the whole line opens the others. */}
                {person === first ? (
                  <ButtonLink href={`/app/prospects/${person.id}`} tabIndex={-1} className="relative @max-[719px]:hidden">
                    {t(`ws.prospects.act.${turn as "send" | "remind" | "ask" | "stopped"}`)}
                  </ButtonLink>
                ) : (
                  <ChevronRightIcon
                    aria-hidden="true"
                    className="mr-1 size-4 shrink-0 text-muted-foreground transition-transform duration-150 ease-out group-hover:translate-x-0.5 group-hover:text-foreground motion-reduce:transition-none @max-[719px]:hidden"
                  />
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

/** What there is to know about somebody before opening their page. */
function lineOf(person: Person, t: Translator, locale: Locale): React.ReactNode {
  const { turn, jobs: video, prospect_letters: letters } = person;
  const draft = draftsOf(letters).at(-1);
  const last = letters.findLast((letter) => letter.sent_at);
  const left = last
    ? t("ws.prospects.line.sent", {
        day: dayOf(last.sent_at!, locale),
        network: t(`ws.prospects.networks.${last.network}`),
      })
    : null;
  switch (turn) {
    case "send": {
      const best = draft!.letters[0]!;
      return (
        <>
          <span className="font-medium text-foreground">{t(`ws.prospects.kinds.${draft!.kind}`)}</span>{" "}
          {typeset(noticeOf(best.text, SAID_CHARACTERS))}
        </>
      );
    }
    case "ask":
      return t("ws.prospects.line.ask");
    case "stopped":
      return draft?.status === "failed"
        ? t("ws.prospects.making.failed")
        : !video
          ? t("ws.prospects.stopped.gone")
          : video.status === "canceled"
            ? t("ws.video.canceled")
            : describeJobFailure(video.error_code ?? "", video.error_message, t).title;
    case "making":
      return !video || video.clips.length > 0
        ? t("ws.prospects.line.writing")
        : ([t(`monitor.phases.${phaseOf(video.status, video.current_step)}.label`), stepText(video.current_step, t)]
            .filter(Boolean)
            .join("\u00a0· "));
    case "waiting":
      return [left, person.remind_on ? t("ws.prospects.line.remind", { day: dayOf(person.remind_on, locale) }) : null]
        .filter(Boolean)
        .join(" ");
    default:
      return left;
  }
}
