"use client";

import * as React from "react";
import { CheckIcon, XIcon } from "lucide-react";
import { EmptyBox, PageTitle } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { ClipDialog } from "./clip-dialog";
import { ClipFrame } from "./clip-frame";
import { useAgency } from "./context";
import { copy } from "./copy";
import { NextStep } from "./next-step";
import { SendPanel } from "./send-panel";
import { AgencyHeader } from "./shell";
import { sortOf } from "./todo";
import type { Clip } from "./types";

const t = copy.summary;

/** The end of a sort: what is kept, what is not, and the one thing left to do, send. */
export function TriageSummary({ campaignId }: { campaignId: string }) {
  const agency = useAgency();
  const [sent, setSent] = React.useState(false);
  const [opened, setOpened] = React.useState<Clip | null>(null);
  const campaign = agency.campaigns.find((entry) => entry.id === campaignId);
  if (!campaign) return null;
  const batch = sortOf(campaignId, agency.clips);
  const kept = batch.filter((clip) => clip.state === "kept");
  const discarded = batch.filter((clip) => clip.state === "discarded");
  const left = batch.length - kept.length - discarded.length;

  return (
    <>
      <AgencyHeader crumbs={[{ label: copy.nav.todo, href: agency.base }, { label: campaign.client }]} />
      <main className="mx-auto w-full max-w-[1180px] px-8 pt-6 pb-24 max-md:px-4">
        {sent ? (
          <NextStep title={copy.send.done(campaign)} body={copy.send.doneBody} />
        ) : batch.length === 0 ? (
          <EmptyBox title={copy.triage.nothing.title}>{copy.triage.nothing.body}</EmptyBox>
        ) : (
          <div className="grid grid-cols-[minmax(0,1fr)_380px] grid-rows-[auto_1fr] items-start gap-x-10 gap-y-6 max-lg:grid-cols-1 max-lg:grid-rows-none">
            <PageTitle
              title={t.title(kept.length, batch.length)}
              meta={kept.length ? (left ? t.partial(left) : t.all) : t.none}
            />
            {kept.length ? (
              <section
                aria-labelledby="send"
                className="rounded-md border border-border bg-surface p-5 max-md:p-4 lg:sticky lg:top-18 lg:row-span-2"
              >
                <h2 id="send" className="mb-4 text-[17px] font-semibold tracking-[-0.01em]">
                  {copy.send.title(campaign)}
                </h2>
                <SendPanel
                  campaign={campaign}
                  clips={kept}
                  tone="first"
                  onSent={() => {
                    agency.confirm(campaign.id);
                    setSent(true);
                  }}
                />
              </section>
            ) : null}
            <div className="min-w-0 space-y-10">
              {kept.length ? (
                <ul
                  aria-label={t.keptLabel}
                  className="grid grid-cols-[repeat(auto-fill,minmax(112px,1fr))] gap-x-3 gap-y-5 max-md:grid-cols-3"
                >
                  {kept.map((clip) => (
                    <li key={clip.id} className="relative">
                      <ClipFrame clip={clip} className="w-full" />
                      <button
                        type="button"
                        onClick={() => setOpened(clip)}
                        className="mt-2 line-clamp-2 text-left text-[13px] leading-snug outline-none after:absolute after:inset-0 after:rounded-sm after:transition-colors after:duration-150 hover:after:bg-foreground/10 focus-visible:after:ring-2 focus-visible:after:ring-ring"
                      >
                        {clip.title}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}
              {discarded.length ? (
                <section aria-labelledby="discarded">
                  <h2 id="discarded" className="text-[15px] font-semibold">
                    {t.discarded(discarded.length)}
                    <span className="ml-2 text-[13px] font-normal text-muted-foreground">
                      {t.discardedHint(campaign)}
                    </span>
                  </h2>
                  <ul className="mt-2 divide-y divide-border">
                    {discarded.map((clip) => (
                      <li key={clip.id} className="flex items-center gap-3 py-2">
                        <ClipFrame clip={clip} className="w-7 shrink-0 opacity-60" />
                        <p className="min-w-0 flex-1 truncate text-[14px] text-muted-foreground" title={clip.title}>
                          {clip.title}
                        </p>
                        <Button variant="ghost" size="sm" onClick={() => agency.keep(clip.id)}>
                          <CheckIcon aria-hidden="true" />
                          {t.keep}
                        </Button>
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}
            </div>
          </div>
        )}
      </main>
      <ClipDialog
        clip={opened}
        onClose={() => setOpened(null)}
        action={
          opened ? (
            <Button
              variant="outline"
              onClick={() => {
                agency.discard(opened.id);
                setOpened(null);
              }}
            >
              <XIcon aria-hidden="true" />
              {t.drop}
            </Button>
          ) : undefined
        }
      />
    </>
  );
}
