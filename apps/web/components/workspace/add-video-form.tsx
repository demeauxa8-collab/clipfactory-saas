"use client";

import * as React from "react";
import { PlusIcon, XIcon } from "lucide-react";
import type { PaywallPlan, PaywallReason } from "@/components/product/paywall-dialog";
import { Button } from "@/components/workspace/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/workspace/ui/dialog";
import { Input } from "@/components/workspace/ui/input";
import { useLaunch } from "@/components/workspace/use-launch";
import { useI18n } from "@/lib/i18n/client";

/** What admission will allow, read by the page from the account's plan or trial. */
export type Admission = {
  maxSources: number;
  maxClips: number;
  trial: { used: boolean; maxVideoMinutes: number; maxClips: number } | null;
  subscriptionStatus: string | null;
  balance: number | null;
};

/** A refusal the page already knows about: say it before anyone types a link. */
function knownRefusal(admission: Admission): {
  copy: "trial_used" | "past_due" | "none" | "credits";
  paywall: PaywallReason;
} | null {
  if (admission.trial?.used) return { copy: "trial_used", paywall: "trial_used" };
  if (admission.subscriptionStatus === "past_due") return { copy: "past_due", paywall: "past_due" };
  if (!admission.trial && !admission.subscriptionStatus)
    return { copy: "none", paywall: "no_subscription" };
  if (admission.balance !== null && admission.balance <= 0)
    return { copy: "credits", paywall: "insufficient_credits" };
  return null;
}

/** Links are often pasted without their scheme from a phone. */
function normalize(source: string): string {
  const value = source.trim();
  return /^(www\.|m\.)?(youtube\.com|youtu\.be)\//i.test(value) ? `https://${value}` : value;
}

type Props = { campaignId: string; admission: Admission; plan: PaywallPlan | null };

export function AddVideoForm({ campaignId, admission, plan }: Props) {
  const { t } = useI18n();
  const launch = useLaunch({ campaignId, admission, plan });
  const sourceLimit = Math.min(5, Math.max(1, admission.maxSources));
  const clipLimit = Math.min(3, Math.max(1, admission.maxClips));
  const [sources, setSources] = React.useState([""]);
  const [clipCount, setClipCount] = React.useState(clipLimit);
  const [invalid, setInvalid] = React.useState<number | null>(null);
  const formId = React.useId();
  const refusal = knownRefusal(admission);

  function refuse(index: number, message: string) {
    setInvalid(index);
    launch.fail(message);
    document.getElementById(`${formId}-source-${index}`)?.focus();
  }

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (refusal && plan) {
      launch.openPaywall(refusal.paywall);
      return;
    }
    const urls = sources.map(normalize);
    for (const [index, url] of urls.entries()) {
      if (!url) return refuse(index, t("ws.add.required"));
      if (!URL.canParse(url)) return refuse(index, t("submit.invalidUrl", { index: index + 1 }));
      if (urls.indexOf(url) !== index) return refuse(index, t("submit.duplicate"));
    }
    void launch.launch(urls, clipCount);
  }

  const hint = admission.trial
    ? t("submit.trial", {
        minutes: admission.trial.maxVideoMinutes,
        clips: admission.trial.maxClips,
      })
    : sourceLimit === 1
      ? t("submit.oneAtATime")
      : sources.length === 1
        ? t("submit.single")
        : t("submit.many", { count: sources.length });

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-5">
      <div className="space-y-3">
        {sources.map((source, index) => {
          const id = `${formId}-source-${index}`;
          return (
            <div key={index}>
              <label htmlFor={id} className="mb-1.5 block text-[14px] font-medium">
                {sources.length === 1 ? t("ws.add.firstLabel") : t("submit.sourceLabel", { index: index + 1 })}
              </label>
              <div className="flex gap-2">
                <Input
                  id={id}
                  type="url"
                  inputMode="url"
                  autoComplete="off"
                  aria-invalid={invalid === index || undefined}
                  aria-describedby={`${formId}-hint`}
                  value={source}
                  onChange={(event) => {
                    const next = event.target.value;
                    setSources((current) => current.map((value, i) => (i === index ? next : value)));
                    setInvalid(null);
                    launch.clear();
                  }}
                  onBlur={(event) => {
                    const value = normalize(event.target.value);
                    if (value && !URL.canParse(value)) {
                      setInvalid(index);
                      launch.fail(t("submit.invalidUrl", { index: index + 1 }));
                    }
                  }}
                  placeholder="https://www.youtube.com/watch?v=…"
                />
                {sources.length > 1 ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={t("submit.remove", { index: index + 1 })}
                    onClick={() => {
                      setSources((current) => current.filter((_, i) => i !== index));
                      setInvalid(null);
                      launch.clear();
                    }}
                  >
                    <XIcon aria-hidden="true" />
                  </Button>
                ) : null}
              </div>
            </div>
          );
        })}
        {sources.length < sourceLimit ? (
          <Button type="button" variant="outline" size="sm" onClick={() => setSources((current) => [...current, ""])}>
            <PlusIcon aria-hidden="true" /> {t("submit.add")}
          </Button>
        ) : null}
      </div>

      <fieldset>
        <legend className="mb-1.5 text-[14px] font-medium">{t("submit.clipCount")}</legend>
        <div className="inline-flex gap-1 rounded-md bg-muted p-1">
          {Array.from({ length: clipLimit }, (_, i) => i + 1).map((count) => (
            <label key={count} className="relative">
              <input
                type="radio"
                name={`${formId}-clips`}
                value={count}
                checked={clipCount === count}
                onChange={() => setClipCount(count)}
                className="peer absolute inset-0 size-full cursor-pointer opacity-0"
              />
              <span className="flex h-7 min-w-10 items-center justify-center rounded-sm px-3 text-[14px] font-medium text-muted-foreground transition-colors duration-150 peer-checked:bg-surface peer-checked:text-foreground peer-checked:ring-1 peer-checked:ring-input peer-focus-visible:ring-2 peer-focus-visible:ring-ring max-md:h-10 max-md:min-w-12">
                {count}
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <p id={`${formId}-hint`} className="max-w-[64ch] text-[13px] leading-relaxed text-muted-foreground">
        {refusal ? (
          <span className="font-medium text-foreground">{t(`ws.add.blocked.${refusal.copy}`)}</span>
        ) : (
          <>
            {hint} {t("submit.creditRule")}{" "}
            {admission.balance !== null
              ? t("ws.add.balance", { credits: t("common.credits", { count: admission.balance }) })
              : null}
          </>
        )}
      </p>
      {launch.feedback}
      <Button type="submit" size="lg" disabled={launch.busy} className="max-md:w-full">
        {launch.busy
          ? t("submit.busy")
          : refusal
            ? t(refusal.copy === "past_due" ? "ws.notice.past_due.action" : "common.seePlans")
            : t(sources.length === 1 ? "submit.submitOne" : "submit.submitMany")}
      </Button>
      {launch.dialog}
    </form>
  );
}

export function AddVideoButton({ defaultOpen = false, quiet = false, ...props }: Props & {
  defaultOpen?: boolean;
  /** Another action on the page comes first. */
  quiet?: boolean;
}) {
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
        <DialogTitle>{t("ws.add.title")}</DialogTitle>
        <DialogDescription className="mt-1 mb-5">{t("ws.add.lead")}</DialogDescription>
        <AddVideoForm {...props} />
      </DialogContent>
    </Dialog>
  );
}
