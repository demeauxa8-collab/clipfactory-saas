"use client";

import * as React from "react";
import { ExternalLinkIcon } from "lucide-react";
import { PaywallDialog, type PaywallPlan } from "@/components/product/paywall-dialog";
import { Notice } from "@/components/workspace/parts";
import { Problem } from "@/components/workspace/problem";
import { ActButton } from "@/components/workspace/prospects/act-button";
import { LinkField } from "@/components/workspace/prospects/link-field";
import type { ActOnProspect } from "@/components/workspace/prospects/use-prospect";
import { useI18n } from "@/lib/i18n/client";
import { describeJobFailure, nextStep } from "@/lib/job-failure";
import type { Admission } from "@/lib/workspace/admission";
import { linksIn, withScheme } from "@/lib/workspace/links";
import type { ProspectVideo } from "@/lib/workspace/prospect-queries";
import type { Prospect } from "@/lib/workspace/prospects";
import { youtubeId } from "@/lib/workspace/video";

/** Their video gave no clip: why, and another one of theirs in its place. */
export function StoppedVideo({
  prospect,
  video,
  admission,
  plan,
  act,
}: {
  prospect: Prospect;
  /** Null: it was deleted from the account. */
  video: ProspectVideo | null;
  admission: Admission;
  plan: PaywallPlan | null;
  act: ActOnProspect;
}) {
  const { t } = useI18n();
  const id = React.useId();
  const [link, setLink] = React.useState("");
  const [wrong, setWrong] = React.useState(false);
  const [paywall, setPaywall] = React.useState(true);
  const canceled = video?.status === "canceled";
  const copy = !video
    ? { title: t("ws.prospects.stopped.gone"), body: t("ws.prospects.stopped.goneBody") }
    : canceled
      ? { title: t("ws.video.canceled"), body: t("ws.prospects.stopped.canceledBody") }
      : describeJobFailure(video.error_code ?? "", video.error_message, t, admission.maxVideoMinutes);
  // Where the others are: on their channel when it is known, else under its name.
  const others = /^https:\/\/(\w+\.)?youtube\.com\//.test(prospect.profile)
    ? `${prospect.profile}/videos`
    : video?.source_channel
      ? `https://www.youtube.com/results?search_query=${encodeURIComponent(video.source_channel)}`
      : null;
  const same = video && (canceled || nextStep(video.error_code) === "relaunch") ? video.source_url : null;

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const url = linksIn(link)[0] ?? withScheme(link);
    if (youtubeId(url)) {
      setPaywall(true);
      return void act.run("video", () => act.another(url));
    }
    setWrong(true);
    document.getElementById(id)?.focus();
  }

  return (
    <>
      <Notice
        tone={canceled ? "still" : "bad"}
        title={copy.title}
        action={
          same ? (
            <ActButton act={act} name="same" size="sm" variant="outline" onClick={() => void act.run("same", () => act.another(same))}>
              {t("ws.video.retry")}
            </ActButton>
          ) : null
        }
      >
        {copy.body}
      </Notice>
      <form onSubmit={submit} noValidate className="mt-6">
        <LinkField
          id={id}
          of="video"
          label={t("ws.prospects.stopped.another")}
          example={t("ws.prospects.add.videoExample")}
          value={link}
          error={wrong ? t("errors.codes.unsupported_source") : null}
          onChange={(value) => {
            setLink(value);
            setWrong(false);
          }}
        />
        {act.error ? <Problem error={act.error} className="mt-1.5" /> : null}
        <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-1">
          <ActButton act={act} name="video" type="submit" size="lg" className="max-md:w-full">
            {t("ws.prospects.add.submit")}
          </ActButton>
          {others ? (
            <a
              href={others}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 rounded-sm text-[14px] font-medium text-primary underline underline-offset-4 outline-none hover:no-underline focus-visible:ring-2 focus-visible:ring-ring max-md:py-3"
            >
              {t("ws.prospects.stopped.more")}
              <ExternalLinkIcon aria-hidden="true" className="size-3" />
            </a>
          ) : null}
        </div>
      </form>
      {act.error?.paywall && plan ? (
        <PaywallDialog reason={act.error.paywall} plan={plan} open={paywall} onOpenChange={setPaywall} />
      ) : null}
    </>
  );
}
