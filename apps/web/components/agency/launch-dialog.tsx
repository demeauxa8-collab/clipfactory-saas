"use client";

import * as React from "react";
import { CheckIcon, ChevronDownIcon, ClipboardPasteIcon, LoaderCircleIcon, PlusIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/workspace/ui/dialog";
import { Input, Textarea } from "@/components/workspace/ui/input";
import { Skeleton } from "@/components/workspace/ui/skeleton";
import { cn } from "@/lib/utils";
import { useAgency } from "./context";
import { campaignLabel, copy } from "./copy";
import { SendPanel } from "./send-panel";
import { useShell } from "./shell";
import type { SourcePreview, Video } from "./types";

const t = copy.launch;
/** From this many clients, typing a name is faster than reading them all. */
const FILTER_FROM = 9;
/** The most the API makes from one video, at the price of one. */
const PER_VIDEO = 3;

export function LaunchDialog({
  context,
  onClose,
  onCloseAutoFocus,
}: {
  context: { campaignId?: string; blocked?: Video } | null;
  onClose: () => void;
  onCloseAutoFocus?: (event: Event) => void;
}) {
  const agency = useAgency();
  const shell = useShell();
  const [other, setOther] = React.useState(false);
  React.useEffect(() => setOther(false), [context]);
  const stuck = context?.blocked;
  const reason = stuck?.reason ?? "private";
  // Only the owner of a private video can open it. Deleted or too long, another link is the way out.
  const blocked = other || reason !== "private" ? undefined : stuck;
  const owner = agency.campaigns.find((campaign) => campaign.id === stuck?.campaignId);

  return (
    <Dialog open={context !== null} onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent closeLabel={copy.nav.close} aria-describedby={undefined} onCloseAutoFocus={onCloseAutoFocus}>
        {blocked && owner ? (
          <>
            <DialogTitle>{t.unblock(owner)}</DialogTitle>
            <p className="mt-1 text-[14px] leading-relaxed text-muted-foreground">{t.ask(owner)}</p>
            <div className="mt-4">
              <SendPanel
                campaign={owner}
                clips={[]}
                tone="unlock"
                autoFocus
                onSent={() => {
                  agency.asked(blocked.id);
                  onClose();
                  shell.say(t.asked(owner));
                }}
              />
            </div>
            <div className="mt-5 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border pt-4 text-[14px]">
              <span className="text-muted-foreground">{t.already}</span>
              <Button
                variant="outline"
                onClick={() => {
                  agency.unblock(blocked.id);
                  onClose();
                  shell.say(t.launched(campaignLabel(owner), blocked.clips));
                }}
              >
                {t.retry}
              </Button>
              <Button variant="ghost" onClick={() => setOther(true)}>
                {t.other}
              </Button>
            </div>
          </>
        ) : (
          <>
            <DialogTitle>{t.title}</DialogTitle>
            {stuck && reason !== "private" ? (
              <p className="mt-1 text-[14px] leading-relaxed text-muted-foreground">{t.replace(reason)}</p>
            ) : null}
            <div className="mt-4">
              <LaunchForm
                campaignId={context?.campaignId ?? stuck?.campaignId}
                onLaunched={(text) => {
                  onClose();
                  shell.say(text);
                }}
              />
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

type Source = { url: string; preview?: SourcePreview };
const linksIn = (text: string) => text.split(/[\s,]+/).filter((part) => /[a-z0-9]\.[a-z]{2,}\/\S/i.test(part));

/**
 * One field. The link becomes the video, the channel gives the client, the last
 * campaign gives the brief: what is left to do is press the button. A channel
 * nobody knows asks one question, alone on the screen, before anything else.
 */
export function LaunchForm({ campaignId, onLaunched }: { campaignId?: string; onLaunched: (text: string) => void }) {
  const agency = useAgency();
  const id = React.useId();
  const [text, setText] = React.useState("");
  const [sources, setSources] = React.useState<Source[]>([]);
  const [adding, setAdding] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [who, setWho] = React.useState<string | "new" | null>(campaignId ?? null);
  const [editing, setEditing] = React.useState<"who" | "brief" | null>(null);
  const [query, setQuery] = React.useState("");
  const [name, setName] = React.useState<string | null>(null);
  const [brief, setBrief] = React.useState<string | null>(null);
  const fieldRef = React.useRef<HTMLInputElement>(null);

  const ready = sources.flatMap((source) => (source.preview ? [source.preview] : []));
  const reading = ready.length < sources.length;
  const known = agency.campaigns.find(
    (campaign) => ready.length > 0 && ready.every((one) => one.channel === campaign.channel),
  );
  const chosen = who ?? known?.id ?? (agency.campaigns.length ? null : "new");
  const campaign = agency.campaigns.find((entry) => entry.id === chosen);
  const asking = ready.length > 0 && (editing === "who" || !chosen);
  const freshName = name ?? ready[0]?.channel ?? "";
  const currentBrief = brief ?? campaign?.brief ?? "";
  const total = Math.max(1, ready.length) * PER_VIDEO;
  const cost = ready.reduce((sum, source) => sum + source.minutes, 0);
  const readyAt = ready.length ? agency.readyAt(cost) : null;

  async function take(value: string) {
    const links = linksIn(value).filter((link) => !sources.some((source) => source.url === link));
    setText(value);
    setError(null);
    if (!links.length) return false;
    setText("");
    setAdding(false);
    setSources((now) => [...now, ...links.map((url) => ({ url }))]);
    await Promise.all(
      links.map(async (url) => {
        const found = await agency.read(url);
        if (typeof found === "string") {
          setSources((now) => now.filter((source) => source.url !== url));
          setError(t.errors[found]);
          setText(url);
          setAdding(true);
          requestAnimationFrame(() => fieldRef.current?.focus());
        } else setSources((now) => now.map((source) => (source.url === url ? { url, preview: found } : source)));
      }),
    );
    return true;
  }

  async function paste() {
    // Refused or empty: the field is ready for the usual gesture.
    const copied = await navigator.clipboard?.readText().catch(() => "");
    if (!copied || !(await take(copied))) {
      if (copied) setError(t.errors.invalid);
      fieldRef.current?.focus();
    }
  }

  /** A paste or a drop brings a whole link; typed by hand, it is whole only on Enter or when the field is left. */
  function change(event: React.ChangeEvent<HTMLInputElement>) {
    const how = (event.nativeEvent as InputEvent).inputType ?? "";
    if (/^insert(FromPaste|FromDrop|ReplacementText)$/.test(how)) return void take(event.target.value);
    setText(event.target.value);
    setError(null);
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    // An Enter key held down a little long must not answer two screens at once.
    if (reading || asking || Date.now() - shownAt.current < 400) return;
    if (typing && linksIn(text).some((link) => !sources.some((source) => source.url === link))) return void take(text);
    if (!ready.length) {
      setError(text.trim() ? t.errors.invalid : t.errors.empty);
      fieldRef.current?.focus();
      return;
    }
    if (chosen === "new" && !freshName.trim()) return setError(t.errors.name);
    if (cost > agency.credits) return setError(t.errors.credits(cost - agency.credits));
    agency.launch({
      campaignId: campaign?.id ?? null,
      client: campaign?.client ?? freshName.trim(),
      brief: currentBrief,
      sources: ready,
    });
    onLaunched(t.launched(campaign ? campaignLabel(campaign) : freshName.trim(), total, readyAt));
  }

  function pick(value: string) {
    setWho(value);
    setEditing(null);
    setBrief(null);
    setError(null);
  }

  const visible = agency.campaigns.filter((entry) =>
    campaignLabel(entry).toLocaleLowerCase("fr").includes(query.trim().toLocaleLowerCase("fr")),
  );
  const typing = !sources.length || adding;

  // The field leaves once the link is read: the keyboard goes on with the question, or with the button.
  const nextRef = React.useRef<HTMLButtonElement>(null);
  const shownAt = React.useRef(0);
  const step = typing || reading ? "link" : asking ? "who" : "go";
  React.useEffect(() => {
    if (step === "link") return;
    shownAt.current = Date.now();
    nextRef.current?.focus({ preventScroll: true });
  }, [step]);

  return (
    <form onSubmit={submit} noValidate>
      {sources.length ? (
        <ul className="space-y-2" aria-live="polite">
          {sources.map((source) => (
            <SourceRow
              key={source.url}
              preview={source.preview}
              onRemove={() => setSources((now) => now.filter((one) => one.url !== source.url))}
            />
          ))}
        </ul>
      ) : null}

      {typing ? (
        <div className={cn(sources.length > 0 && "mt-3")}>
          <label htmlFor={id} className="text-[13px] font-medium">
            {t.link}
          </label>
          <div className="relative mt-1.5">
            <Input
              ref={fieldRef}
              id={id}
              type="url"
              inputMode="url"
              autoFocus
              autoComplete="off"
              value={text}
              placeholder={t.placeholder}
              aria-invalid={error ? true : undefined}
              aria-describedby={`${id}-hint`}
              onChange={change}
              onBlur={() => {
                // Not when the window goes to another app, nor twice for a link already refused.
                if (document.hasFocus() && !error && linksIn(text).length) void take(text);
              }}
              className={cn("h-12 text-[16px] max-md:h-13", !text && "pr-28")}
            />
            {text ? null : (
              <Button
                type="button"
                variant={ready.length ? "outline" : "default"}
                className="absolute inset-y-1 right-1 h-auto max-md:h-auto"
                onClick={() => void paste()}
              >
                <ClipboardPasteIcon aria-hidden="true" />
                {t.paste}
              </Button>
            )}
          </div>
          <p
            id={`${id}-hint`}
            role={error ? "alert" : undefined}
            className={cn("mt-2 text-[13px] leading-relaxed", error ? "text-destructive" : "text-muted-foreground")}
          >
            {error ?? t.hint}
          </p>
        </div>
      ) : asking ? null : (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="mt-2 -ml-2.5 text-muted-foreground"
          onClick={() => setAdding(true)}
        >
          <PlusIcon aria-hidden="true" />
          {t.another}
        </Button>
      )}

      {ready.length ? (
        <div className="mt-4 border-t border-border pt-4">
          {asking ? (
            <fieldset>
              <legend className="text-[17px] font-semibold tracking-[-0.01em]">{t.whoAsk}</legend>
              {agency.campaigns.length >= FILTER_FROM ? (
                <Input
                  type="search"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  aria-label={t.find}
                  placeholder={t.find}
                  className="mt-2"
                />
              ) : null}
              <div className="mt-2 grid max-h-72 grid-cols-2 gap-1.5 overflow-y-auto max-md:grid-cols-1">
                <Choice ref={nextRef} checked={chosen === "new"} onPick={() => pick("new")} fresh>
                  {t.freshOne(freshName)}
                </Choice>
                {visible.map((entry) => (
                  <Choice key={entry.id} checked={chosen === entry.id} onPick={() => pick(entry.id)}>
                    {campaignLabel(entry)}
                    {/* One thinks of the person, the list gives the show: both are there. */}
                    {campaignLabel(entry).includes(entry.contact.first) ? null : (
                      <span className="text-muted-foreground"> · {entry.contact.first}</span>
                    )}
                  </Choice>
                ))}
              </div>
            </fieldset>
          ) : (
            <dl className="space-y-4 text-[14px]">
              <Answer label={t.who}>
                <div className="flex gap-1.5">
                  {chosen === "new" ? (
                    <Input
                      aria-label={t.freshName}
                      value={freshName}
                      onChange={(event) => setName(event.target.value)}
                    />
                  ) : null}
                  {agency.campaigns.length ? (
                    <Button
                      type="button"
                      variant="outline"
                      aria-label={campaign ? `${t.who} ${campaignLabel(campaign)}. ${t.changeWho}` : t.changeWho}
                      title={t.changeWho}
                      className={cn(
                        "h-9 max-md:h-11",
                        campaign ? "min-w-0 flex-1 justify-between" : "w-9 px-0 max-md:w-11 max-md:px-0",
                      )}
                      onClick={() => setEditing("who")}
                    >
                      {campaign ? <span className="truncate">{campaignLabel(campaign)}</span> : null}
                      <ChevronDownIcon aria-hidden="true" className="text-muted-foreground" />
                    </Button>
                  ) : null}
                </div>
                {known && !who ? <p className="mt-1 text-[13px] text-muted-foreground">{t.known}</p> : null}
              </Answer>
              <Answer label={t.brief}>
                {editing === "brief" ? (
                  <Textarea
                    autoFocus
                    aria-label={t.briefField}
                    value={currentBrief}
                    placeholder={t.briefPlaceholder}
                    onFocus={(event) =>
                      event.target.setSelectionRange(event.target.value.length, event.target.value.length)
                    }
                    onChange={(event) => setBrief(event.target.value)}
                  />
                ) : (
                  <p className="leading-relaxed">
                    {currentBrief || t.briefNew}{" "}
                    <Button
                      type="button"
                      variant="link"
                      size="sm"
                      className="relative h-auto align-baseline text-[14px] after:absolute after:-inset-x-2 after:-inset-y-3 max-md:h-auto"
                      onClick={() => setEditing("brief")}
                      aria-label={currentBrief ? t.editBrief : t.addBrief}
                    >
                      {currentBrief ? t.edit : t.add}
                    </Button>
                  </p>
                )}
              </Answer>
              <Answer label={t.clips}>
                <p className="leading-relaxed">{t.choice}</p>
              </Answer>
            </dl>
          )}
        </div>
      ) : null}

      {ready.length && !asking ? (
        <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2">
          <Button ref={nextRef} type="submit" size="lg" className="max-md:w-full">
            {t.submit(total)}
          </Button>
          <p className="min-w-0 flex-1 text-[13px] leading-snug text-muted-foreground max-md:order-first max-md:basis-full">
            {t.cost(cost, agency.credits - cost)}
            {readyAt ? <span className="block">{t.ready(readyAt)}</span> : null}
          </p>
          {error && !typing ? (
            <p role="alert" className="w-full text-[13px] text-destructive">
              {error}
            </p>
          ) : null}
        </div>
      ) : null}
    </form>
  );
}

function SourceRow({ preview, onRemove }: { preview?: SourcePreview; onRemove: () => void }) {
  const picture = "aspect-video w-28 shrink-0 rounded-sm max-md:w-20";
  if (!preview)
    return (
      <li className="flex items-center gap-3">
        <span className={cn(picture, "flex items-center justify-center bg-muted text-muted-foreground")}>
          <LoaderCircleIcon aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none" />
        </span>
        <span className="sr-only">{t.reading}</span>
        <div className="ws-late flex-1 space-y-2">
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-3 w-2/5" />
        </div>
      </li>
    );
  return (
    <li className="flex items-center gap-3">
      <img
        src={preview.poster}
        width={112}
        height={63}
        alt=""
        className={cn(picture, "object-cover ring-1 ring-foreground/10")}
      />
      <div className="min-w-0 flex-1">
        <p className="line-clamp-2 text-[14px] leading-snug font-medium max-md:line-clamp-3">{preview.title}</p>
        <p className="mt-0.5 text-[13px] text-muted-foreground">
          {preview.channel} · {t.minutes(preview.minutes)}
        </p>
      </div>
      <Button
        type="button"
        variant="link"
        size="sm"
        className="h-auto max-md:h-11"
        aria-label={t.remove(preview.title)}
        onClick={onRemove}
      >
        {t.drop}
      </Button>
    </li>
  );
}

/** One answer already filled in: what it is about, and the thing itself to change it. */
function Answer({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[4.75rem_1fr] items-baseline gap-x-3 gap-y-1 max-md:grid-cols-1">
      <dt className="text-[13px] leading-snug text-muted-foreground">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  );
}

/** Pressing a name answers the question: nothing to confirm after it. */
function Choice({
  ref,
  checked,
  onPick,
  fresh = false,
  children,
}: {
  ref?: React.Ref<HTMLButtonElement>;
  checked: boolean;
  onPick: () => void;
  /** Not one of the clients of the list: it gets a line of its own. */
  fresh?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      ref={ref}
      type="button"
      aria-pressed={checked}
      onClick={onPick}
      className={cn(
        "flex min-h-10 items-center gap-2 rounded-md border border-border px-3 py-1.5 text-left text-[14px] leading-snug outline-none transition-colors duration-150 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset aria-pressed:border-foreground max-md:min-h-11",
        fresh && "col-span-full",
      )}
    >
      {fresh ? <PlusIcon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" /> : null}
      <span className="line-clamp-2 min-w-0 flex-1">{children}</span>
      {checked ? <CheckIcon aria-hidden="true" className="size-4 shrink-0" /> : null}
    </button>
  );
}
