import type { MessageKey, Translator } from "@/lib/i18n/translate";

const STATUS_KEYS: Record<string, MessageKey> = {
  queued: "jobStatus.queued",
  downloading: "jobStatus.downloading",
  transcribing: "jobStatus.transcribing",
  analyzing: "jobStatus.analyzing",
  rendering: "jobStatus.rendering",
  completed: "jobStatus.completed",
  failed: "jobStatus.failed",
  canceled: "jobStatus.canceled",
};

export const RUNNING_STATUSES = new Set([
  "queued",
  "downloading",
  "transcribing",
  "analyzing",
  "rendering",
]);

/** Label of a jobs.status value; unknown values stay readable. */
export function readableJobStatus(status: string, t: Translator): string {
  const key = STATUS_KEYS[status];
  return key ? t(key) : status.replaceAll("_", " ");
}
