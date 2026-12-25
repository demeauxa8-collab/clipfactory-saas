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
