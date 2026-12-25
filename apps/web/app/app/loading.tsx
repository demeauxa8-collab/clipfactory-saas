import { Skeleton } from "@/components/workspace/ui/skeleton";
import { getI18n } from "@/lib/i18n/server";

/** The frame of a list of videos (bar, title, a still beside its clips), so nothing jumps on arrival. */
export default async function AppLoading() {
  const { t } = await getI18n();
  return (
    <div role="status">
      <span className="sr-only">{t("ws.fault.loading")}</span>
      <div className="h-12 border-b border-border bg-surface max-md:h-14" />
      <div className="ws-late mx-auto w-full max-w-[1180px] px-8 pt-8 max-md:px-4 max-md:pt-6">
        <Skeleton className="h-7 w-48" />
        <div className="mt-6 divide-y divide-border border-t border-border">
          {[0, 1, 2].map((row) => (
            <div key={row} className="flex gap-5 py-6 max-md:gap-3 max-md:py-5">
              <Skeleton className="aspect-video w-44 shrink-0 self-start max-md:w-24" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-5 w-3/5" />
                <Skeleton className="h-4 w-2/5" />
              </div>
              <div className="flex gap-2.5 max-md:hidden">
                {[0, 1, 2].map((clip) => (
                  <Skeleton key={clip} className="aspect-[9/16] w-[108px]" />
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
