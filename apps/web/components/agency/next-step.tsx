"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { ArrowLeftIcon, CircleCheckIcon, PlusIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { useAgency } from "./context";
import { copy } from "./copy";
import { focusNext, useShell } from "./shell";
import { todoOf } from "./todo";
import { TodoRow } from "./todo-row";

/** The end of a path says what was done, then hands over the next thing to do. */
export function NextStep({
  title,
  body,
  campaignId,
  onUndo,
}: {
  title: string;
  body: string;
  /** What this campaign still asks for goes first: one client at a time. */
  campaignId: string;
  onUndo?: () => void;
}) {
  const agency = useAgency();
  const shell = useShell();
  const tasks = todoOf(agency);
  const task = tasks.find((entry) => entry.campaign.id === campaignId) ?? tasks[0];
  React.useEffect(focusNext, []);
  return (
    <div className="mx-auto max-w-[768px] pt-8 max-md:pt-2">
      <div className="flex items-start gap-3">
        <CircleCheckIcon aria-hidden="true" className="mt-1 size-6 shrink-0 text-ok" />
        <div role="status">
          <h1 className="text-[24px] leading-tight font-semibold tracking-[-0.02em]">{title}</h1>
          <p className="mt-1 text-[14px] leading-relaxed text-muted-foreground">{body}</p>
          {onUndo ? (
            <Button variant="link" size="sm" className="mt-1 h-8 px-0 max-md:h-11" onClick={onUndo}>
              {copy.send.notSent}
            </Button>
          ) : null}
        </div>
      </div>
      <h2 className="mt-10 mb-2 text-[13px] font-medium text-muted-foreground">
        {task ? copy.next.label : copy.next.clear}
      </h2>
      {task ? (
        <ul className="overflow-hidden rounded-md border border-border bg-surface">
          <TodoRow task={task} lead />
        </ul>
      ) : (
        <Button data-next size="lg" onClick={() => shell.openLaunch()}>
          <PlusIcon aria-hidden="true" />
          {copy.nav.launch}
        </Button>
      )}
      <Button asChild variant="ghost" className="mt-3 -ml-3">
        <Link href={agency.base as Route}>
          <ArrowLeftIcon aria-hidden="true" />
          {copy.next.back}
        </Link>
      </Button>
    </div>
  );
}
