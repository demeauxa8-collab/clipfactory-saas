"use client";

import * as React from "react";
import { LinkIcon, PlusIcon, XIcon } from "lucide-react";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import { LookChoice } from "@/components/workspace/look-choice";
import { ButtonLink, Disclosure } from "@/components/workspace/parts";
import { VideoThumb } from "@/components/workspace/thumb";
import { skipTrade, TradeQuestion } from "@/components/workspace/trade-choice";
import { Button } from "@/components/workspace/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/workspace/ui/dialog";
import { Input, Textarea } from "@/components/workspace/ui/input";
import { Segmented } from "@/components/workspace/ui/segmented";
import { Select } from "@/components/workspace/ui/select";
import { useLaunch } from "@/components/workspace/use-launch";
import { LIVE } from "@/content/launch";
import { useI18n } from "@/lib/i18n/client";
import { formatLength } from "@/lib/i18n/format";
import { Rich } from "@/lib/i18n/rich";
import { typeset } from "@/lib/typeset";
import { clipsPerVideo, knownRefusal, type Admission } from "@/lib/workspace/admission";
import { briefLeft } from "@/lib/workspace/brief";
import { isTwitch, linksIn, TWITCH_TO_YOUTUBE, withScheme } from "@/lib/workspace/links";
import type { Look } from "@/lib/workspace/looks";
import { briefForClient, campaignOfBrief, campaignToGoOnWith, type NewCampaign, type Trade } from "@/lib/workspace/trade";
import { youtubeId } from "@/lib/workspace/video";
import { cn } from "@/lib/utils";

type Props = {
  /** Where the clips go. Left out, the video gets a place of its own. */
  campaignId?: string;
  /** Campaigns to choose from, where none is imposed. */
  campaigns?: Array<{ id: string; name: string; brief: string | null }>;
  /** The brief that `campaignId` already has. */
  brief?: string | null;
  /** Where the last video went. */
  lastCampaign?: string | null;
  admission: Admission;
  plan: PaywallPlan | null;
  /** How the last video was written: the same is offered for the next one. */
  lastLook?: Look | null;
  /** The video being made: the next one waits for it. */
  running?: string | null;
  /** How long a video usually takes. */
  minutes?: number | null;
  /** Something else on the page comes first, until there is a link here. */
  quiet?: boolean;
  /** Somebody who has done this before: the choices come with the link. */
  compact?: boolean;
  /** Pasted on the site before signing in: its link is already here. */
  video?: string | null;
  /** What its owner said they do, and whether it is the time to ask. */
  trade?: { said: Trade | null; ask: boolean };
};

export function LaunchForm(props: Props) {
  const { t } = useI18n();
  if (!props.running) return <LinkForm {...props} />;
  // One video at a time: never a field that would only refuse.
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 text-[14px]">
      <p className="min-w-0 flex-1 basis-60 leading-relaxed">{t("ws.launch.running")}</p>
      <ButtonLink href={`/app/jobs/${props.running}`} variant="outline">
        {t("ws.launch.seeRunning")}
      </ButtonLink>
    </div>
  );
}

/** Typed or dictated, the link can still be inside a sentence. */
const addressIn = (typed: string) => linksIn(typed)[0] ?? withScheme(typed);

/**
 * One link, one button, a few choices. A pasted sentence leaves its link here, a pasted
 * list fills one line each. After @bollard/url-input.
 */
