import { ButtonLink } from "@/components/workspace/parts";
import type { Translator } from "@/lib/i18n/translate";

/** The way to what came before and after, when one page does not hold it all. */
export function Pages({
  label,
  href,
  page,
  perPage,
  total,
  t,
}: {
  /** What is being paged. */
  label: string;
  href: (page: number) => string;
  page: number;
  perPage: number;
  total: number;
  t: Translator;
}) {
  if (total <= perPage && page === 1) return null;
  return (
    <nav aria-label={label} className="mt-4 flex justify-between gap-2">
      {page > 1 ? (
        <ButtonLink href={href(page - 1)} variant="outline">
          {t("ws.home.newer")}
        </ButtonLink>
      ) : null}
      {page * perPage < total ? (
        <ButtonLink href={href(page + 1)} variant="outline" className="ml-auto">
          {t("ws.home.older")}
        </ButtonLink>
      ) : null}
    </nav>
  );
}

/** The page asked for in the address, whatever was typed there. */
export function pageNumber(value: string | undefined): number {
  return Math.max(1, Math.trunc(Number(value)) || 1);
}
