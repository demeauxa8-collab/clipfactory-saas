"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { RefreshCwIcon } from "lucide-react";
import { Notice } from "@/components/workspace/parts";
import { PageHeader } from "@/components/workspace/shell";
import { Button } from "@/components/workspace/ui/button";
import { track } from "@/lib/analytics";
import { useI18n } from "@/lib/i18n/client";
import { SITE } from "@/lib/site";

export default function AppError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const { t } = useI18n();
  const router = useRouter();
  const [retrying, startRetry] = React.useTransition();

  // Only the digest, error name and a short message leave the browser.
  React.useEffect(() => {
    void track("app_error", {
      digest: error.digest ?? null,
      name: error.name,
      message: error.message.slice(0, 200),
      path: window.location.pathname,
    });
  }, [error]);

  return (
    <>
      <PageHeader crumbs={[{ label: t("ws.home.title"), href: "/app" }]} />
      <main id="main-content" className="mx-auto w-full max-w-[1180px] px-8 pt-6 pb-16 max-md:px-4">
        <Notice
          role="alert"
          tone="bad"
          title={t("ws.fault.title")}
          action={
            <Button
              disabled={retrying}
              // The failed read happened on the server: reset alone would show the same result.
              onClick={() =>
                startRetry(() => {
                  router.refresh();
                  reset();
                })
              }
            >
              <RefreshCwIcon aria-hidden="true" />
              {t("ws.fault.retry")}
            </Button>
          }
        >
          {t("ws.fault.body", { email: SITE.contactEmail })}
        </Notice>
      </main>
    </>
  );
}
