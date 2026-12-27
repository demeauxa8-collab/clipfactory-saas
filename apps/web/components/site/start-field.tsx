import { getLandingJson, type SiteLocale } from "@/content/pages";

import { StartForm } from "./start-form";

/** Paste a link, get a clip: the action of every public page. It takes the width it is given, 560 px at most. */
export function StartField({ locale }: { locale: SiteLocale }) {
  return <StartForm copy={getLandingJson(locale).start} />;
}
