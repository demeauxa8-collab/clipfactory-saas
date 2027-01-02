import { SamplePhone, SamplePiece } from "@/components/workspace/prospects/sample-phone";
import { ProspectForm } from "@/components/workspace/prospects/prospect-form";
import { Page } from "@/components/workspace/page";
import type { Translator } from "@/lib/i18n/translate";
import { cn } from "@/lib/utils";
import type { PaywallPlan } from "@/components/product/paywall-dialog";
import type { Admission } from "@/lib/workspace/admission";

const STEPS = ["clip", "letter", "send"] as const;

/**
 * Nobody in the list yet: the two links are the page, beside what they become. Where there is no
 * room beside, each step shows the piece it makes.
 */
export function FirstProspect({
  admission,
  plan,
  t,
}: {
  admission: Admission;
  plan: PaywallPlan | null;
  t: Translator;
}) {
  return (
    <Page aside={<SamplePhone />} besideOnly>
      <div className="mx-auto max-w-[640px] pt-6 max-md:pt-2">
        <h1 className="text-[32px] leading-[1.1] font-semibold tracking-[-0.025em] text-balance max-md:text-[28px]">
          {t("ws.prospects.first.title")}
        </h1>
        <p className="mt-3 max-w-[60ch] text-[16px] leading-relaxed text-pretty text-muted-foreground">
          {t("ws.prospects.first.lead")}
        </p>
        <div className="mt-6 rounded-xl border border-border bg-surface p-5 max-md:p-4">
          <ProspectForm admission={admission} plan={plan} />
        </div>
        <div className="mt-10 flex items-baseline justify-between gap-4 @max-[959px]:mt-8">
          <h2 className="text-[15px] font-semibold">{t("ws.home.first.next")}</h2>
          <p className="text-[13px] text-muted-foreground @min-[960px]:hidden">{t("ws.prospects.first.sample.short")}</p>
        </div>
        <ol className="mt-3 grid gap-6 @min-[960px]:grid-cols-3 @max-[959px]:gap-5">
          {STEPS.map((step) => (
            <li
              key={step}
              className={cn(
                "border-t border-border pt-3",
                step === "clip" && "@max-[959px]:flex @max-[959px]:items-start @max-[959px]:justify-between @max-[959px]:gap-6",
              )}
            >
              <div>
                <p className="text-[14px] leading-snug font-medium">{t(`ws.prospects.first.steps.${step}.title`)}</p>
                <p className="mt-1 text-[14px] leading-relaxed text-pretty text-muted-foreground">
                  {t(`ws.prospects.first.steps.${step}.body`)}
                </p>
              </div>
              <div aria-hidden="true" className={cn("@min-[960px]:hidden", step !== "clip" && "mt-3")}>
                <SamplePiece of={step} />
              </div>
            </li>
          ))}
        </ol>
      </div>
    </Page>
  );
}
