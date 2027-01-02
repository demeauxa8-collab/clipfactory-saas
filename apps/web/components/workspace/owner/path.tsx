import { Behind } from "@/components/workspace/owner/behind";
import { FirstLines } from "@/components/workspace/owner/first-lines";
import { PersonLine } from "@/components/workspace/owner/people";
import { Section } from "@/components/workspace/parts";
import type { Locale } from "@/lib/i18n/config";
import type { Translator } from "@/lib/i18n/translate";
import { cn } from "@/lib/utils";
import { barOf, worstStop, type OwnerPerson, type PathStep, type Shown } from "@/lib/workspace/owner";

/** From the sign-up to the subscription. The pale end of a bar is who went no further: one press opens them there. */
export function OwnerPath({
  path,
  shown,
  among,
  locale,
  t,
}: {
  path: PathStep[];
  shown: Shown | null;
  among: OwnerPerson[] | null;
  locale: Locale;
  t: Translator;
}) {
  const all = path[0]!.people;
  const worst = worstStop(path);
  return (
    <Section id="path" title={t("ws.admin.path.title")}>
      {worst ? (
        <p className="-mt-1 mb-5 max-w-[60ch] text-[15px] leading-relaxed">
          {t(`ws.admin.path.worst.${worst.step}`, { count: worst.stopped, total: all })}
        </p>
      ) : null}
      <ol className="@container space-y-1">
        {path.map((step) => {
          const { on, here } = barOf(step, all);
          const open = shown === step.step;
          return (
            <li key={step.step}>
              <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 py-2 @min-[620px]:h-12 @min-[620px]:grid-cols-[13.5rem_minmax(0,1fr)_8.5rem] @min-[620px]:py-0">
                <p className="flex items-baseline gap-2.5 text-[15px]">
                  <span className="min-w-7 text-[20px] font-semibold tracking-[-0.02em] tabular-nums">{step.people}</span>
                  {t(`ws.admin.path.steps.${step.step}`)}
                </p>
                <span
                  aria-hidden="true"
                  className="flex h-3 overflow-hidden rounded-full bg-track @max-[619px]:order-last @max-[619px]:col-span-2 @min-[620px]:h-6 @min-[620px]:rounded-sm"
                >
                  <span className="bg-primary" style={{ width: `${on}%` }} />
                  <span className="bg-primary/30" style={{ width: `${here}%` }} />
                </span>
                {step.stopped > 0 ? (
                  <Behind
                    name={step.step}
                    open={open}
                    className={cn(
                      "relative inline-flex h-8 items-center gap-1 justify-self-end rounded-full px-3 text-[13px] font-medium whitespace-nowrap outline-none transition-colors duration-150 after:absolute after:inset-x-0 after:-inset-y-1.5 focus-visible:ring-2 focus-visible:ring-ring @max-[619px]:-mr-1 @min-[620px]:justify-self-start",
                      step.step === worst?.step
                        ? "bg-wait-soft text-wait"
                        : open
                          ? "bg-muted text-foreground"
                          : "text-muted-foreground hover:bg-muted hover:text-foreground",
                    )}
                  >
                    {t("ws.admin.path.here", { count: step.stopped })}
                  </Behind>
                ) : (
                  <span />
                )}
              </div>
              {open && among ? (
                <div className="ws-appear pt-2 pb-6">
                  <FirstLines
                    first={4}
                    more={(left) => t("ws.admin.more", { count: left })}
                    lines={among.map((person) => (
                      <PersonLine key={person.id} person={person} at locale={locale} t={t} />
                    ))}
                  />
                </div>
              ) : null}
            </li>
          );
        })}
      </ol>
      <p className="mt-3 max-w-[68ch] text-[13px] leading-relaxed text-muted-foreground">{t("ws.admin.path.note")}</p>
    </Section>
  );
}
