import { Behind } from "@/components/workspace/owner/behind";
import { letterOn, WriteTo } from "@/components/workspace/owner/people";
import type { Locale } from "@/lib/i18n/config";
import { formatEuros } from "@/lib/i18n/format";
import type { Translator } from "@/lib/i18n/translate";
import { SITE } from "@/lib/site";
import { cn } from "@/lib/utils";
import type { OwnerPerson, OwnerSpace, PathStep, Shown } from "@/lib/workspace/owner";

/** What the suppliers of the models bill: dollars, estimated video by video. */
export const dollars = (cents: number, locale: Locale) =>
  new Intl.NumberFormat(locale, { style: "currency", currency: "USD", currencyDisplay: "narrowSymbol" }).format(cents / 100);

/** A payment to catch up, somebody about to leave, somebody who wants in. */
const INKS = { unpaid: "text-destructive", ending: "text-wait", wanting: "text-primary" } as const;

/** What comes in, what goes out. `apart`: in the page itself, when there is no room beside it. */
export function OwnerMoney({
  money,
  path,
  shown,
  among,
  id,
  locale,
  t,
  apart = false,
}: {
  money: OwnerSpace["money"];
  path: PathStep[];
  shown: Shown | null;
  among: OwnerPerson[] | null;
  id: string;
  locale: Locale;
  t: Translator;
  apart?: boolean;
}) {
  const paying = path.at(-1)!.people;
  return (
    <section aria-labelledby={id} className={cn(apart && "mt-10")}>
      <h2 id={id} className="text-[17px] font-semibold tracking-[-0.01em]">
        {t("ws.admin.money.title")}
      </h2>
      <p className="mt-3 flex items-baseline gap-2">
        <span className="text-[40px] leading-none font-semibold tracking-[-0.03em] tabular-nums">
          {formatEuros(money.monthly_cents, locale)}
        </span>
        <span className="text-[14px] text-muted-foreground">{t("ws.admin.money.month")}</span>
      </p>
      <div className="mt-3 space-y-1 text-[14px] leading-relaxed">
        <p>{SITE.paymentsOpen || paying > 0 ? t("ws.admin.money.paying", { count: paying }) : t("ws.admin.money.closed")}</p>
        {(["unpaid", "ending", "wanting"] as const).map((owed) =>
          money[owed] > 0 ? (
            <div key={owed}>
              <Behind
                name={owed}
                open={shown === owed}
                className={cn(
                  "relative -mx-1 inline-flex items-center gap-1 rounded-sm px-1 font-medium outline-none after:absolute after:inset-x-0 after:-inset-y-0.5 hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring max-md:h-11",
                  INKS[owed],
                )}
              >
                {t(`ws.admin.money.${owed}`, { count: money[owed] })}
              </Behind>
              {shown === owed && among ? (
                <ul className="ws-appear mt-1 mb-3 divide-y divide-border border-y border-border">
                  {among.map((person) => (
                    <li key={person.id} className="flex items-center justify-between gap-3 py-1">
                      <span className="min-w-0 truncate">{person.email}</span>
                      <WriteTo email={person.email} letter={letterOn(owed, t)} t={t} quiet signOnly />
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null,
        )}
      </div>
      <h3 className="mt-7 text-[14px] font-semibold">{t("ws.admin.money.thisMonth")}</h3>
      <dl className="mt-2 divide-y divide-border border-y border-border text-[14px]">
        <div className="flex items-baseline justify-between gap-4 py-3">
          <dt>{t("ws.admin.money.clips")}</dt>
          <dd className="text-right">
            <span className="font-semibold tabular-nums">{money.clips}</span>
            <span className="block text-[13px] text-muted-foreground">{t("ws.admin.money.before", { count: money.clips_before })}</span>
          </dd>
        </div>
        <div className="flex items-baseline justify-between gap-4 py-3">
          <dt>
            {t("ws.admin.money.ai")}
            <span className="block text-[13px] text-muted-foreground">{t("ws.admin.money.aiHelp")}</span>
          </dt>
          <dd className="font-semibold whitespace-nowrap">{dollars(money.ai_cents, locale)}</dd>
        </div>
      </dl>
    </section>
  );
}