function LinkForm({
  campaignId,
  campaigns = [],
  brief: given = null,
  lastCampaign,
  admission,
  plan,
  lastLook,
  minutes = null,
  quiet = false,
  compact = false,
  video = null,
  trade: known,
}: Props) {
  const { t } = useI18n();
  const [asking] = React.useState(known?.ask ?? false); // the answer does not take the question away
  const [said, setSaid] = React.useState<Trade | null>(known?.said ?? null);
  // Filed where it was opened: nothing to say about it here.
  const trade = campaignId ? null : said;
  const [picked, setPicked] = React.useState<string | null>(campaignId ?? null);
  const [written, setWritten] = React.useState<{ text: string; campaign: string; client: string } | null>(null);
  const campaign = picked ?? campaignToGoOnWith(trade, campaigns, lastCampaign, written?.text ?? null);
  const pasted = trade === "agency" ? briefForClient(written, campaign) : (written?.text ?? null);
  const launch = useLaunch({ campaignId: campaign || undefined, admission, plan });
  const linkLimit = Math.min(5, Math.max(1, admission.maxSources));
  const clipLimit = clipsPerVideo(admission);
  const [links, setLinks] = React.useState([video ? `https://www.youtube.com/watch?v=${video}` : ""]);
  const [opened, setOpened] = React.useState(!compact || video !== null);
  const [clipCount, setClipCount] = React.useState(clipLimit);
  const [look, setLook] = React.useState<Look>(lastLook ?? "brut");
  const brief = pasted ?? campaigns.find(({ id }) => id === campaign)?.brief ?? given ?? "";
  const [invalid, setInvalid] = React.useState<number | null>(null);
  const [client, setClient] = React.useState("");
  const formId = React.useId();
  const refusal = knownRefusal(admission);

  function change(next: string[]) {
    setLinks(next.length > 0 ? next : [""]);
    if (next.some(Boolean)) setOpened(true);
    setInvalid(null);
    launch.clear();
  }

  const notAVideo = (link: string) => t(isTwitch(link) ? "ws.launch.twitch" : "errors.codes.unsupported_source");

  function refuse(index: number, message: string) {
    setInvalid(index);
    launch.fail(message);
    document.getElementById(`${formId}-link-${index}`)?.focus();
  }

  React.useEffect(() => {
    // Pasted while the page was still loading: the link is in the field, not in the state.
    const field = document.getElementById(`${formId}-link-0`) as HTMLInputElement | null;
    if (field?.value) change([field.value]);
  }, []);

  function paste(event: React.ClipboardEvent, index: number) {
    const pasted = linksIn(event.clipboardData.getData("text"));
    if (pasted.length === 0) return;
    event.preventDefault();
    const next = [...new Set([...links.slice(0, index), ...pasted, ...links.slice(index + 1)])].filter(Boolean);
    change(next.slice(0, linkLimit));
    const wrong = next.findIndex((link) => !youtubeId(link));
    if (next.length > linkLimit) launch.fail(t("ws.launch.tooMany", { count: linkLimit }));
    else if (wrong >= 0) refuse(wrong, notAVideo(next[wrong]!));
  }

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (refusal && plan) return launch.openPaywall(refusal.paywall);
    const urls = links.map(addressIn);
    const videos = urls.map((url) => youtubeId(url));
    for (const [index, url] of urls.entries()) {
      if (!url) return refuse(index, t("ws.launch.missing"));
      if (!URL.canParse(url) && !isTwitch(url)) return refuse(index, t("ws.launch.invalid"));
      if (!videos[index]) return refuse(index, notAVideo(url));
      if (videos.indexOf(videos[index]) !== index) return refuse(index, t("ws.launch.duplicate"));
    }
    if (briefLeft(brief) < 0) {
      const field = document.getElementById(`${formId}-brief`);
      field?.closest("details")?.setAttribute("open", "");
      return field?.focus();
    }
    if (asking && !said) skipTrade();
    void launch.launch(urls, clipCount, LIVE.threeStyles ? look : null, {
      into: filing(),
      // Untouched, the brief of the campaign is the one the API knows: it may be newer than this page.
      brief: pasted ?? (campaign ? undefined : ""),
    });
  }

  /** Where the video goes when no campaign is chosen: the one with this very brief, or one to make. */
  function filing(): string | NewCampaign | undefined {
    if (campaign) return undefined;
    if (trade === "agency") return client.trim() ? { name: client.trim() } : undefined;
    if (trade !== "clipper" || !brief.trim()) return undefined;
    return campaigns.find((one) => one.brief?.trim() === brief.trim())?.id ?? campaignOfBrief(brief);
  }

  /** A client whose name is already there is that one, not another with the same name. */
  function nameClient(name: string) {
    setClient(name);
    const same = name.trim().toLocaleLowerCase();
    setPicked(campaigns.find((one) => one.name.toLocaleLowerCase() === same)?.id ?? "");
  }

  const several = links.length > 1;
  const clips = Math.min(clipCount, clipLimit);
  const toChoose = trade === "agency" ? [] : campaigns; // an agency writes the name of its client
  // Somebody who makes videos only has a link to give: the rest comes with it.
  const open = opened && (trade !== "creator" || links.some(Boolean));
  const clientField = trade === "agency" ? (
    <div className="md:max-w-80">
      <label htmlFor={`${formId}-client`} className="mb-1.5 block text-[14px] font-medium">
        {t("ws.trade.agency.client")} <Optional />
      </label>
      <Input
        id={`${formId}-client`}
        list={`${formId}-clients`}
        maxLength={80}
        autoComplete="off"
        value={client}
        placeholder={t("ws.trade.agency.example")}
        aria-describedby={`${formId}-client-help`}
        onChange={(event) => nameClient(event.target.value)}
      />
      <datalist id={`${formId}-clients`}>
        {campaigns.map((option) => (
          <option key={option.id} value={option.name} />
        ))}
      </datalist>
      <p id={`${formId}-client-help`} className="mt-1.5 text-[13px] text-muted-foreground">
        {t("ws.trade.agency.help")}
      </p>
    </div>
  ) : null;
  const campaignField = toChoose.length > 0 ? (
    <div className="min-w-0 max-md:w-full">
      <label htmlFor={`${formId}-campaign`} className="mb-1.5 block text-[14px] font-medium">
        {t("ws.launch.campaign")}
      </label>
      <Select
        id={`${formId}-campaign`}
        value={campaign}
        onChange={(event) => {
          setPicked(event.target.value);
          // What was corrected for one campaign is not the brief of another.
          if (campaign) setWritten(null);
        }}
        className="max-w-64 max-md:max-w-none"
      >
        <option value="">{t("ws.launch.noCampaign")}</option>
        {toChoose.map((option) => (
          <option key={option.id} value={option.id}>
            {option.name}
          </option>
        ))}
      </Select>
    </div>
  ) : null;
  const briefField = (
    <BriefField
      id={`${formId}-brief`}
      value={brief}
      ofCampaign={campaign !== "" || trade === "agency"}
      unfolded={trade === "clipper"}
      onChange={(value) => {
        setWritten({ text: value, campaign, client });
        launch.clear();
      }}
    />
  );
  // Until a first video is sent, what their work asks for comes before the button: the clip they are given must not
  // leave without its brief.
  const first = !compact && !refusal && (trade === "agency" || (trade === "clipper" && campaigns.length === 0));
  return (
    <form onSubmit={handleSubmit} noValidate aria-label={t("ws.launch.name")}>
      {asking ? <TradeQuestion value={said} onChange={setSaid} /> : null}
      {first ? (
        <div key={trade} className="ws-appear mb-5">
          {clientField ?? briefField}
        </div>
      ) : null}
      {/* The button stands at the end of the last link, where the hand already is. */}
      <div className="grid grid-cols-[minmax(0,1fr)] items-end gap-x-2 gap-y-3 md:grid-cols-[minmax(0,1fr)_auto]">
        {links.map((link, index) => {
          const id = `${formId}-link-${index}`;
          return (
            <div key={index} className="md:col-start-1">
              <div className="mb-1.5 flex items-baseline justify-between gap-3">
                <label htmlFor={id} className="text-[14px] font-medium">
                  {several ? t("ws.launch.linkOf", { index: index + 1 }) : t("ws.launch.link")}
                </label>
                {index === 0 && admission.maxVideoMinutes ? (
                  <span id={`${formId}-longest`} className="text-[13px] whitespace-nowrap text-muted-foreground">
                    {t("common.atMost", { length: formatLength(admission.maxVideoMinutes * 60) })}
                  </span>
                ) : null}
              </div>
              <div className="flex items-center gap-1 rounded-full border border-input bg-background pr-1 pl-1.5 transition-colors duration-150 focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/30 has-aria-invalid:border-destructive">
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
                  aria-describedby={`${formId}-error ${formId}-longest ${formId}-hint`}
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
        <Button
          type="submit"
          size="lg"
          variant={quiet && !links.some(Boolean) ? "outline" : "default"}
          inactive={launch.busy}
          className="h-[50px] px-5 max-md:h-12 md:col-start-2"
        >
          {launch.busy
            ? t("ws.launch.busy")
            : refusal
              ? t(refusal.copy === "past_due" ? "ws.notice.past_due.action" : "common.seePlans")
              : several
                ? t("ws.launch.submitVideos", { count: links.length })
                : t("ws.launch.submit", { count: clips })}
        </Button>
      </div>
      {/* Right under the link: further down, a phone's keyboard hides it. */}
      <div id={`${formId}-error`} className="mt-2 empty:hidden">
        {launch.feedback}
      </div>
      {invalid !== null && isTwitch(links[invalid] ?? "") ? <FromTwitch /> : null}
      {links.length < linkLimit && links.at(-1) ? (
        <Button type="button" variant="ghost" size="sm" onClick={() => change([...links, ""])} className="mt-1.5 -ml-2.5">
          <PlusIcon aria-hidden="true" /> {t("ws.launch.add")}
        </Button>
      ) : null}

      {clientField && !first ? <div className="mt-5">{clientField}</div> : null}

      {open ? (
        <div className="mt-5 transition-opacity duration-200 ease-out starting:opacity-0 motion-reduce:transition-none">
          {/* Nor at the bottom of a phone, once they have campaigns. */}
          {trade === "clipper" && !first ? (
            <div className="mb-5 grid gap-4">
              {campaignField}
              {briefField}
            </div>
          ) : null}
          <div className="mb-3 flex flex-wrap gap-x-6 gap-y-4 empty:hidden">
            {LIVE.threeStyles ? <LookChoice name={`${formId}-look`} value={look} onChange={setLook} /> : null}
            {clipLimit > 1 ? (
              <Segmented
                legend={t("ws.launch.clips")}
                name={`${formId}-clips`}
                options={Array.from({ length: clipLimit }, (_, i) => ({ value: i + 1, label: i + 1 }))}
                value={clips}
                onChange={setClipCount}
              />
            ) : null}
            {trade === "clipper" ? null : campaignField}
          </div>
          {trade === "clipper" ? null : briefField}
        </div>
      ) : null}

      <p id={`${formId}-hint`} className="mt-3 text-[13px] leading-relaxed text-pretty text-muted-foreground">
        {refusal ? (
          <span className="font-medium text-foreground">{t(`ws.launch.blocked.${refusal.copy}`)}</span>
        ) : (
          [
            several ? t("ws.launch.inTurn") : null,
            trade === "creator" ? t("ws.trade.creator.help") : null,
            opened && minutes !== null ? t("ws.launch.usual", { minutes }) : null,
            admission.trial ? t("ws.launch.trial", { count: clipLimit }) : null,
            !admission.trial && admission.balance !== null ? t("ws.launch.left", { count: admission.balance }) : null,
            !admission.trial && opened ? t("ws.launch.counted") : null,
          ]
            .filter(Boolean)
            .join(" ")
        )}
      </p>
      {launch.dialog}
    </form>
  );
}

/** Under the refusal of a Twitch link: how the same replay gets to where it can be read. */
function FromTwitch() {
  const { t } = useI18n();
  return (
    <div className="mt-3 text-[14px] leading-relaxed">
      <p>{typeset(t("ws.launch.fromTwitch.lead"))}</p>
      <ol className="mt-1 list-decimal space-y-1 pl-5 marker:text-muted-foreground">
        {TWITCH_TO_YOUTUBE.map(({ step, href }) => (
          <li key={step}>
            <Rich
              text={typeset(t(`ws.launch.fromTwitch.${step}.said`))}
              parts={{
                link: (
                  <a href={href} target="_blank" rel="noreferrer" className="font-medium underline underline-offset-4">
                    {t(`ws.launch.fromTwitch.${step}.link`)}
                  </a>
                ),
              }}
            />
          </li>
        ))}
      </ol>
    </div>
  );
}

function Optional() {
  const { t } = useI18n();
  return <span className="font-normal text-muted-foreground">({t("ws.create.optional")})</span>;
}

/** Under this many characters left, the field says so. */
const BRIEF_NEAR_THE_END = 200;

/**
 * The brief of the campaign the clips are for. Most videos have none: it is one press away,
 * except for somebody who clips for campaigns.
 */
function BriefField({
  id,
  value,
  ofCampaign,
  unfolded,
  onChange,
}: {
  id: string;
  value: string;
  /** The clips go to a campaign of theirs, chosen or imposed. */
  ofCampaign: boolean;
  unfolded: boolean;
  onChange: (value: string) => void;
}) {
  const { t } = useI18n();
  const left = briefLeft(value);
  const field = (
    <>
      {/* Above the field: under it, a phone's keyboard hides it. */}
      <p
        id={`${id}-hint`}
        className={cn("mt-0.5 text-[13px] leading-relaxed", left < 0 ? "text-destructive" : "text-muted-foreground")}
      >
        {left < 0
          ? t("ws.brief.over", { count: -left })
          : left < BRIEF_NEAR_THE_END
            ? t("ws.brief.left", { count: left })
            : t("ws.brief.hint")}
      </p>
      <Textarea
        id={id}
        rows={4}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-label={unfolded ? undefined : t("ws.brief.name")}
        aria-invalid={left < 0 || undefined}
        aria-describedby={`${id}-hint`}
        className="mt-2 max-h-64"
      />
    </>
  );
  if (unfolded) {
    return (
      <div>
        <label htmlFor={id} className="text-[14px] font-medium">
          {t("ws.brief.name")} <Optional />
        </label>
        {field}
      </div>
    );
  }
  return (
    <Disclosure
      label={t(value.trim() ? "ws.brief.joined" : ofCampaign ? "ws.brief.pasteHere" : "ws.brief.paste")}
      onOpen={() => {
        if (!value) document.getElementById(id)?.focus();
      }}
    >
      {field}
    </Disclosure>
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
