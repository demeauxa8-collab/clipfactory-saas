"use client";

import * as React from "react";
import Link from "next/link";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { PlusIcon } from "lucide-react";
import { PaywallDialog, type PaywallPlan, type PaywallReason } from "@/components/product/paywall-dialog";
import { Problem } from "@/components/workspace/problem";
import { LinkField } from "@/components/workspace/prospects/link-field";
import { useRefresh } from "@/components/workspace/refresh";
import { Button } from "@/components/workspace/ui/button";
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from "@/components/workspace/ui/dialog";
import { ApiError, apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { track } from "@/lib/analytics";
import { useI18n } from "@/lib/i18n/client";
import { useEvent } from "@/lib/use-event";
import { knownRefusal, type Admission } from "@/lib/workspace/admission";
import { isTwitch, linksIn, withScheme } from "@/lib/workspace/links";
import { sortLinks } from "@/lib/workspace/prospects";
import { youtubeId } from "@/lib/workspace/video";

const isVideo = (link: string) => youtubeId(link) !== null;
type Field = "profile" | "video";

type Props = {
  admission: Admission;
  plan: PaywallPlan | null;
  /** Pasted before the form was there. */
  start?: Partial<Record<Field, string>>;
};

/** Two links: who, and one of their videos. Pasted together, each one finds its field. */
export function ProspectForm({ admission, plan, start }: Props) {
  const { locale, t } = useI18n();
  const router = useRouter();
  const refresh = useRefresh();
  const id = React.useId();
  const [links, setLinks] = React.useState({ profile: "", video: "", ...start });
  const [wrong, setWrong] = React.useState<{ field: Field; message: string } | null>(null);
  const [error, setError] = React.useState<DescribedError | null>(null);
  const [known, setKnown] = React.useState<string | null>(null);
  const [paywall, setPaywall] = React.useState<PaywallReason | null>(null);
  const [busy, setBusy] = React.useState(false);
  const refusal = knownRefusal(admission);

  function change(next: Partial<Record<Field, string>>) {
    setLinks((before) => ({ ...before, ...next }));
    setWrong(null);
    setError(null);
    setKnown(null);
  }

  function paste(event: React.ClipboardEvent, into: Field) {
    const found = sortLinks(event.clipboardData.getData("text"), isVideo);
    // One link that belongs here is left to the browser: it goes where the caret is.
    const elsewhere = into === "profile" ? found.video : found.profile;
    if (!elsewhere) return;
    event.preventDefault();
    change(found);
    const empty: Field = into === "profile" ? "profile" : "video";
    if (!found[empty]) document.getElementById(`${id}-${empty}`)?.focus();
  }

  function refuse(field: Field, message: string) {
    setWrong({ field, message });
    document.getElementById(`${id}-${field}`)?.focus();
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (refusal && plan) return setPaywall(refusal.paywall);
    const profile = links.profile.trim();
    const video = linksIn(links.video)[0] ?? withScheme(links.video);
    if (!profile) return refuse("profile", t("ws.prospects.add.noProfile"));
    if (!video) return refuse("video", t("ws.prospects.add.noVideo"));
    if (!isVideo(video))
      return refuse("video", t(isTwitch(video) ? "ws.launch.twitch" : "errors.codes.unsupported_source"));
    setBusy(true);
    setError(null);
    void track("prospect_added", {});
    try {
      const made = await apiFetch<{ id: string }>("/prospects", { method: "POST", json: { profile, video } });
      router.push(`/app/prospects/${made.id}` as Route);
      refresh();
    } catch (caught) {
      setBusy(false);
      const described = describeApiError(caught, t, { subscriptionStatus: admission.subscriptionStatus, locale });
      const code = caught instanceof ApiError ? caught.code : null;
      if (code === "unknown_profile" || code === "profile_is_a_video") return refuse("profile", described.message);
      setError(described);
      if (described.paywall && plan) setPaywall(described.paywall);
      if (code !== "already_yours") return;
      const { detail } = ((caught as ApiError).detail ?? {}) as { detail?: { prospect_id?: string } };
      setKnown(detail?.prospect_id ?? null);
    }
  }

  const field = (of: Field) => (
    <LinkField
      id={`${id}-${of}`}
      of={of}
      label={t(`ws.prospects.add.${of}`)}
      example={t(`ws.prospects.add.${of}Example`)}
      value={links[of]}
      error={wrong?.field === of ? wrong.message : null}
      describedBy={`${id}-hint`}
      onChange={(value) => change({ [of]: value })}
      onPaste={(event) => paste(event, of)}
      // Side by side, both links and the button stay on one line whatever is said under them.
      className="min-w-0 @min-[720px]:row-span-3 @min-[720px]:grid @min-[720px]:grid-rows-subgrid"
    />
  );
  return (
    <form onSubmit={submit} noValidate aria-label={t("ws.prospects.add.name")} className="@container">
      <div className="grid grid-cols-[minmax(0,1fr)] gap-3 @min-[720px]:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] @min-[720px]:gap-y-0">
        {field("profile")}
        {field("video")}
        <Button
          type="submit"
          size="lg"
          disabled={busy}
          className="h-[50px] px-5 max-md:h-12 @min-[720px]:col-start-3 @min-[720px]:row-start-2"
        >
          {t(
            busy
              ? "ws.launch.busy"
              : refusal
                ? refusal.copy === "past_due"
                  ? "ws.notice.past_due.action"
                  : "common.seePlans"
                : "ws.prospects.add.submit",
          )}
        </Button>
      </div>
      <div className="mt-2 empty:hidden">
        {error ? (
          <div className="flex flex-wrap items-baseline gap-x-1.5 text-[14px]">
            <Problem error={error} className="text-[14px]" />
            {known ? (
              <Link
                href={`/app/prospects/${known}` as Route}
                className="font-medium text-primary underline underline-offset-4"
              >
                {t("ws.prospects.add.open")}
              </Link>
            ) : null}
          </div>
        ) : null}
      </div>
      <p id={`${id}-hint`} className="mt-3 text-[13px] leading-relaxed text-pretty text-muted-foreground">
        {refusal ? (
          <span className="font-medium text-foreground">{t(`ws.launch.blocked.${refusal.copy}`)}</span>
        ) : (
          <>
            {t("ws.prospects.add.hint")}
            {admission.trial ? <span className="block text-foreground">{t("ws.prospects.add.trial")}</span> : null}
          </>
        )}
      </p>
      {paywall && plan ? (
        <PaywallDialog
          reason={paywall}
          plan={plan}
          open
          onOpenChange={(open) => {
            if (!open) setPaywall(null);
          }}
          sourceContext={links.video}
          availableCredits={paywall === "insufficient_credits" ? (admission.balance ?? undefined) : undefined}
        />
      ) : null}
    </form>
  );
}

/**
 * The same form behind a button: the people who wait come first. A link pasted anywhere on the page
 * opens it, already in its field.
 */
export function AddProspect({
  quiet,
  ...form
}: Omit<Props, "start"> & {
  /** Something else on the page comes first. */
  quiet: boolean;
}) {
  const { t } = useI18n();
  const [open, setOpen] = React.useState(false);
  const [pasted, setPasted] = React.useState<Props["start"]>();

  const onPaste = useEvent((event: ClipboardEvent) => {
    if (open || (event.target instanceof Element && event.target.closest("input, textarea, [contenteditable]"))) return;
    const found = sortLinks(event.clipboardData?.getData("text") ?? "", isVideo);
    if (!found.profile && !found.video) return;
    event.preventDefault();
    setPasted(found);
    setOpen(true);
  });
  React.useEffect(() => {
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [onPaste]);

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) setPasted(undefined);
      }}
    >
      <DialogTrigger asChild>
        <Button size="lg" variant={quiet ? "outline" : "default"} className="max-md:w-full">
          <PlusIcon aria-hidden="true" />
          {t("ws.prospects.add.name")}
        </Button>
      </DialogTrigger>
      <DialogContent
        closeLabel={t("common.close")}
        aria-describedby={undefined}
        onOpenAutoFocus={(event) => {
          // The link still missing is the one to paste; with both, there is only the button to press.
          const form = event.currentTarget as HTMLElement;
          const missing = [...form.querySelectorAll("input")].find((input) => !input.value);
          event.preventDefault();
          (missing ?? form.querySelector<HTMLElement>("[type=submit]"))?.focus();
        }}
      >
        <DialogTitle className="mb-5">{t("ws.prospects.add.name")}</DialogTitle>
        <ProspectForm {...form} start={pasted} />
      </DialogContent>
    </Dialog>
  );
}
