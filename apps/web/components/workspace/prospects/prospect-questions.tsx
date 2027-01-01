"use client";

import * as React from "react";
import { Field } from "@/components/workspace/field";
import { Disclosure } from "@/components/workspace/parts";
import { Problem } from "@/components/workspace/problem";
import { ActButton } from "@/components/workspace/prospects/act-button";
import { introduce, type ActOnProspect } from "@/components/workspace/prospects/use-prospect";
import { Button } from "@/components/workspace/ui/button";
import { Input, Textarea } from "@/components/workspace/ui/input";
import { Segmented } from "@/components/workspace/ui/segmented";
import { Select } from "@/components/workspace/ui/select";
import { useI18n } from "@/lib/i18n/client";
import { NETWORKS, type Letter, type Network, type Prospect, type Sender } from "@/lib/workspace/prospects";

/**
 * What only the account can say: who this is, how they are spoken to, who writes. The rest comes
 * from the video. Asked once, then corrected from the same place.
 */
export function ProspectQuestions({
  prospect,
  sender,
  channel,
  draft,
  act,
  onDone,
}: {
  prospect: Prospect;
  /** Null until the account has said who it is: then it is asked here. */
  sender: Sender | null;
  /** The name of the channel the video is on: often theirs. */
  channel: string | null;
  /** The message to write again with what is corrected. */
  draft: Letter | null;
  act: ActOnProspect;
  onDone?: () => void;
}) {
  const { t } = useI18n();
  const id = React.useId();
  const first = draft === null && prospect.sent_count === 0;
  const [name, setName] = React.useState(prospect.name);
  const [close, setClose] = React.useState(prospect.close);
  const [alone, setAlone] = React.useState(prospect.alone);
  const [network, setNetwork] = React.useState<Network>(prospect.network);
  const [missing, setMissing] = React.useState<"name" | "sender" | null>(null);
  const form = React.useRef<HTMLFormElement>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const data = new FormData(form.current!);
    const said = (field: string) => String(data.get(field) ?? "").trim();
    const wrong = !name.trim() ? "name" : !said("sender") ? "sender" : null;
    setMissing(wrong);
    if (wrong) return document.getElementById(`${id}-${wrong}`)?.focus();
    const done = await act.run(
      "questions",
      () => introduce({ name: said("sender"), does: said("does"), offers: said("offers") }),
      () => act.change({ name: name.trim(), close, alone, network, true_thing: said("true") }),
      async () => {
        if (draft) await act.write({ kind: draft.kind, network, answer: draft.answer });
        else if (first) await act.write({ kind: "first", network });
      },
    );
    if (done) onDone?.();
  }

  // Who writes is asked the first time, then kept out of the way. What they offer waits for an answer.
  const you = (
    <>
      <Field
        id={`${id}-sender`}
        label={t("ws.prospects.ask.sender")}
        error={missing === "sender" ? t("ws.prospects.ask.senderMissing") : undefined}
      >
        <Input
          id={`${id}-sender`}
          name="sender"
          maxLength={60}
          autoComplete="given-name"
          defaultValue={sender?.name}
          aria-invalid={missing === "sender" || undefined}
          aria-describedby={missing === "sender" ? `${id}-sender-error` : undefined}
          onChange={() => setMissing(null)}
        />
      </Field>
      <Field id={`${id}-does`} optional label={t("ws.prospects.ask.does")}>
        <Input
          id={`${id}-does`}
          name="does"
          maxLength={200}
          autoComplete="off"
          defaultValue={sender?.does}
          placeholder={t("ws.prospects.ask.doesExample")}
        />
      </Field>
      {sender ? (
        <Field id={`${id}-offers`} optional label={t("ws.prospects.ask.offers")} help={t("ws.prospects.ask.offersHelp")}>
          <Textarea
            id={`${id}-offers`}
            name="offers"
            maxLength={400}
            defaultValue={sender.offers}
            aria-describedby={`${id}-offers-help`}
            placeholder={t("ws.prospects.ask.offersExample")}
          />
        </Field>
      ) : null}
    </>
  );

  return (
    <form ref={form} onSubmit={(event) => void submit(event)} noValidate className="space-y-5">
      <Field id={`${id}-name`} label={t("ws.prospects.ask.name")} error={missing === "name" ? t("ws.prospects.ask.nameMissing") : undefined}>
        <Input
          id={`${id}-name`}
          value={name}
          maxLength={60}
          autoComplete="off"
          aria-invalid={missing === "name" || undefined}
          aria-describedby={missing === "name" ? `${id}-name-error` : undefined}
          onChange={(event) => {
            setName(event.target.value);
            setMissing(null);
          }}
        />
        {channel && !name ? (
          <Button type="button" variant="link" size="sm" onClick={() => setName(channel.slice(0, 60))} className="mt-1 h-auto max-w-full">
            <span className="truncate">{t("ws.prospects.ask.nameTake", { channel })}</span>
          </Button>
        ) : null}
      </Field>
      <Segmented
        legend={t("ws.prospects.ask.close")}
        name={`${id}-close`}
        options={[
          { value: 1, label: t("ws.prospects.ask.tu") },
          { value: 0, label: t("ws.prospects.ask.vous") },
        ]}
        value={Number(close)}
        onChange={(value) => setClose(value === 1)}
      />
      <Segmented
        legend={t("ws.prospects.ask.speaks")}
        name={`${id}-alone`}
        options={[
          { value: 1, label: t("ws.prospects.ask.alone") },
          { value: 0, label: t("ws.prospects.ask.several") },
        ]}
        value={Number(alone)}
        onChange={(value) => setAlone(value === 1)}
      />
      <Field id={`${id}-network`} label={t("ws.prospects.ask.network")}>
        <Select id={`${id}-network`} value={network} onChange={(event) => setNetwork(event.target.value as Network)}>
          {NETWORKS.map((one) => (
            <option key={one} value={one}>
              {t(`ws.prospects.networks.${one}`)}
            </option>
          ))}
        </Select>
      </Field>
      <Field id={`${id}-true`} optional label={t("ws.prospects.ask.trueThing")} help={t("ws.prospects.ask.trueHelp")}>
        <Textarea
          id={`${id}-true`}
          name="true"
          maxLength={200}
          defaultValue={prospect.true_thing}
          aria-describedby={`${id}-true-help`}
          placeholder={t("ws.prospects.ask.trueExample")}
        />
      </Field>

      {sender ? (
        <Disclosure label={t("ws.prospects.ask.signed", { name: sender.name })}>
          <div className="space-y-5 pt-3 pb-1">{you}</div>
        </Disclosure>
      ) : (
        <fieldset className="space-y-5 border-t border-border pt-5">
          <legend className="sr-only">{t("ws.prospects.ask.you")}</legend>
          <p aria-hidden="true" className="flex flex-wrap items-baseline gap-x-2 text-[15px] font-semibold">
            {t("ws.prospects.ask.you")}
            <span className="text-[13px] font-normal text-muted-foreground">{t("ws.prospects.ask.once")}</span>
          </p>
          {you}
        </fieldset>
      )}

      {act.error ? <Problem error={act.error} /> : null}
      <ActButton act={act} name="questions" type="submit" size="lg" className="w-full">
        {t(first ? "ws.prospects.ask.submit" : draft ? "ws.prospects.ask.rewrite" : "ws.edit.save")}
      </ActButton>
    </form>
  );
}
