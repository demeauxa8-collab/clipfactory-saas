"use client";

import { useTheme } from "@/components/workspace/theme-root";
import { apiFetch } from "@/lib/api";
import { useI18n } from "@/lib/i18n/client";
import { reportBody, type ReportSubject } from "@/lib/workspace/report";

/** Sends us a line from a customer, with the page and the screen it comes from. */
export function useReport() {
  const { locale } = useI18n();
  const { theme } = useTheme();
  return (message: string, subject: ReportSubject = {}) =>
    apiFetch("/reports", {
      method: "POST",
      json: reportBody(message, subject, {
        path: window.location.pathname,
        width: window.innerWidth,
        height: window.innerHeight,
        locale,
        theme,
        version: process.env.NEXT_PUBLIC_VERCEL_GIT_COMMIT_SHA,
      }),
    });
}
