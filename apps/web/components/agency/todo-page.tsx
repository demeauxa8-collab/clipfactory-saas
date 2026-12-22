"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { ClockIcon, LoaderCircleIcon, PlusIcon } from "lucide-react";
import { Notice, PageTitle } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { Skeleton } from "@/components/workspace/ui/skeleton";
import { useAgency } from "./context";
import { campaignLabel, copy } from "./copy";
import { LaunchForm } from "./launch-dialog";
import { AgencyHeader, AgencyMain, focusNext, useShell } from "./shell";
import { movingOf, todoOf, type Moving } from "./todo";
import { movingWords, TodoRow } from "./todo-row";

export function TodoPage() {
  const agency = useAgency();
  const shell = useShell();
  const t = copy.todo;
  const tasks = todoOf(agency);
  const moving = movingOf(agency);
  const first = agency.status === "ready" && agency.campaigns.length === 0;
  const listRef = useArrows();

  const launch = (
    <Button variant="outline" onClick={() => shell.openLaunch()}>
      <PlusIcon aria-hidden="true" />
      {copy.nav.launch}
    </Button>
  );

  return (
    <>
      <AgencyHeader crumbs={[{ label: t.title }]}>
        {tasks.length && agency.status === "ready" ? <div className="md:hidden">{launch}</div> : null}
      </AgencyHeader>
      <AgencyMain narrow>
        {first ? (
          <>
            <PageTitle title={t.first.title} meta={t.first.body} />
            <div className="mt-6 rounded-md border border-border bg-surface p-6 max-md:p-4">
              <LaunchForm
                onLaunched={(text) => {
                  shell.say(text);
                  focusNext();
                }}
              />
            </div>
          </>
        ) : (
          <div className="flex items-start gap-4">
            <div className="min-w-0 flex-1">
              <PageTitle
                title={t.title}
                meta={agency.status === "ready" && tasks.length ? t.meta(tasks.length) : undefined}
              />
            </div>
            {agency.status === "ready" && tasks.length ? <div className="max-md:hidden">{launch}</div> : null}
          </div>
        )}

        {agency.status === "loading" ? <LoadingList /> : null}
        {agency.status === "failed" ? (
          <div className="mt-6">
            <Notice
              role="alert"
              tone="bad"
              title={t.error.title}
              action={<Button onClick={agency.reload}>{t.error.action}</Button>}
            >
              {t.error.body}
            </Notice>
          </div>
        ) : null}

        {agency.status === "ready" && !first ? (
          tasks.length ? (
            <ul ref={listRef} className="mt-6 overflow-hidden rounded-md border border-border bg-surface">
              {tasks.map((task, index) => (
                <TodoRow key={task.id} task={task} lead={index === 0} />
              ))}
            </ul>
          ) : (
            <div className="mt-6 rounded-md border border-border bg-surface px-6 py-12 text-center">
              <p className="text-[20px] font-semibold tracking-[-0.015em]">{t.empty.title}</p>
              <p className="mx-auto mt-1 max-w-[46ch] text-[14px] leading-relaxed text-muted-foreground">
                {moving.length ? t.empty.moving(moving.length) : t.empty.body}
              </p>
              <Button size="lg" className="mt-5" onClick={() => shell.openLaunch()}>
                <PlusIcon aria-hidden="true" />
                {copy.nav.launch}
              </Button>
            </div>
          )
        ) : null}

        {agency.status === "ready" && moving.length ? (
          <section aria-labelledby="moving" className="mt-8">
            <h2 id="moving" className="px-5 text-[13px] font-medium text-muted-foreground max-md:px-4">
              {t.moving.title}
            </h2>
            <ul className="mt-1">
              {moving.map((entry) => (
                <MovingRow key={entry.id} entry={entry} base={agency.base} />
              ))}
            </ul>
          </section>
        ) : null}
      </AgencyMain>
    </>
  );
}

/** Up and down walk the list, as in a mailbox; Enter opens the line, like any button. */
function useArrows() {
  const ref = React.useRef<HTMLUListElement>(null);
  React.useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      const step = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
      const active = document.activeElement;
      // Elsewhere on the page, in a menu or in a dialog, the arrows keep their usual job.
      if (!step || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || !ref.current) return;
      if (active !== document.body && !ref.current.contains(active)) return;
      const lines = [...ref.current.querySelectorAll<HTMLElement>("li > a, li > button")];
      const at = lines.findIndex((line) => line === active);
      const next = at < 0 ? (step > 0 ? lines[0] : undefined) : lines[at + step];
      if (!next) return;
      event.preventDefault();
      next.focus();
    };
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);
  return ref;
}

function MovingRow({ entry, base }: { entry: Moving; base: string }) {
  const Icon = entry.kind === "running" ? LoaderCircleIcon : ClockIcon;
  return (
    <li className="relative flex items-center gap-3 rounded-md px-5 py-2 text-[14px] transition-colors duration-150 hover:bg-muted/40 max-md:min-h-11 max-md:px-4">
      <Icon
        aria-hidden="true"
        className={`size-4 shrink-0 text-muted-foreground ${entry.kind === "running" ? "animate-spin motion-reduce:animate-none" : ""}`}
      />
      <p className="min-w-0 flex-1 text-muted-foreground">
        <Link
          href={`${base}/campaigns/${entry.campaign.id}` as Route}
          className="font-medium text-foreground outline-none after:absolute after:inset-0 after:rounded-md focus-visible:after:ring-2 focus-visible:after:ring-ring"
        >
          {campaignLabel(entry.campaign)}
        </Link>
        {" · "}
        {movingWords(entry)}
      </p>
    </li>
  );
}

function LoadingList() {
  return (
    <div
      role="status"
      aria-label={copy.todo.loading}
      className="ws-late mt-6 rounded-md border border-border bg-surface"
    >
      {[0, 1, 2, 3].map((row) => (
        <div
          key={row}
          className={`flex items-center gap-5 border-b border-border px-5 last:border-0 ${row ? "py-3" : "py-5"}`}
        >
          <Skeleton className={row ? "h-16 w-22 shrink-0" : "h-[107px] w-22 shrink-0"} />
          <div className="flex-1 space-y-2">
            <Skeleton className={row ? "h-4 w-56 max-w-full" : "h-6 w-72 max-w-full"} />
            <Skeleton className="h-3 w-40 max-w-full" />
          </div>
          <Skeleton className="h-8 w-24 max-md:hidden" />
        </div>
      ))}
    </div>
  );
}
