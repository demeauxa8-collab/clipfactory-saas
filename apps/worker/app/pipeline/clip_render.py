"""One reviewable contract between selected source words and a delivered MP4.

The current selector and the experimental director share the EDL compiler,
caption engine and renderer. A failed operation never triggers a caption-less
or differently framed retry. Each successful render retains its exact plan,
word occurrences, technical measurements and file digests in a JSON sidecar.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from ..models import MontageCandidate, MontageSegment, Transcript
from .audio_assets import AudioAssetError, AudioAssetRegistry, shipped_sfx_pack
from .audio_render_plan import AudioRenderPlanError, resolve_tool_sounds
from .boundaries import MAX_CLIP_SECONDS, MIN_CLIP_SECONDS, MIN_SEGMENT_SECONDS
from .editor_v2 import EditorV2Error, PreparedV2Edit, prepare_v2_edit
from .editorial_qc import EditorialQCPolicy
from .edl import (
    CompiledEDL,
    CropSpan,
    EditIntentPlan,
    EditScope,
    EditShotIntent,
    FramingIntent,
    InclusiveWordRange,
)
from .edl_captions import EDLCaptionError, write_ass_for_edl
from .edl_render import joint_fades
from .ffmpeg import FFmpegError, RenderQualityReport, render_compiled_edl, validate_rendered_clip
from .onset import LeadDecision, segment_word_range
from .opening import hook_display_seconds, hook_layout
from .treatments import BLEEP, SOUNDS, ShotTreatment, TreatmentRejected, needs_sounds


class ClipRejected(ValueError):
    """A candidate cannot be delivered under the clipping contract."""


@dataclass(frozen=True)
class DeliveredClip:
    prepared: PreparedV2Edit | None  # None when a timeline was rendered (timeline_render.py)
    quality: RenderQualityReport
    output_path: str
    manifest_path: str
    rendered_duration_seconds: float
    output_sha256: str


def file_sha256(path: str) -> str:
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_manifest(output: Path, manifest: dict, extra: dict | None) -> str:
    """The sidecar of a clip, with the evidence of the caller, which replaces nothing."""
    for key, value in (extra or {}).items():
        if key in manifest:
            raise ClipRejected(f"manifest_key_conflict:{key}")
        manifest[key] = value
    path = output.with_suffix(".manifest.json")
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    return str(path)


def transcript_sha256(transcript: Transcript) -> str:
    encoded = json.dumps(asdict(transcript), sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


# Measured on real faces: the eyes are 30 % down the box of the face, which goes from
# the middle of the forehead to the chin.
_EYES_IN_FACE = 0.3
_HEAD_MOVES = 0.02  # of the frame, around the middle of what was measured


def _face_shown(edl: CompiledEDL, *, until_seconds: float) -> tuple[int, int] | None:
    """The band of the frame where faces are before ``until_seconds``, in pixels, from
    the forehead to the chin, in every camera and at the closest zoom."""
    bands = []
    for shot in edl.shots:
        if shot.timeline_in_ms / 1000 >= until_seconds:
            break
        zoom = max((z.target for z in shot.treatment.zooms), default=1.0) if shot.treatment else 1.0
        for span in shot.framing.track:
            begins = shot.timeline_in_ms + (span.keys[0][0] - shot.source_in_ms) / shot.speed
            if span.face_height and begins / 1000 < until_seconds:
                height, eyes = zoom * span.face_height, span.eyes[1]
                bands.append((eyes - _EYES_IN_FACE * height, eyes + (1 - _EYES_IN_FACE) * height))
    if not bands:
        return None
    return (
        round(edl.height * (min(top for top, _ in bands) - _HEAD_MOVES)),
        round(edl.height * (max(bottom for _, bottom in bands) + _HEAD_MOVES)),
    )


def _hook_overlay(prepared: PreparedV2Edit, hook_text: str | None) -> dict | None:
    """The written hook, how long it stays and the face it must not cover, or None
    when there is none to show.

    A label never shares the screen with it: two texts at once are read by nobody.
    """
    if not hook_text or hook_layout(hook_text) is None:
        return None
    shots = prepared.edl.shots
    seconds = round(hook_display_seconds(
        hook_text, [shot.timeline_in_ms / 1000 for shot in shots[1:]]
    ), 3)
    for index, shot in enumerate(shots):
        for label in shot.treatment.labels if shot.treatment else ():
            if (shot.timeline_in_frame + label.in_frame) / prepared.edl.fps < seconds:
                raise ClipRejected(f"segment_{index}:label_under_hook")
    return {"text": hook_text, "seconds": seconds,
            "face": _face_shown(prepared.edl, until_seconds=seconds)}


def prepare_candidate_edit(
    candidate: MontageCandidate,
    transcript: Transcript,
    *,
    source_duration_seconds: float,
    framings: list[tuple[str, float]],
    leads: list[LeadDecision] | None = None,
    transitions: list[str] | None = None,
    source_captioned: list[bool] | None = None,
    tracks: Sequence[tuple[CropSpan, ...]] | None = None,
    min_clip_seconds: float = MIN_CLIP_SECONDS,
    max_clip_seconds: float = MAX_CLIP_SECONDS,
    min_segment_seconds: float = MIN_SEGMENT_SECONDS,
    width: int = 1080,
    height: int = 1920,
    treatments: Sequence[ShotTreatment] | None = None,
    hook_text: str | None = None,
    sound_pack: AudioAssetRegistry | None = None,
) -> PreparedV2Edit:
    """Adapt the existing selector to the same word-ID EDL as the director.

    Only fully included words are selected. Rolls may occupy silence, never an
    adjacent unselected word. All words of each chosen segment are required;
    the adapter cannot drop the setup or payoff to satisfy a duration target.
    ``leads`` (one per segment, see onset.decide_leads) sets how each shot
    enters its first word; without it the pre-roll is read off the window.
    ``transitions`` (one per joint, "cut" or "white_dip") comes from the
    runner's scene-change rule; without it every joint is a hard cut.
    ``source_captioned`` marks segments whose source already carries burned-in
    captions: those shots get no caption layer of ours (theme "none").
    ``tracks`` (one per segment, see FaceMap.track) moves the crop of a ``face_crop``
    with the measured face; an empty one leaves it still, on the centre of its framing.
    ``treatments`` (one per segment, see treatments.py) adds the editing tools.
    One that cannot be honoured as asked rejects the clip with
    ``segment_<index>:<code>``, the code taken from ``treatments.REJECTIONS``.
    ``hook_text`` (the one the clip will be rendered with) lets a label that
    would share the screen with the written hook be refused here.
    ``sound_pack`` replaces the shipped effects (tests).
    """
    if not math.isfinite(source_duration_seconds) or source_duration_seconds <= 0:
        raise ClipRejected("invalid_source_duration")
    if not transcript.words or not candidate.segments:
        raise ClipRejected("no_spoken_content")
    if len(framings) != len(candidate.segments):
        raise ClipRejected("framing_count_mismatch")
    if leads is not None and len(leads) != len(candidate.segments):
        raise ClipRejected("lead_count_mismatch")
    captioned = source_captioned if source_captioned is not None else (
        [False] * len(candidate.segments)
    )
    if len(captioned) != len(candidate.segments):
        raise ClipRejected("source_caption_count_mismatch")
    joints = transitions if transitions is not None else ["cut"] * (len(candidate.segments) - 1)
    if len(joints) != len(candidate.segments) - 1 or any(
        joint not in {"cut", "white_dip"} for joint in joints
    ):
        raise ClipRejected("invalid_transitions")
    if tracks is not None and len(tracks) != len(candidate.segments):
        raise ClipRejected("track_count_mismatch")
    if treatments is not None and len(treatments) != len(candidate.segments):
        raise ClipRejected("treatment_count_mismatch")
    sound_seconds = None
    if treatments is not None and needs_sounds(treatments):
        try:
            sound_pack = sound_pack or shipped_sfx_pack()
            sound_seconds = {
                kind: sound_pack.resolve(kind).asset.duration_seconds
                for kind in (*sorted(SOUNDS), BLEEP)
            }
        except AudioAssetError as exc:
            raise ClipRejected("sound_pack_unavailable") from exc
    shots: list[EditShotIntent] = []
    required: list[InclusiveWordRange] = []
    for index, (segment, framing) in enumerate(zip(candidate.segments, framings, strict=True)):
        if (
            not math.isfinite(segment.start) or not math.isfinite(segment.end)
            or not 0 <= segment.start < segment.end <= source_duration_seconds + 0.001
        ):
            raise ClipRejected(f"segment_{index}:invalid_source_range")
        if segment.end - segment.start < min_segment_seconds:
            raise ClipRejected(f"segment_{index}:too_short_after_repair")
        bounds = segment_word_range(transcript, segment)
        if bounds is None:
            raise ClipRejected(f"segment_{index}:no_complete_words")
        first, last = bounds
        # Any substantially cut boundary word signals a bad selection, rather
        # than permission to silently remove it while adapting to the EDL.
        for word in transcript.words:
            overlap = min(word.end, segment.end) - max(word.start, segment.start)
            if overlap > 0.025 and (
                word.start < segment.start - 0.025 or word.end > segment.end + 0.025
            ):
                raise ClipRejected(f"segment_{index}:partial_boundary_word")
        first_word, last_word = transcript.words[first], transcript.words[last]
        mode, center = framing
        if mode not in {"face_crop", "fit_blur"}:
            raise ClipRejected(f"segment_{index}:unknown_framing")
        track = tracks[index] if tracks is not None and mode == "face_crop" else ()
        treatment = treatments[index] if treatments is not None else None
        if treatment is not None and treatment.picture_from_ms is not None:
            track = ()  # measured where the voice is, not on the pictures shown
        framing_mode = "fit_blur" if mode == "fit_blur" else (
            "follow_primary_face" if track else "locked_face"
        )
        role = "hook" if index == 0 else (
            "payoff" if index == len(candidate.segments) - 1 else "bridge"
        )
        lead = leads[index] if leads is not None else None
        pre_roll = (
            lead.pre_roll_ms if lead is not None
            else min(250, max(0, round((first_word.start - segment.start) * 1000)))
        )
        shots.append(EditShotIntent(
            shot_id=f"segment_{index:02d}", role=role,
            from_word_id=first, to_word_id=last,
            framing=FramingIntent(framing_mode, center, track=track),
            # Joints never overlap or trim dialogue: a scene change gets the
            # frame-exact white dip, a continuous scene a hard cut.
            transition_out=(
                "white_dip" if index < len(joints) and joints[index] == "white_dip"
                else "hard_cut"
            ),
            pre_roll_ms=pre_roll,
            post_roll_ms=min(400, max(0, round((segment.end - last_word.end) * 1000))),
            onset_ms=lead.onset_ms if lead is not None else None,
            caption_theme="none" if captioned[index] else "standard_karaoke",
            treatment=treatment,
        ))
        required.append(InclusiveWordRange(first, last))
    scope = EditScope(
        allowed_word_ranges=(InclusiveWordRange(0, len(transcript.words) - 1),),
        required_word_ranges=tuple(required),
    )
    # Every spoken word carries our captions, except on shots left to the
    # source's own: the coverage floor is exactly the share of the others.
    occurrences = [shot.to_word_id - shot.from_word_id + 1 for shot in shots]
    ours = sum(n for n, shot in zip(occurrences, shots, strict=True)
               if shot.caption_theme != "none")
    policy = EditorialQCPolicy(
        final_roles=frozenset({"hook"}) if len(shots) == 1 else frozenset({"payoff"}),
        required_word_ranges=tuple(required),
        # Pronouns alone cannot prove missing context. The selector already
        # evaluates self-containment; the director can supply explicit referents.
        weak_opening_tokens=frozenset(),
        min_caption_coverage=1.0 if ours == sum(occurrences) else ours / sum(occurrences) - 1e-9,
    )
    try:
        prepared = prepare_v2_edit(
            EditIntentPlan("2.0", candidate.rationale or candidate.title or "Selected source arc",
                           tuple(shots)),
            transcript, source_duration_ms=round(source_duration_seconds * 1000),
            edit_scope=scope, qc_policy=policy, width=width, height=height,
            sound_seconds=sound_seconds,
        )
        if prepared.edl.sounds:
            assert sound_pack is not None  # loaded above: sounds come from treatments
            prepared = replace(
                prepared, audio_plan=resolve_tool_sounds(prepared.edl, sound_pack)
            )
    except TreatmentRejected as exc:
        where = f"segment_{exc.shot_index}:" if exc.shot_index is not None else ""
        raise ClipRejected(f"{where}{exc.code}") from exc
    except (AudioAssetError, AudioRenderPlanError) as exc:
        raise ClipRejected("sound_pack_unavailable") from exc
    except (EditorV2Error, EDLCaptionError) as exc:
        raise ClipRejected(str(exc)) from exc
    duration = prepared.edl.duration_frames / prepared.edl.fps
    if not min_clip_seconds <= duration <= max_clip_seconds:
        raise ClipRejected(f"final_duration_out_of_bounds:{duration:.3f}")
    if any(
        (shot.source_out_ms - shot.source_in_ms) / 1000 < min_segment_seconds
        for shot in prepared.edl.shots
    ):
        raise ClipRejected("segment_too_short_after_compilation")
    _hook_overlay(prepared, hook_text)  # refuses a label under it
    # Persist only the final compiler-owned windows. The selection model's
    # original proposal remains available separately in candidate.arc.
    candidate.segments = [
        MontageSegment(
            role=segment.role,
            start=shot.source_in_ms / 1000,
            end=shot.source_out_ms / 1000,
            transcript_excerpt=" ".join(
                word.word for word in transcript.words[shot.from_word_id:shot.to_word_id + 1]
                if word.word.strip()
            ),
            why=segment.why,
        )
        for segment, shot in zip(candidate.segments, prepared.edl.shots, strict=True)
    ]
    candidate.transcript_excerpt = " ... ".join(s.transcript_excerpt for s in candidate.segments)
    return prepared


async def render_prepared_candidate(
    *,
    prepared: PreparedV2Edit,
    source: str,
    transcript: Transcript,
    out_path: str,
    source_sha256: str,
    extra_manifest: dict | None = None,
    hook_text: str | None = None,
) -> DeliveredClip:
    """Execute the frozen EDL, require captions and validate the actual output.

    ``extra_manifest`` adds caller-owned evidence (e.g. lead decisions) to the
    sidecar; it can never overwrite the renderer's own keys.
    ``hook_text`` burns the written hook over the opening, for the time to read
    it and until the next cut (pipeline/opening.py); None renders captions only.
    Captions are required, except on shots deliberately left to the source's
    own burned-in captions (theme "none"); a clip made only of such shots is
    rendered without a caption file.
    """
    output = Path(out_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    captions = output.with_suffix(".ass")
    source_captions_only = all(shot.caption_theme == "none" for shot in prepared.edl.shots)
    subtitles: str | None = None
    hook = _hook_overlay(prepared, hook_text)
    overlay = {f"hook_{key}": value for key, value in hook.items()} if hook else {}
    try:
        if source_captions_only:
            if prepared.captions.cues:
                raise ClipRejected("captions_on_source_captioned_shots")
            if hook and write_ass_for_edl(prepared.captions, out_path=str(captions), **overlay):
                subtitles = str(captions)
        elif not prepared.captions.cues or not write_ass_for_edl(
            prepared.captions, out_path=str(captions), **overlay
        ):
            raise ClipRejected("missing_required_captions")
        else:
            subtitles = str(captions)
    except EDLCaptionError as exc:
        raise ClipRejected(f"invalid_required_captions:{exc}") from exc
    intended = prepared.edl.duration_frames / prepared.edl.fps
    render_log: dict = {}
    try:
        await render_compiled_edl(
            source=source, edl=prepared.edl, transcript=transcript,
            out_path=str(output), subtitles_path=subtitles, render_log=render_log,
            **({"audio_plan": prepared.audio_plan} if prepared.audio_plan else {}),
        )
        quality = await validate_rendered_clip(
            path=str(output), expected_duration_seconds=intended,
            expected_width=prepared.edl.width, expected_height=prepared.edl.height,
            expected_fps=prepared.edl.fps,
        )
    except FFmpegError as exc:
        raise ClipRejected(f"render_failed:{exc}") from exc
    if not quality.ok:
        raise ClipRejected("render_qc:" + ",".join(quality.problems))
    digest = await asyncio.to_thread(file_sha256, str(output))
    manifest = {
        "schema_version": "1.0", "renderer": "compiled_edl_v2",
        "source_sha256": source_sha256, "transcript_sha256": transcript_sha256(transcript),
        "output_sha256": digest,
        "captions_sha256": file_sha256(subtitles) if subtitles else None,
        "source_captioned_shots": [
            shot.shot_id for shot in prepared.edl.shots if shot.caption_theme == "none"
        ],
        "edl": asdict(prepared.edl), "editorial_qc": asdict(prepared.qc),
        "captions": asdict(prepared.captions), "technical_qc": asdict(quality),
        "audio_joints": [asdict(fade) for fade in joint_fades(prepared.edl, transcript)],
        "render": render_log,
        "hook_overlay": hook,
    }
    return DeliveredClip(
        prepared, quality, str(output), write_manifest(output, manifest, extra_manifest),
        quality.duration_seconds or intended, digest,
    )
