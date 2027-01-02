import type { MessageKey, Translator } from "@/lib/i18n/translate";

export const PHASES = ["queued", "downloading", "transcribing", "analyzing", "rendering", "completed"] as const;
type Phase = (typeof PHASES)[number];

/** jobs.current_step as the worker writes it: what to say of it, and the stage it belongs to when
 * that says more than the status (the editing starts while the video is still "analyzing"). */
const STEPS: Record<string, { text: MessageKey; phase?: Phase }> = {
  validate_url: { text: "monitor.steps.validate_url" },
  download: { text: "monitor.steps.download" },
  probe: { text: "monitor.steps.probe" },
  check_credits: { text: "monitor.steps.check_credits" },
  transcribe: { text: "monitor.steps.transcribe" },
  select_arcs: { text: "monitor.steps.select_arcs" },
  video_map: { text: "monitor.steps.video_map" },
  story_arcs: { text: "monitor.steps.story_arcs" },
  anchor_arcs: { text: "monitor.steps.anchor_arcs" },
  verify_arcs: { text: "monitor.steps.verify_arcs" },
  snap_segments: { text: "monitor.steps.snap_segments" },
  deep_vision: { text: "monitor.steps.deep_vision" },
  edit_watch: { text: "monitor.steps.edit_watch" },
  edit_research: { text: "monitor.steps.edit_research" },
  edit_read: { text: "monitor.steps.edit_read" },
  edit_write: { text: "monitor.steps.edit_write", phase: "rendering" },
  edit_fight: { text: "monitor.steps.edit_fight", phase: "rendering" },
  edit_tell: { text: "monitor.steps.edit_tell", phase: "rendering" },
  edit_present: { text: "monitor.steps.edit_present", phase: "rendering" },
  render: { text: "monitor.steps.render" },
  render_qc: { text: "monitor.steps.render_qc" },
  series_claimed: { text: "monitor.steps.series_claimed" },
  restarting: { text: "monitor.steps.restarting" },
  completed: { text: "monitor.steps.completed" },
};

export function stepText(step: string | null, t: Translator): string | null {
  const known = step ? STEPS[step] : undefined;
  return known ? t(known.text) : null;
}

export function phaseOf(status: string, step: string | null): Phase {
  const late = status === "analyzing" && step ? STEPS[step]?.phase : undefined;
  return late ?? PHASES.find((phase) => phase === status) ?? "queued";
}

/** Whole minutes since the work began. */
export function minutesSince(startedAt: string | null, now: number): number | null {
  const start = startedAt ? Date.parse(startedAt) : NaN;
  return Number.isFinite(start) && now >= start ? Math.floor((now - start) / 60_000) : null;
}

/**
 * What somebody can do while a video is made: leave, and where they are told that it is over. Past
 * the usual time that time is no longer said: beside the hour it began, it would sound like a stop.
 */
export function leaveNote(
  { minutes, since, writesTo }: { minutes: number | null; since: number | null; writesTo: string | null },
  t: Translator,
): string {
  const late = minutes !== null && since !== null && since > minutes;
  if (writesTo && late) return t("ws.video.lateWritten", { email: writesTo });
  if (writesTo && minutes !== null) return t("ws.video.usualWritten", { email: writesTo, minutes });
  if (writesTo) return t("ws.video.leaveWritten", { email: writesTo });
  if (late) return t("ws.video.late");
  return minutes === null ? t("ws.video.leave") : t("ws.video.usual", { minutes });
}
