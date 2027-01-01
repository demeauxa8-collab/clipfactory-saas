"use client";

import * as React from "react";
import { Problem } from "@/components/workspace/problem";
import { ActButton } from "@/components/workspace/prospects/act-button";
import { introduce, type ActOnProspect } from "@/components/workspace/prospects/use-prospect";
import { Button } from "@/components/workspace/ui/button";
import { Textarea } from "@/components/workspace/ui/input";
import { Select } from "@/components/workspace/ui/select";
import { useI18n } from "@/lib/i18n/client";
import {
  afterYes,
  NETWORKS,
  type Letter,
  type Network,
  type Prospect,
  type Sender,
} from "@/lib/workspace/prospects";

/** What came of the message. Each answer brings the next one, or ends there. */
export function TheirAnswer({
  prospect,
  last,
  versions,
  sender,
  act,
}: {
  prospect: Prospect;
  /** The last message that left. */
  last: Letter;
  versions: number;
  sender: Sender;
  act: ActOnProspect;
}) {
  const { t } = useI18n();
  // They already said yes: what is left to do is to go on with them.
  const [said, setSaid] = React.useState<string | null>(prospect.state === "yes" ? "" : null);
  const next = afterYes(last, versions);

  function yes() {
    // They have seen the clip: what comes next is written from their own words.
    if (next === "reply") return setSaid(t("ws.prospects.answer.yesSaid"));
    void act.run(
      "yes",
      () => act.change({ state: "yes" }),
      () => act.write({ kind: next, network: last.network }),
    );
  }

  return (
    <section aria-labelledby="their-answer" className="mt-6">
      <h2 id="their-answer" className="text-[15px] font-semibold">
        {t(said === null ? "ws.prospects.answer.title" : "ws.prospects.answer.paste")}
      </h2>
      {said === null ? (
        <div className="mt-3 grid grid-cols-3 gap-2">
          <ActButton act={act} name="yes" variant="outline" size="lg" className="px-2" onClick={yes}>
            {t("ws.prospects.answer.yes")}
          </ActButton>
          <Button variant="outline" size="lg" className="px-2" onClick={() => setSaid("")}>
            {t("ws.prospects.answer.other")}
          </Button>
          <ActButton
            act={act}
            name="no"
            variant="outline"
            size="lg"
            className="px-2"
            onClick={() => void act.run("no", () => act.change({ state: "no" }))}
          >
            {t("ws.prospects.answer.no")}
          </ActButton>
        </div>
      ) : (
        <GoOn
          start={said}
          sender={sender}
          act={act}
          onWrite={(answer) => act.write({ kind: "reply", network: last.network, answer })}
          onClose={prospect.state === "yes" ? undefined : () => setSaid(null)}
        />
      )}
      {act.error ? <Problem error={act.error} className="mt-2" /> : null}
    </section>
  );
}

/** Their words, pasted: the next message answers them. What the account offers is asked once. */
function GoOn({
  start,
  sender,
  act,
  onWrite,
  onClose,
}: {
  start: string;
  sender: Sender;
  act: ActOnProspect;
  onWrite: (answer: string) => Promise<unknown>;
  onClose?: () => void;
}) {
  const { t } = useI18n();
  const id = React.useId();
  const [answer, setAnswer] = React.useState(start);
  const [offers, setOffers] = React.useState("");
  const [missing, setMissing] = React.useState(false);
  const field = React.useRef<HTMLTextAreaElement>(null);
  React.useEffect(() => {
    // Opened by a press, not by the page: the cursor goes where one pastes.
    if (onClose) field.current?.focus();
  }, []);

  return (
    <form
      noValidate
      className="mt-2 space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        const words = answer.trim();
        setMissing(!words);
        if (!words) return field.current?.focus();
        void act.run(
          "reply",
          async () => {
            if (offers.trim()) await introduce({ ...sender, offers: offers.trim() });
          },
          () => onWrite(words),
        );
      }}
    >
      <div>
        <Textarea
          ref={field}
          id={id}
          maxLength={800}
          value={answer}
          aria-labelledby="their-answer"
          aria-invalid={missing || undefined}
          aria-describedby={`${id}-help`}
          placeholder={t("ws.prospects.answer.example")}
          onChange={(event) => {
            setAnswer(event.target.value);
            setMissing(false);
          }}
        />
        <p id={`${id}-help`} role={missing ? "alert" : undefined} className="mt-1.5 text-[13px] text-muted-foreground">
          {missing ? (
            <span className="text-destructive">{t("ws.prospects.answer.missing")}</span>
          ) : (
            t("ws.prospects.answer.help")
          )}
        </p>
      </div>
      {sender.offers ? null : (
        <div>
          <label htmlFor={`${id}-offers`} className="block text-[14px] font-medium">
            {t("ws.prospects.ask.offers")}
          </label>
          <p id={`${id}-offers-help`} className="mt-0.5 mb-1.5 text-[13px] text-muted-foreground">
            {t("ws.prospects.answer.offersHelp")}
          </p>
          <Textarea
            id={`${id}-offers`}
            maxLength={400}
            value={offers}
            aria-describedby={`${id}-offers-help`}
            placeholder={t("ws.prospects.ask.offersExample")}
            onChange={(event) => setOffers(event.target.value)}
          />
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <ActButton act={act} name="reply" type="submit" size="lg">
          {t("ws.prospects.answer.write")}
        </ActButton>
        {onClose ? (
          <Button type="button" variant="ghost" size="lg" onClick={onClose}>
            {t("ws.edit.cancel")}
          </Button>
        ) : null}
      </div>
    </form>
  );
}

/** Where a stranger can write once, a second try goes by another road. */
export function WriteElsewhere({ prospect, act }: { prospect: Prospect; act: ActOnProspect }) {
  const { t } = useI18n();
  const id = React.useId();
  const others = NETWORKS.filter((network) => network !== prospect.network);
  const [network, setNetwork] = React.useState<Network>("email");
  return (
    <form
      className="mt-2"
      onSubmit={(event) => {
        event.preventDefault();
        void act.run(
          "elsewhere",
          () => act.change({ network }),
          () => act.write({ kind: "first", network }),
        );
      }}
    >
      <label htmlFor={id} className="block text-[14px] font-medium">
        {t("ws.prospects.ask.network")}
      </label>
      <div className="mt-1.5 flex gap-2">
        <Select
          id={id}
          value={network}
          onChange={(event) => setNetwork(event.target.value as Network)}
          className="min-w-0 flex-1"
        >
          {others.map((one) => (
            <option key={one} value={one}>
              {t(`ws.prospects.networks.${one}`)}
            </option>
          ))}
        </Select>
        <ActButton act={act} name="elsewhere" type="submit" className="h-9 max-md:h-11">
          {t("ws.prospects.ask.submit")}
        </ActButton>
      </div>
    </form>
  );
}
