import { notFound } from "next/navigation";
import { getI18n } from "@/lib/i18n/server";

export async function generateMetadata() {
  const { t } = await getI18n();
  return { title: t("ws.fault.missingTitle") };
}

/** An address the app does not have answers inside the app: its menu stays, with the way back to the videos. */
export default function MissingPage(): never {
  notFound();
}
