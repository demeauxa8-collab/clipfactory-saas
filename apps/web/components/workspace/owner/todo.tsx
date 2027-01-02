"use client";

import * as React from "react";
import { CheckIcon, CircleCheckIcon } from "lucide-react";
import { letterOn, WriteTo } from "@/components/workspace/owner/people";
import { Section } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { apiFetch } from "@/lib/api";
import { useI18n } from "@/lib/i18n/client";
import { formatRelative, inOneLine } from "@/lib/i18n/format";
import type { Translator } from "@/lib/i18n/translate";
import { describeJobFailure } from "@/lib/job-failure";
import { typeset } from "@/lib/typeset";
import { cn } from "@/lib/utils";
import { quoted, type LastVideo, type Letter, type OwnerReport } from "@/lib/workspace/owner";
import { shortSource } from "@/lib/workspace/video";

/** Somebody wrote, or left with nothing. Nothing to do: the page says nothing. */
export function OwnerTodo({ reports, left }: { reports: OwnerReport[]; left: LastVideo[] }) {
  const { locale, t } = useI18n();
  if (reports.length + left.length === 0) return null;
  return (
    <Section id="todo" title={t("ws.admin.todo.title")} meta={String(reports.length + left.length)}>
      <ul className="divide-y divide-border border-y border-border">
        {reports.map((report) => (
          <Todo
            key={report.id}
            email={report.email}
            meta={[report.email, t("ws.admin.todo.report", { page: pageName(report.page, t) }), formatRelative(report.created_at, locale)]}
            letter={letterOn("report", t, { message: quoted(report.message) })}
            settle={(done) =>
              apiFetch(`/admin/reports/${report.id}`, { method: "PATCH", json: { status: done ? "fixed" : report.status } })
            }
          >
            {typeset(report.message)}
          </Todo>
        ))}
        {left.map((video) => {
          const { title: reason } = describeJobFailure(video.error_code ?? "", video.error_message, t);
          const name = video.source_title ?? shortSource(video.source_url);
          return (
            <Todo
              key={video.id}
              email={video.email}
              meta={[video.email, t("ws.admin.todo.left"), formatRelative(video.queued_at, locale)]}
              letter={letterOn("failed", t, { video: typeset(t("ws.admin.todo.name", { name })), reason })}
              settle={(done) => apiFetch(`/admin/videos/${video.id}/settled`, { method: "PUT", json: { settled: done } })}
            >
              {name}
              {"\n"}
              <span className="text-destructive">{reason}</span>
            </Todo>
          );
        })}
      </ul>
    </Section>
  );
}

/** Where they were, in a word. A page without one keeps its address. */
function pageName(page: string, t: Translator): string {
  const [, , section = "home"] = page.split("/");
  const names = ["home", "clips", "jobs", "campaigns", "prospects", "billing"] as const;
  const name = names.find((one) => one === section);
  return name ? t(`ws.admin.todo.pages.${name}`) : page;
}

/** One thing to deal with. Settled, the line stays until the next visit: it can be taken back. */
function Todo({
  email,
  meta,
  letter,
  settle,
  children,
}: {
  email: string;
  meta: string[];
  letter: Letter;
  settle: (done: boolean) => Promise<unknown>;
  children: React.ReactNode;
}) {
  const { t } = useI18n();
  const [settled, setSettled] = React.useState(false);
  const [state, setState] = React.useState<"still" | "busy" | "failed">("still");

  async function change(done: boolean) {
    setState("busy");
    try {
      await settle(done);
      setSettled(done);
      setState("still");
    } catch {
      setState("failed");
    }
  }

  return (
    <li className="flex items-start gap-4 py-4 max-md:flex-wrap">
      <div className="min-w-0 flex-1 max-md:basis-full">
        <p className={cn("text-[15px] leading-relaxed whitespace-pre-line [overflow-wrap:anywhere]", settled && "opacity-60")}>
          {children}
        </p>
        <p className="mt-1 text-[13px] text-muted-foreground [overflow-wrap:anywhere]">{inOneLine(meta)}</p>
        <p role="status" className="text-[13px] text-destructive">
          {state === "failed" ? t("ws.admin.todo.failed") : null}
        </p>
      </div>
      {/* Settled, the line keeps its height and nothing takes the place of what was pressed: a second tap does nothing. */}
      <div className="flex shrink-0 items-center gap-2">
        {settled ? (
          <Button size="sm" variant="outline" inactive={state === "busy"} onClick={() => void change(false)}>
            {t("ws.admin.todo.undo")}
          </Button>
        ) : (
          <WriteTo email={email} letter={letter} t={t} said />
        )}
        {settled ? (
          <span
            role="status"
            className="inline-flex h-7 items-center gap-1.5 px-3 text-[13px] font-medium text-ok max-md:h-11 max-md:px-4"
          >
            <CircleCheckIcon aria-hidden="true" className="size-4" />
            {t("ws.admin.todo.doneSaid")}
          </span>
        ) : (
          <Button size="sm" variant="outline" inactive={state === "busy"} onClick={() => void change(true)}>
            <CheckIcon aria-hidden="true" />
            {t("ws.admin.todo.done")}
          </Button>
        )}
      </div>
    </li>
  );
}
