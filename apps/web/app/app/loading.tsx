import { Skeleton } from "@/components/workspace/ui/skeleton";
import { getI18n } from "@/lib/i18n/server";

/** Same frame as every page (bar, title, table), so nothing jumps on arrival. */
export default async function AppLoading() {
  const { t } = await getI18n();
  return (
    <div role="status">
      <span className="sr-only">{t("ws.fault.loading")}</span>
      <div className="h-12 border-b border-border bg-surface max-md:h-14" />
      <div className="ws-late mx-auto w-full max-w-[1180px] px-8 pt-6 max-md:px-4">
        <Skeleton className="h-7 w-64 max-w-full" />
        <Skeleton className="mt-2 h-4 w-96 max-w-full" />
        <Skeleton className="mt-6 h-20 w-full" />
        <Skeleton className="mt-10 h-64 w-full" />
      </div>
    </div>
  );
}
