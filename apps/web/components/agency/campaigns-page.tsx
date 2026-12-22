"use client";

import Link from "next/link";
import type { Route } from "next";
import { PlusIcon } from "lucide-react";
import { EmptyBox, PageTitle } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/workspace/ui/table";
import { useAgency } from "./context";
import { campaignLabel, copy } from "./copy";
import { AgencyHeader, useShell } from "./shell";
import { movingOf, todoOf } from "./todo";
import { movingWords, taskWords } from "./todo-row";

const t = copy.campaigns;

/** The table of the workspace, whose last column now says the next step instead of a system state. */
export function CampaignsPage() {
  const agency = useAgency();
  const shell = useShell();
  const tasks = todoOf(agency);
  const moving = movingOf(agency);

  const step = (id: string) => {
    const task = tasks.find((entry) => entry.campaign.id === id);
    if (task) return { text: taskWords(task).title, mine: true };
    const entry = moving.find((one) => one.campaign.id === id);
    return { text: entry ? movingWords(entry) : t.quiet, mine: false };
  };

  return (
    <>
      <AgencyHeader crumbs={[{ label: t.title }]} />
      <main className="mx-auto w-full max-w-[1180px] px-8 pt-6 pb-24 max-md:px-4">
        <PageTitle
          title={t.title}
          meta={agency.campaigns.length ? t.meta(agency.campaigns.length) : undefined}
          actions={
            <Button onClick={() => shell.openLaunch()}>
              <PlusIcon aria-hidden="true" />
              {copy.nav.launch}
            </Button>
          }
        />
        <div className="mt-6">
          {agency.campaigns.length ? (
            <Table>
              <TableHeader className="max-md:hidden">
                <TableRow>
                  <TableHead>{t.columns.campaign}</TableHead>
                  <TableHead className="w-[38%] max-md:hidden">{t.columns.next}</TableHead>
                  <TableHead className="w-20 text-right max-md:hidden">{t.columns.clips}</TableHead>
                  <TableHead className="w-44 max-lg:hidden">{t.columns.activity}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {agency.campaigns.map((campaign) => {
                  const next = step(campaign.id);
                  const line = <span className={next.mine ? "font-medium" : "text-muted-foreground"}>{next.text}</span>;
                  return (
                    <TableRow key={campaign.id} className="relative">
                      <TableCell>
                        <Link
                          href={`${agency.base}/campaigns/${campaign.id}` as Route}
                          className="line-clamp-2 text-[14px] font-medium outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset"
                        >
                          {campaignLabel(campaign)}
                        </Link>
                        <span className="mt-0.5 block md:hidden">{line}</span>
                      </TableCell>
                      <TableCell className="max-md:hidden">{line}</TableCell>
                      <TableCell className="text-right tabular-nums max-md:hidden">
                        {agency.clips.filter((clip) => clip.campaignId === campaign.id).length}
                      </TableCell>
                      <TableCell className="text-muted-foreground max-lg:hidden">{campaign.activity}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          ) : (
            <EmptyBox title={t.none.title}>{t.none.body}</EmptyBox>
          )}
        </div>
      </main>
    </>
  );
}
