"use client";

import Link from "next/link";
import type { Route } from "next";
import { ArrowLeftIcon, CircleCheckIcon, PlusIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { useAgency } from "./context";
import { copy } from "./copy";
import { useShell } from "./shell";
import { todoOf } from "./todo";
import { TodoRow } from "./todo-row";

/** The end of a path says what was done, then hands over the next thing to do. */
export function NextStep({
  title,
  body,
  preview,
}: {
  title: string;
  body: string;
  preview?: { href: string; label: string };
}) {
  const agency = useAgency();
  const shell = useShell();
  const task = todoOf(agency)[0];
  return (
    <div className="mx-auto max-w-[768px] pt-8 max-md:pt-2">
      <div className="flex items-start gap-3">
        <CircleCheckIcon aria-hidden="true" className="mt-1 size-6 shrink-0 text-ok" />
        <div>
          <h1 className="text-[24px] leading-tight font-semibold tracking-[-0.02em]">{title}</h1>
          <p className="mt-1 text-[14px] leading-relaxed text-muted-foreground">
            {body}{" "}
            {preview ? (
              <Link
                href={preview.href as Route}
                className="text-foreground underline underline-offset-4 outline-none hover:no-underline focus-visible:ring-2 focus-visible:ring-ring"
              >
                {preview.label}
              </Link>
            ) : null}
          </p>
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
        <Button size="lg" onClick={() => shell.openLaunch()}>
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
