"use client";

import { usePathname } from "next/navigation";
import { ButtonLink, Notice } from "@/components/workspace/parts";
import { useI18n } from "@/lib/i18n/client";
import type { AccountState } from "@/lib/workspace/account";

/** What stops the account from launching a video, on every page but billing itself. */
export function AccountNotice({ state, balance }: { state: AccountState | null; balance: number | null }) {
  const { t } = useI18n();
  const pathname = usePathname();
  const kind =
    state === "past_due" || state === "none"
      ? state
      : state === "paid" && balance !== null && balance <= 0
        ? "credits"
        : null;
  if (!kind || pathname.startsWith("/app/billing")) return null;

  return (
    <div className="mb-6">
      <Notice
        title={t(`ws.notice.${kind}.title`)}
        tone={kind === "past_due" ? "bad" : "wait"}
        action={
          <ButtonLink href="/app/billing" size="sm">
            {t(`ws.notice.${kind}.action`)}
          </ButtonLink>
        }
      >
        {t(`ws.notice.${kind}.body`)}
      </Notice>
    </div>
  );
}
