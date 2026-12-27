import type { Locale } from "@/lib/i18n/config";
import type { AppTheme } from "@/lib/workspace/theme";

// What the API takes at most: ReportCreate and ReportScene in apps/api/app/schemas.py.
export const REPORT_MAX = 2000;
const REPORT_MIN = 3;
const PAGE_MAX = 200;
const ERROR_MAX = 200;
const VERSION_MAX = 40;

/** What the button that was pressed knows already. */
export type ReportSubject = { clipId?: string; jobId?: string; error?: string };

export type ReportScreen = {
  /** The path alone: what follows a "?" can open a session. */
  path: string;
  width: number;
  height: number;
  locale: Locale;
  theme: AppTheme;
  /** The commit this page was built from. */
  version?: string;
};

export function saysSomething(message: string): boolean {
  // An emoji is one letter for the API, and two here.
  return [...message.trim()].length >= REPORT_MIN;
}

/** Everything that leaves with the message. The privacy page lists it: change both. */
export function reportBody(message: string, subject: ReportSubject, screen: ReportScreen) {
  return {
    message: message.trim().slice(0, REPORT_MAX),
    page: screen.path.split(/[?#]/)[0]!.slice(0, PAGE_MAX),
    clip_id: subject.clipId,
    job_id: subject.jobId,
    seen: {
      width: Math.round(screen.width),
      height: Math.round(screen.height),
      locale: screen.locale,
      theme: screen.theme,
      error: subject.error?.trim().slice(0, ERROR_MAX) || undefined,
      version: screen.version?.slice(0, VERSION_MAX) || undefined,
    },
  };
}
