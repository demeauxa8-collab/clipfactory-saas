"use client";

import * as React from "react";
import { UserRoundIcon } from "lucide-react";
import { useRefresh } from "@/components/workspace/refresh";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/workspace/ui/dialog";
import { RadioMark } from "@/components/workspace/ui/radio-mark";
import { apiFetch } from "@/lib/api";
import { useI18n } from "@/lib/i18n/client";
import { TRADES, type Trade } from "@/lib/workspace/trade";
import { cn } from "@/lib/utils";

const save = (trade: Trade | "unsaid") =>
  apiFetch("/me/trade", { method: "PUT", json: { trade }, keepalive: true });

/** « Tu es plutôt… »: three answers, one tap. Native radios: arrows move and choose. */
function TradeChoice({
  value,
  onChange,
  legendHidden = false,
}: {
  value: Trade | null;
  onChange: (trade: Trade) => void;
  legendHidden?: boolean;
}) {
  const { t } = useI18n();
  const name = React.useId();
  return (
    <fieldset className="@container min-w-0">
      <legend className={legendHidden ? "sr-only" : "mb-2 text-[14px] font-medium"}>{t("ws.trade.question")}</legend>
      <div className="grid gap-2 @min-[600px]:grid-cols-3">
        {TRADES.map((trade) => (
          <label
            key={trade}
            className="flex min-h-11 cursor-pointer items-center gap-2.5 rounded-md border border-input px-3 py-2 text-[14px] leading-snug transition-colors duration-150 hover:bg-muted has-checked:border-primary has-checked:bg-primary-soft has-focus-visible:ring-2 has-focus-visible:ring-ring"
          >
            <input
              type="radio"
              name={name}
              value={trade}
              checked={value === trade}
              onChange={() => onChange(trade)}
              className="sr-only"
            />
            <RadioMark checked={value === trade} />
            {t(`ws.trade.${trade}.answer`)}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** Sending a video without an answer skips the question for good: it can still be given from the menu. */
export const skipTrade = () => void save("unsaid").catch(() => undefined);

/** Until a first video is sent, above the field. Seeing it is no answer: the first visit opens on another question, and
 *  whoever leaves there has not read this one. */
export function TradeQuestion({ value, onChange }: { value: Trade | null; onChange: (trade: Trade) => void }) {
  return (
    <div className="mb-5">
      <TradeChoice
        value={value}
        onChange={(trade) => {
          onChange(trade);
          void save(trade).catch(() => undefined);
        }}
      />
    </div>
  );
}

/** The same choice, from the account corner of the menu. */
export function TradeMenu({ said, className }: { said: Trade | null; className: string }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const [trade, setTrade] = React.useState(said);
  const [failed, setFailed] = React.useState(false);

  async function choose(next: Trade) {
    setTrade(next);
    setFailed(false);
    try {
      await save(next);
      refresh();
    } catch {
      setTrade(said);
      setFailed(true);
    }
  }

  return (
    <Dialog onOpenChange={() => setFailed(false)}>
      <DialogTrigger className={className}>
        <UserRoundIcon aria-hidden="true" className="size-4 text-muted-foreground" />
        <span>{t("ws.trade.menu")}</span>
        <span className="ml-auto text-[12px] whitespace-nowrap text-muted-foreground">
          {trade ? t(`ws.trade.${trade}.name`) : t("ws.trade.unsaid")}
        </span>
      </DialogTrigger>
      <DialogContent closeLabel={t("common.close")}>
        <DialogTitle>{t("ws.trade.question")}</DialogTitle>
        <DialogDescription className="mt-1 mb-4">{t("ws.trade.menuLead")}</DialogDescription>
        <TradeChoice value={trade} onChange={(next) => void choose(next)} legendHidden />
        <p role="status" className={cn("text-[13px] text-destructive", failed && "mt-4")}>
          {failed ? t("ws.trade.saveFailed") : null}
        </p>
      </DialogContent>
    </Dialog>
  );
}
