import type { Translator } from "@/lib/i18n/translate";

/** What GET /jobs/{id} says of a video that has not started. */
export type JobWaiting = { ahead: number; service: "ready" | "paused" | "silent" };

/**
 * What a waiting customer reads: their place in the queue, or that the delay is ours.
 * `waiting` stays empty until the API answers; `unreachable` means it does not.
 */
export function describeWait(
  {
    step,
    waiting,
    unreachable,
  }: { step: string | null; waiting: JobWaiting | null | undefined; unreachable: boolean },
  t: Translator,
): { title: string; detail: string } {
  if (unreachable || (waiting && waiting.service !== "ready"))
    return { title: t("monitor.wait.stoppedTitle"), detail: t("monitor.wait.stoppedDetail") };
  if (step === "restarting")
    return { title: t("monitor.wait.restartTitle"), detail: t("monitor.wait.restartDetail") };
  if (!waiting)
    return { title: t("monitor.wait.checking"), detail: t("monitor.wait.aheadDetail") };
  if (waiting.ahead > 0)
    return {
      title: t("monitor.wait.ahead", { count: waiting.ahead }),
      detail: t("monitor.wait.aheadDetail"),
    };
  return { title: t("monitor.wait.next"), detail: t("monitor.wait.nextDetail") };
}
