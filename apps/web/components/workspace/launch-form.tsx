"use client";

import * as React from "react";
import { LinkIcon, PlusIcon, XIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { LookChoice } from "@/components/workspace/look-choice";
import { VideoThumb } from "@/components/workspace/thumb";
import { Button } from "@/components/workspace/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/workspace/ui/dialog";
import { Segmented } from "@/components/workspace/ui/segmented";
import { Select } from "@/components/workspace/ui/select";
import { useLaunch } from "@/components/workspace/use-launch";
import { useI18n } from "@/lib/i18n/client";
import { clipsPerVideo, knownRefusal, type Admission } from "@/lib/workspace/admission";
import { linksIn, withScheme } from "@/lib/workspace/links";
import type { Look } from "@/lib/workspace/looks";
import { youtubeId } from "@/lib/workspace/video";

type Props = {
  /** Where the clips go. Left out, the video gets a place of its own. */
  campaignId?: string;
  /** Campaigns to choose from, where none is imposed. */
  campaigns?: Array<{ id: string; name: string }>;
  admission: Admission;
  plan: PaywallPlan | null;
  /** How the last video was written: the same is offered for the next one. */
  lastLook?: Look | null;
  /** A video is being made: the next one waits for it. */
  running?: boolean;
  /** Something else on the page comes first, until there is a link here. */
  quiet?: boolean;
};

/**
 * One link, a few choices, one button. A pasted sentence leaves its link here, a pasted
 * list fills one line each. After @bollard/url-input.
 */
export function LaunchForm({
  campaignId,
  campaigns = [],
  admission,
  plan,
  lastLook,
  running = false,
  quiet = false,
}: Props) {
  const { t } = useI18n();
  const [campaign, setCampaign] = React.useState(campaignId ?? "");
  const launch = useLaunch({ campaignId: campaign || undefined, admission, plan });
  const linkLimit = Math.min(5, Math.max(1, admission.maxSources));
  const clipLimit = clipsPerVideo(admission);
  const [links, setLinks] = React.useState([""]);
  const [clipCount, setClipCount] = React.useState(clipLimit);
  const [look, setLook] = React.useState<Look>(lastLook ?? "brut");
  const [invalid, setInvalid] = React.useState<number | null>(null);
  const formId = React.useId();
  const refusal = knownRefusal(admission);

  function change(next: string[]) {
    setLinks(next.length > 0 ? next : [""]);
    setInvalid(null);
    launch.clear();
  }

  function refuse(index: number, message: string) {
    setInvalid(index);
    launch.fail(message);
    document.getElementById(`${formId}-link-${index}`)?.focus();
  }

  function paste(event: React.ClipboardEvent, index: number) {
    const pasted = linksIn(event.clipboardData.getData("text"));
    if (pasted.length === 0) return;
    event.preventDefault();
    const next = [...new Set([...links.slice(0, index), ...pasted, ...links.slice(index + 1)])].filter(Boolean);
    change(next.slice(0, linkLimit));
    if (next.length > linkLimit) launch.fail(t("ws.launch.tooMany", { count: linkLimit }));
  }

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (refusal && plan) return launch.openPaywall(refusal.paywall);
    // Typed or dictated, the link can still be inside a sentence.
    const urls = links.map((link) => linksIn(link)[0] ?? withScheme(link));
    for (const [index, url] of urls.entries()) {
      if (!url) return refuse(index, t("ws.launch.missing"));
      if (!URL.canParse(url)) return refuse(index, t("ws.launch.invalid"));
      if (urls.indexOf(url) !== index) return refuse(index, t("ws.launch.duplicate"));
    }
    void launch.launch(urls, clipCount, look);
  }

  const several = links.length > 1;
  return (
    <form onSubmit={handleSubmit} noValidate aria-label={t("ws.launch.name")}>
      <div className="space-y-3">
        {links.map((link, index) => {
          const id = `${formId}-link-${index}`;
          return (
            <div key={index}>
              <label htmlFor={id} className="mb-1.5 block text-[14px] font-medium">
                {several ? t("ws.launch.linkOf", { index: index + 1 }) : t("ws.launch.link")}
              </label>
              <div className="flex items-center gap-1 rounded-md border border-input bg-background pr-1 pl-1.5 transition-colors duration-150 focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/30 has-aria-invalid:border-destructive">
                {/* The still says at once that it is the right video. */}
                {youtubeId(withScheme(link)) ? (
                  <VideoThumb source={withScheme(link)} className="w-16" />
                ) : (
                  <LinkIcon aria-hidden="true" className="ml-1.5 size-4 shrink-0 text-muted-foreground" />
                )}
                <input
                  id={id}
                  inputMode="url"
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  aria-invalid={invalid === index || undefined}
                  aria-describedby={`${formId}-hint`}
                  value={link}
                  placeholder="https://www.youtube.com/watch?v=…"
                  onPaste={(event) => paste(event, index)}
                  onChange={(event) => change(links.map((value, i) => (i === index ? event.target.value : value)))}
                  // uikit-disable outline-none: the frame around it takes the focus ring
                  className="h-12 min-w-0 flex-1 bg-transparent px-2 text-[16px] outline-none placeholder:text-muted-foreground"
                />
                {several || link ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={several ? t("ws.launch.remove", { index: index + 1 }) : t("ws.launch.empty")}
                    onClick={() => {
                      change(links.filter((_, i) => i !== index));
                      document.getElementById(`${formId}-link-${Math.max(0, index - 1)}`)?.focus();
                    }}
                    className="text-muted-foreground hover:text-foreground"
                  >
                    <XIcon aria-hidden="true" />
                  </Button>
                ) : null}
              </div>
            </div>
          );
        })}
        {links.length < linkLimit && links.at(-1) ? (
          <Button type="button" variant="ghost" size="sm" onClick={() => change([...links, ""])} className="-ml-2.5">
            <PlusIcon aria-hidden="true" /> {t("ws.launch.add")}
          </Button>
        ) : null}
      </div>

      <div className="mt-5 flex flex-wrap gap-x-6 gap-y-4">
        <LookChoice name={`${formId}-look`} value={look} onChange={setLook} />
        {clipLimit > 1 ? (
          <Segmented
            legend={t("ws.launch.clips")}
            name={`${formId}-clips`}
            options={Array.from({ length: clipLimit }, (_, i) => ({ value: i + 1, label: i + 1 }))}
            value={Math.min(clipCount, clipLimit)}
            onChange={setClipCount}
          />
        ) : null}
        {campaigns.length > 0 ? (
          <div className="min-w-0 max-md:w-full">
            <label htmlFor={`${formId}-campaign`} className="mb-1.5 block text-[14px] font-medium">
              {t("ws.launch.campaign")}
            </label>
            <Select
              id={`${formId}-campaign`}
              value={campaign}
              onChange={(event) => setCampaign(event.target.value)}
              className="max-w-64 max-md:max-w-none"
            >
              <option value="">{t("ws.launch.noCampaign")}</option>
              {campaigns.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.name}
                </option>
              ))}
            </Select>
          </div>
        ) : null}
        <Button
          type="submit"
          size="lg"
          variant={quiet && !links.some(Boolean) ? "outline" : "default"}
          disabled={launch.busy}
          className="self-end max-md:w-full md:ml-auto"
        >
          {launch.busy
            ? t("ws.launch.busy")
            : refusal
              ? t(refusal.copy === "past_due" ? "ws.notice.past_due.action" : "common.seePlans")
              : t(clipLimit > 1 || several ? "ws.launch.submit" : "ws.launch.submitOne")}
        </Button>
      </div>

      <div className="mt-3 space-y-2">
        {launch.feedback}
        <p id={`${formId}-hint`} className="text-[13px] text-pretty leading-relaxed text-muted-foreground">
          {refusal ? (
            <span className="font-medium text-foreground">{t(`ws.launch.blocked.${refusal.copy}`)}</span>
          ) : running ? (
            t("ws.launch.running")
          ) : admission.trial ? (
            t("ws.launch.trial", { minutes: admission.trial.maxVideoMinutes })
          ) : (
            [
              several ? t("ws.launch.inTurn") : null,
              admission.balance === null ? null : t("ws.launch.left", { count: admission.balance }),
              t("ws.launch.counted"),
            ]
              .filter(Boolean)
              .join(" ")
          )}
        </p>
      </div>
      {launch.dialog}
    </form>
  );
}

/** The same form behind a button, where the page is about something else. */
export function LaunchButton({ defaultOpen = false, quiet = false, ...props }: Props & { defaultOpen?: boolean }) {
  const { t } = useI18n();
  const [open, setOpen] = React.useState(defaultOpen);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant={quiet || knownRefusal(props.admission) ? "outline" : "default"} className="max-md:w-full">
          <PlusIcon aria-hidden="true" />
          {t("ws.campaign.addVideo")}
        </Button>
      </DialogTrigger>
      <DialogContent closeLabel={t("common.close")}>
        <DialogTitle>{t("ws.campaign.addVideo")}</DialogTitle>
        <DialogDescription className="mt-1 mb-5">{t("ws.launch.lead")}</DialogDescription>
        <LaunchForm {...props} />
      </DialogContent>
    </Dialog>
  );
}
