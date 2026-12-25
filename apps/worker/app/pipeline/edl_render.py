"""Safe FFmpeg render-plan generation for a compiled ClipFactory EDL.

The EDL compiler owns editorial validation.  This module owns the next trust
boundary: it turns only that compiled representation into fixed FFmpeg graph
syntax.  The LLM never controls a filter name, expression, path or stream
label.  A caller may use :meth:`FFmpegRenderPlan.input_args` with its trusted
source path, then append encoder/output arguments and execute FFmpeg.

This is intentionally a planning layer, not an executor.  Keeping it pure
makes the eventual renderer easy to test and lets a job queue cache plans.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from ..models import Transcript
from .crop_path import Glide, glides
from .edl import (
    MAX_EFFECTS_PER_SHOT,
    MAX_MUSIC_TRACKS,
    MAX_SFX_CUES,
    SUPPORTED_CAPTION_THEMES,
    SUPPORTED_EFFECTS,
    SUPPORTED_FRAMING_MODES,
    SUPPORTED_SHOT_ROLES,
    SUPPORTED_TRANSITIONS,
    CompiledEDL,
    CompiledShot,
    DecodeIsland,
    EffectIntent,
    FramingRegion,
    crop_track_problem,
)
from .treatment_graph import (
    ANCHOR_Y_FACE,
    ANCHOR_Y_WIDE,
    ShotPictures,
    ZoomAnchor,
    append_treated_pictures,
    mute_filter,
    piecewise,
    without_leftovers,
)
from .treatments import (
    BLEEP,
    HOLD_DRIFT,
    LOOKS,
    MAX_LABELS,
    MAX_SCALE_FACE,
    MAX_SOUNDS,
    MAX_ZOOM_KEYS,
    SOUNDS,
    label_text,
)

# Audio at a joint between two shots: each side fades over the silence it owns
# (the outgoing post-roll, the incoming pre-roll), JOINT_FADE_MS when that much
# silence exists. Where a shot starts or ends right on speech (no ASR gap, or an
# acoustic onset), the fade shrinks to a MIN_JOINT_FADE_MS declick ramp so the
# selected word is never attenuated. Fades never shift the timeline.
JOINT_FADE_MS = 40
MIN_JOINT_FADE_MS = 8
# Intentional dip-to-white at a scene change: the outgoing shot fades to white
# over its last WHITE_DIP_SECONDS and the incoming one fades in from white over
# its first WHITE_DIP_SECONDS (the pre-EDL renderer's look). Frames are never
# trimmed, so the EDL duration is preserved.
WHITE_DIP_SECONDS = 0.10
# Openings of the source: one per island, one more per cutaway. 28 is the largest edit
# that was measured, 14 shots from 14 places with other pictures under each of them.
MAX_RENDER_DECODE_ISLANDS = 28
MAX_RENDER_DURATION_SECONDS = 180
# In plain shots: a tool counts for the encode time it adds to a shot of 3 s, compared
# with the shot alone. 14 shots with every tool on each of them cost 112.
MAX_RENDER_COMPLEXITY = 120
MAX_RENDER_PIXELS = 2160 * 3840
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class EDLRenderError(ValueError):
    """A malformed compiled EDL cannot be lowered into a safe FFmpeg graph."""


@dataclass(frozen=True)
class DecodeIslandInput:
    """One seek/decode input.  ``source_path`` is deliberately absent here."""

    island_id: str
    input_index: int
    source_in_ms: int
    source_out_ms: int

    @property
    def duration_ms(self) -> int:
        return self.source_out_ms - self.source_in_ms

    def input_args(self, source_path: str | Path) -> list[str]:
        """Return an argv fragment, never a shell command.

        Each island has its own input context.  ``-ss``/``-t`` are deliberately
        input options: FFmpeg then decodes just this nearby source window,
        instead of opening a decoder for every micro-cut.
        """
        return [
            "-ss",
            _seconds(self.source_in_ms),
            "-t",
            _seconds(self.duration_ms),
            "-accurate_seek",
            "-i",
            str(source_path),
        ]


@dataclass(frozen=True)
class RenderedShot:
    """Traceability between one EDL shot and its island-relative trim."""

    shot_id: str
    island_id: str
    input_index: int
    island_offset_in_ms: int
    island_offset_out_ms: int
    timeline_in_ms: int
    timeline_out_ms: int


@dataclass(frozen=True)
class RenderedEffect:
    shot_id: str
    kind: str
    timeline_in_ms: int
    timeline_out_ms: int
    timeline_in_frame: int
    timeline_out_frame: int
    intensity: float


@dataclass(frozen=True)
class RenderedTransition:
    from_shot_id: str
    to_shot_id: str
    kind: str
    timeline_at_ms: int


@dataclass(frozen=True)
class JointFade:
    """Audio fades applied on each side of one joint (outgoing, incoming)."""

    from_shot_id: str
    to_shot_id: str
    out_ms: int
    in_ms: int


def _head_silence_ms(shot: CompiledShot, transcript: Transcript) -> int:
    if shot.onset_ms is not None:
        return 0  # the shot opens on the measured attack: no silence to fade over
    first = transcript.words[shot.from_word_id]
    return max(0, round(first.start * 1000) - shot.source_in_ms)


def _tail_silence_ms(shot: CompiledShot, transcript: Transcript) -> int:
    last = transcript.words[shot.to_word_id]
    return max(0, shot.source_out_ms - round(last.end * 1000))


def joint_fades(edl: CompiledEDL, transcript: Transcript) -> tuple[JointFade, ...]:
    """Deterministic fade lengths for every joint of the EDL."""
    fades = []
    for outgoing, incoming in zip(edl.shots, edl.shots[1:], strict=False):
        if incoming.carries_on:  # one voice: only the picture is cut
            fades.append(JointFade(outgoing.shot_id, incoming.shot_id, 0, 0))
            continue
        out_frames = outgoing.spoken_out_frame - outgoing.timeline_in_frame
        in_frames = incoming.spoken_out_frame - incoming.timeline_in_frame
        # Never longer than half a shot, whatever its silence.
        out_cap = out_frames * 1000 // (2 * edl.fps)
        in_cap = in_frames * 1000 // (2 * edl.fps)
        fades.append(JointFade(
            from_shot_id=outgoing.shot_id,
            to_shot_id=incoming.shot_id,
            out_ms=min(out_cap, JOINT_FADE_MS,
                       max(MIN_JOINT_FADE_MS, _tail_silence_ms(outgoing, transcript))),
            in_ms=min(in_cap, JOINT_FADE_MS,
                      max(MIN_JOINT_FADE_MS, _head_silence_ms(incoming, transcript))),
        ))
    return tuple(fades)


def _white_dip_frames(edl: CompiledEDL, shot: CompiledShot) -> int:
    frames = shot.timeline_out_frame - shot.timeline_in_frame
    return max(1, min(round(WHITE_DIP_SECONDS * edl.fps), frames // 2))


@dataclass(frozen=True)
class FFmpegRenderPlan:
    """A deterministic graph plus separately auditable input/output metadata.

    The graph concatenates source dialogue audio and finished video only.
    Licensed music/SFX remain structured EDL tracks until a trusted asset
    resolver maps their catalogue IDs to private files.  This avoids allowing
    model-generated file paths into an FFmpeg command.
    """

    inputs: tuple[DecodeIslandInput, ...]
    shots: tuple[RenderedShot, ...]
    effects: tuple[RenderedEffect, ...]
    transitions: tuple[RenderedTransition, ...]
    filter_complex: str
    video_label: str
    audio_label: str
    duration_ms: int
    fps: int
    width: int
    height: int
    requires_source_audio: bool = True
    joint_fades: tuple[JointFade, ...] = ()
    # The pictures without any sound, ending on [video_label].
    video_filter_complex: str = ""
    # The openings the voice is read from, in the order ``sound_graph`` numbers them, how
    # each is shared out, and the chain that follows, ending on [audio_label].
    sound_inputs: tuple[DecodeIslandInput, ...] = ()
    sound_heads: tuple[str, ...] = ()
    sound_chain: str = ""
    deferred_music_asset_ids: tuple[str, ...] = ()
    deferred_sfx_asset_ids: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    def input_args(self, source_path: str | Path) -> list[str]:
        """Build all input argv fragments for a trusted local source path."""
        return [arg for item in self.inputs for arg in item.input_args(source_path)]

    def sound_input_args(self, source_path: str | Path) -> list[str]:
        """The same source opened again, for the sound alone."""
        return [arg for item in self.sound_inputs for arg in item.input_args(source_path)]

    def sound_graph(self, first_input: int = 0) -> str:
        """The dialogue chain without any picture, its openings numbered from ``first_input``."""
        heads = [f"[{first_input + n}:a]{head}" for n, head in enumerate(self.sound_heads)]
        return ";".join([*heads, self.sound_chain])

    @property
    def audio_filter_complex(self) -> str:
        """The dialogue alone, as the loudness measurement reads it."""
        return self.sound_graph()


def _seconds(value_ms: int) -> str:
    if value_ms < 0:
        raise EDLRenderError("milliseconds must be non-negative")
    return f"{value_ms / 1000:.3f}"


def _number(value: float) -> str:
    if not math.isfinite(value):
        raise EDLRenderError("filter numbers must be finite")
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _effect_timeline_frame(
    effect: EffectIntent,
    *,
    shot: CompiledShot,
    transcript: Transcript,
) -> int:
    """Resolve a word-targeted effect to an authoritative output frame."""
    if effect.at_word_id is None:
        return shot.timeline_in_frame
    if not 0 <= effect.at_word_id < len(transcript.words):
        raise EDLRenderError(
            f"shot {shot.shot_id}: effect refers to transcript word {effect.at_word_id}"
        )
    # The EDL compiler has already quantized each reused word occurrence onto
    # the rendered frame timeline.  Prefer it over recomputing from source
    # seconds, which is subtly wrong after frame rounding and source reuse.
    for occurrence in getattr(shot, "word_occurrences", ()):
        if occurrence.word_id == effect.at_word_id:
            return occurrence.timeline_in_frame
    raise EDLRenderError(
        f"shot {shot.shot_id}: effect word {effect.at_word_id} has no compiled occurrence"
    )


def _validate_safe_id(value: object, *, label: str) -> str:
    """Reject forged identifiers before they become render-plan metadata.

    Music/SFX IDs are still deferred to the trusted asset resolver, but the
    renderer must not blindly carry arbitrary persisted values across this
    boundary.  Keep the same closed identifier grammar as the EDL compiler.
    """
    if not isinstance(value, str) or not _SAFE_ID_RE.fullmatch(value):
        raise EDLRenderError(f"{label} must be a catalogue-safe ID")
    return value


def _validate_deferred_audio(edl: CompiledEDL, *, known_shot_ids: set[str]) -> None:
    """Revalidate compiler-owned audio records before deferring them.

    ``CompiledEDL`` can come from persistence rather than ``compile_edit_intent``.
    Asset paths are resolved later, but timings, gains and shot/word references
    are render-boundary invariants and must not be trusted merely because the
    containing object is named "Compiled".
    """
    if len(edl.music) > MAX_MUSIC_TRACKS:
        raise EDLRenderError("EDL exceeds the music-track catalogue limit")
    if len(edl.sfx) > MAX_SFX_CUES:
        raise EDLRenderError("EDL exceeds the SFX-cue catalogue limit")

    occurrences_by_shot = {
        shot.shot_id: {item.word_id: item for item in shot.word_occurrences}
        for shot in edl.shots
    }
    for track in edl.music:
        _validate_safe_id(track.asset_id, label="music asset_id")
        if not (
            0 <= track.timeline_in_ms < track.timeline_out_ms <= edl.duration_ms
        ):
            raise EDLRenderError("music has invalid timeline bounds")
        if not math.isfinite(track.gain_db) or not -40.0 <= track.gain_db <= -6.0:
            raise EDLRenderError("music has invalid gain")
        if not math.isfinite(track.ducking_db) or not -24.0 <= track.ducking_db <= 0.0:
            raise EDLRenderError("music has invalid ducking")
        duration_ms = track.timeline_out_ms - track.timeline_in_ms
        if not (
            isinstance(track.fade_in_ms, int)
            and isinstance(track.fade_out_ms, int)
            and 0 <= track.fade_in_ms <= min(5_000, duration_ms)
            and 0 <= track.fade_out_ms <= min(5_000, duration_ms)
            and isinstance(track.loop, bool)
        ):
            raise EDLRenderError("music has invalid fade or loop settings")

    for cue in edl.sfx:
        _validate_safe_id(cue.asset_id, label="SFX asset_id")
        if cue.shot_id not in known_shot_ids:
            raise EDLRenderError(f"SFX references unknown shot {cue.shot_id!r}")
        occurrence = occurrences_by_shot[cue.shot_id].get(cue.word_id)
        if occurrence is None:
            raise EDLRenderError(f"SFX word {cue.word_id} is outside shot {cue.shot_id}")
        if cue.timeline_at_ms != occurrence.timeline_in_ms:
            raise EDLRenderError("SFX timing does not match its compiled word occurrence")
        if not 0 <= cue.timeline_at_ms < edl.duration_ms:
            raise EDLRenderError("SFX has invalid timeline timing")
        if not math.isfinite(cue.gain_db) or not -30.0 <= cue.gain_db <= 6.0:
            raise EDLRenderError("SFX has invalid gain")


def _validate_screen_region(region: FramingRegion, *, shot_id: str) -> None:
    """Repeat the EDL ROI checks at the persistence-to-render trust boundary."""
    if not isinstance(region, FramingRegion):
        raise EDLRenderError(f"shot {shot_id} has an invalid screen_region type")
    values = (region.x, region.y, region.width, region.height)
    if not all(
        isinstance(value, (int, float)) and not isinstance(value, bool)
        for value in values
    ):
        raise EDLRenderError(f"shot {shot_id} has non-numeric screen_region values")
    if not all(math.isfinite(value) for value in values):
        raise EDLRenderError(f"shot {shot_id} has non-finite screen_region values")
    if region.x < 0.0 or region.y < 0.0:
        raise EDLRenderError(f"shot {shot_id} has an out-of-frame screen_region origin")
    if region.width < 0.05 or region.height < 0.05:
        raise EDLRenderError(f"shot {shot_id} has an unusably small screen_region")
    if region.width > 1.0 or region.height > 1.0:
        raise EDLRenderError(f"shot {shot_id} has an out-of-frame screen_region size")
    if region.x + region.width > 1.0 or region.y + region.height > 1.0:
        raise EDLRenderError(f"shot {shot_id} has an out-of-frame screen_region")


def _validate_edl(edl: CompiledEDL, transcript: Transcript) -> dict[str, DecodeIsland]:
    if edl.schema_version != "2.0":
        raise EDLRenderError(f"unsupported EDL schema version {edl.schema_version!r}")
    if edl.width <= 0 or edl.height <= 0 or edl.fps <= 0 or edl.duration_ms <= 0:
        raise EDLRenderError("EDL output dimensions, fps and duration must be positive")
    if edl.fps not in {24, 25, 30, 50, 60}:
        raise EDLRenderError("EDL fps is outside the supported render catalogue")
    if edl.width * edl.height > MAX_RENDER_PIXELS:
        raise EDLRenderError("EDL output canvas exceeds the render pixel budget")
    if edl.duration_frames > edl.fps * MAX_RENDER_DURATION_SECONDS:
        raise EDLRenderError("EDL duration exceeds the short-form render budget")
    if edl.duration_ms != round(edl.duration_frames * 1000 / edl.fps):
        raise EDLRenderError("EDL milliseconds do not match its frame-authoritative duration")
    if not edl.shots or not edl.decode_islands:
        raise EDLRenderError("EDL needs at least one shot and one decode island")
    pictures = sum(
        shot.treatment is not None and shot.treatment.picture is not None for shot in edl.shots
    )
    if len(edl.decode_islands) + pictures > MAX_RENDER_DECODE_ISLANDS:
        raise EDLRenderError("EDL exceeds the decode-island performance budget")
    complexity = (
        len(edl.shots)
        + sum(_tool_cost(shot) for shot in edl.shots)
        + sum(shot.framing.mode == "fit_blur" for shot in edl.shots)
        + sum(shot.framing.screen_region is not None for shot in edl.shots)
        + sum(len(shot.effects) * 3 for shot in edl.shots)
    )
    if complexity > MAX_RENDER_COMPLEXITY:
        raise EDLRenderError("EDL exceeds the filtergraph complexity budget")

    islands = {island.island_id: island for island in edl.decode_islands}
    if len(islands) != len(edl.decode_islands):
        raise EDLRenderError("decode island IDs must be unique")
    shot_to_island: dict[str, str] = {}
    for island in edl.decode_islands:
        _validate_safe_id(island.island_id, label="decode island ID")
        if not island.shot_ids:
            raise EDLRenderError(f"decode island {island.island_id} is empty")
        if island.source_out_ms <= island.source_in_ms:
            raise EDLRenderError(f"decode island {island.island_id} has no duration")
        if island.source_in_ms < 0 or island.source_out_ms - island.source_in_ms > 60_000:
            raise EDLRenderError(f"decode island {island.island_id} has unsafe source bounds")
        for shot_id in island.shot_ids:
            if shot_id in shot_to_island:
                raise EDLRenderError(f"shot {shot_id} belongs to multiple decode islands")
            shot_to_island[shot_id] = island.island_id
    expected_in = 0
    expected_in_frame = 0
    known_shot_ids: set[str] = set()
    known_occurrence_ids: set[str] = set()
    previous: CompiledShot | None = None
    for shot in edl.shots:
        _validate_safe_id(shot.shot_id, label="shot ID")
        if shot.shot_id in known_shot_ids:
            raise EDLRenderError(f"duplicate EDL shot {shot.shot_id}")
        known_shot_ids.add(shot.shot_id)
        if shot.role not in SUPPORTED_SHOT_ROLES:
            raise EDLRenderError(f"shot {shot.shot_id} has unsupported role {shot.role!r}")
        if shot.framing.mode not in SUPPORTED_FRAMING_MODES:
            raise EDLRenderError(
                f"shot {shot.shot_id} has unsupported framing {shot.framing.mode!r}"
            )
        if shot.caption_theme not in SUPPORTED_CAPTION_THEMES:
            raise EDLRenderError(
                f"shot {shot.shot_id} has unsupported caption theme {shot.caption_theme!r}"
            )
        if shot.transition_out not in SUPPORTED_TRANSITIONS:
            raise EDLRenderError(
                f"shot {shot.shot_id} has unsupported transition {shot.transition_out!r}"
            )
        if not (0 <= shot.from_word_id <= shot.to_word_id < len(transcript.words)):
            raise EDLRenderError(
                f"shot {shot.shot_id} has invalid inclusive word range "
                f"{shot.from_word_id}..{shot.to_word_id}"
            )
        if shot.source_in_ms < 0 or shot.source_out_ms <= shot.source_in_ms:
            raise EDLRenderError(f"shot {shot.shot_id} has invalid source timing")
        if shot.onset_ms is not None and shot.onset_ms != shot.source_in_ms:
            raise EDLRenderError(f"shot {shot.shot_id} does not start at its acoustic onset")
        if not math.isfinite(shot.speed) or not 0.5 <= shot.speed <= 2.0:
            raise EDLRenderError(f"shot {shot.shot_id} has an unsupported speed")
        if shot.carries_on and (
            previous is None
            or previous.source_out_ms != shot.source_in_ms
            or previous.speed != shot.speed
            or previous.spoken_out_frame != previous.timeline_out_frame
        ):
            raise EDLRenderError(f"shot {shot.shot_id} does not carry on the voice before it")
        previous = shot
        if shot.timeline_in_ms != expected_in or shot.timeline_out_ms <= expected_in:
            raise EDLRenderError("EDL shots must form a contiguous positive timeline")
        expected_in = shot.timeline_out_ms
        if (
            shot.timeline_in_frame != expected_in_frame
            or shot.timeline_out_frame <= expected_in_frame
        ):
            raise EDLRenderError("EDL shots must form a contiguous positive frame timeline")
        expected_in_frame = shot.timeline_out_frame
        if (
            shot.timeline_in_ms != round(shot.timeline_in_frame * 1000 / edl.fps)
            or shot.timeline_out_ms != round(shot.timeline_out_frame * 1000 / edl.fps)
        ):
            raise EDLRenderError(
                f"shot {shot.shot_id} milliseconds do not match its frame timeline"
            )
        if (
            not math.isfinite(shot.framing.center_x)
            or not 0.0 <= shot.framing.center_x <= 1.0
            or not math.isfinite(shot.framing.base_scale)
            or not 1.0 <= shot.framing.base_scale <= 1.35
        ):
            raise EDLRenderError(f"shot {shot.shot_id} has invalid framing geometry")
        if shot.framing.screen_region is not None:
            if shot.framing.mode != "screen_focus":
                raise EDLRenderError(
                    f"shot {shot.shot_id} has screen_region outside screen_focus"
                )
            _validate_screen_region(shot.framing.screen_region, shot_id=shot.shot_id)
        if problem := crop_track_problem(shot.framing):
            raise EDLRenderError(f"shot {shot.shot_id}: {problem}")
        island_id = shot_to_island.get(shot.shot_id)
        if island_id is None:
            raise EDLRenderError(f"shot {shot.shot_id} is not assigned to a decode island")
        island = islands[island_id]
        is_within_island = (
            island.source_in_ms <= shot.source_in_ms
            and shot.source_out_ms <= island.source_out_ms
        )
        if not is_within_island:
            raise EDLRenderError(f"shot {shot.shot_id} lies outside decode island {island_id}")
        expected_word_ids = list(range(shot.from_word_id, shot.to_word_id + 1))
        if [item.word_id for item in shot.word_occurrences] != expected_word_ids:
            raise EDLRenderError(
                f"shot {shot.shot_id} word occurrences do not match its inclusive word range"
            )
        previous_occurrence_frame = shot.timeline_in_frame
        for occurrence in shot.word_occurrences:
            if occurrence.occurrence_id in known_occurrence_ids:
                raise EDLRenderError(
                    f"duplicate compiled word occurrence {occurrence.occurrence_id!r}"
                )
            known_occurrence_ids.add(occurrence.occurrence_id)
            if occurrence.shot_id != shot.shot_id:
                raise EDLRenderError(
                    f"word occurrence {occurrence.occurrence_id!r} belongs to another shot"
                )
            if not 0 <= occurrence.word_id < len(transcript.words):
                raise EDLRenderError(
                    f"word occurrence {occurrence.occurrence_id!r} is outside the transcript"
                )
            expected_source_in = max(
                shot.source_in_ms,
                round(transcript.words[occurrence.word_id].start * 1000),
            )
            expected_source_out = min(
                shot.source_out_ms,
                round(transcript.words[occurrence.word_id].end * 1000),
            )
            if (
                occurrence.source_in_ms != expected_source_in
                or occurrence.source_out_ms != expected_source_out
            ):
                raise EDLRenderError(
                    f"word occurrence {occurrence.occurrence_id!r} has invalid source timing"
                )
            if not (
                shot.timeline_in_frame
                <= occurrence.timeline_in_frame
                < occurrence.timeline_out_frame
                <= shot.spoken_out_frame
            ):
                raise EDLRenderError(
                    f"word occurrence {occurrence.occurrence_id!r} has invalid frame timing"
                )
            if occurrence.timeline_in_frame < previous_occurrence_frame:
                raise EDLRenderError(
                    f"word occurrence {occurrence.occurrence_id!r} is not monotonic"
                )
            previous_occurrence_frame = occurrence.timeline_in_frame
            if (
                occurrence.timeline_in_ms
                != round(occurrence.timeline_in_frame * 1000 / edl.fps)
                or occurrence.timeline_out_ms
                != round(occurrence.timeline_out_frame * 1000 / edl.fps)
            ):
                raise EDLRenderError(
                    f"word occurrence {occurrence.occurrence_id!r} is not frame-authoritative"
                )
        _validate_treatment(shot, fps=edl.fps)
        if len(shot.effects) > MAX_EFFECTS_PER_SHOT:
            raise EDLRenderError(f"shot {shot.shot_id} exceeds the effect catalogue limit")
        for effect in shot.effects:
            if effect.kind not in SUPPORTED_EFFECTS:
                raise EDLRenderError(
                    f"shot {shot.shot_id} has unsupported effect {effect.kind!r}"
                )
            if (
                not 50 <= effect.duration_ms <= 1_500
                or not math.isfinite(effect.intensity)
                or not 0.0 <= effect.intensity <= 1.0
            ):
                raise EDLRenderError(f"shot {shot.shot_id} has invalid effect parameters")
            if effect.at_word_id is not None and effect.at_word_id not in expected_word_ids:
                raise EDLRenderError(
                    f"shot {shot.shot_id}: effect word {effect.at_word_id} is outside the shot"
                )
    if expected_in != edl.duration_ms:
        raise EDLRenderError("EDL duration does not match its shot timeline")
    if expected_in_frame != edl.duration_frames:
        raise EDLRenderError("EDL frame duration does not match its shot timeline")
    if set(shot_to_island) != known_shot_ids:
        raise EDLRenderError("decode islands reference an unknown shot")
    if edl.shots[-1].transition_out != "hard_cut":
        raise EDLRenderError("final EDL shot must end with a hard_cut transition")
    _validate_deferred_audio(edl, known_shot_ids=known_shot_ids)
    _validate_sounds(edl, known_shot_ids=known_shot_ids)
    return islands


def _tool_cost(shot: CompiledShot) -> int:
    """What the tools of a shot add to its render, in plain shots."""
    treatment = shot.treatment
    cost = int(shot.transition_out == "whip")
    if treatment is not None:
        cost += (
            bool(treatment.zooms)
            + 2 * (treatment.look != "none")
            + bool(treatment.hold_frames)
            + bool(treatment.rewind_frames)
            + (treatment.picture is not None)
        )
    return cost


def _validate_treatment(shot: CompiledShot, *, fps: int) -> None:
    """The invariants the graph of the editing tools relies on."""
    treatment = shot.treatment
    if (shot.transition_out == "rewind") != bool(treatment and treatment.rewind_frames):
        raise EDLRenderError(f"shot {shot.shot_id} has no tape for its rewind")
    if treatment is None:
        return
    spoken = shot.spoken_out_frame - shot.timeline_in_frame
    visible = spoken + treatment.hold_frames
    if spoken < 1 or treatment.hold_frames < 0 or treatment.rewind_frames < 0:
        raise EDLRenderError(f"shot {shot.shot_id} has an invalid held picture")
    if treatment.look not in LOOKS:
        raise EDLRenderError(f"shot {shot.shot_id} has an unsupported look")
    ceiling = (MAX_SCALE_FACE + HOLD_DRIFT) + 1e-6
    starts = [zoom.at_frame for zoom in treatment.zooms]
    if (
        len(starts) > MAX_ZOOM_KEYS + 1
        or starts != sorted(set(starts))
        or any(
            not 0 <= zoom.at_frame < visible
            or zoom.ease_frames < 0
            or not (math.isfinite(zoom.start) and 1.0 <= zoom.start <= ceiling)
            or not (math.isfinite(zoom.target) and 1.0 <= zoom.target <= ceiling)
            for zoom in treatment.zooms
        )
    ):
        raise EDLRenderError(f"shot {shot.shot_id} has an invalid camera move")
    muted_until = 0
    for window in treatment.mutes:
        if not muted_until <= window.in_ms < window.out_ms <= math.ceil(spoken * 1000 / fps):
            raise EDLRenderError(f"shot {shot.shot_id} has an invalid muted window")
        muted_until = window.out_ms
    if len(treatment.labels) > MAX_LABELS or any(
        not 0 <= label.in_frame < label.out_frame <= visible
        or label_text(label.text) != label.text
        for label in treatment.labels
    ):
        raise EDLRenderError(f"shot {shot.shot_id} has an invalid label")
    picture = treatment.picture
    if picture is not None and not (
        picture.source_in_ms >= 0
        and picture.source_out_ms - picture.source_in_ms == math.ceil(spoken * 1000 / fps)
    ):
        raise EDLRenderError(f"shot {shot.shot_id} has invalid cutaway bounds")


def _validate_sounds(edl: CompiledEDL, *, known_shot_ids: set[str]) -> None:
    if sum(sound.kind != BLEEP for sound in edl.sounds) > MAX_SOUNDS:
        raise EDLRenderError("EDL exceeds the sound budget")
    for sound in edl.sounds:
        if (
            sound.kind not in SOUNDS | {BLEEP}
            or sound.shot_id not in known_shot_ids
            or not 0 <= sound.timeline_in_ms < edl.duration_ms
            or sound.duration_ms <= 0
            or sound.skip_ms < 0
        ):
            raise EDLRenderError("EDL has an invalid sound")


def _crop_moves(shot: CompiledShot) -> bool:
    track = shot.framing.track
    return len(track) > 1 or any(len(span.keys) > 1 for span in track)


def _center_expression(shot: CompiledShot, *, origin_ms: int) -> str:
    """The centre of the crop as FFmpeg reads it, where ``t`` is the time of a frame of
    the source, in seconds since ``origin_ms``."""
    track = shot.framing.track
    if not track:
        return _number(shot.framing.center_x)
    pieces = [piece for span in track for piece in glides(span.keys)]
    if len(track[0].keys) > 1:
        pieces.insert(0, Glide(-math.inf, pieces[0].a))

    def value(piece: Glide) -> str:
        if not (piece.b or piece.c or piece.d):
            return _number(piece.a)
        since = _number(piece.start - origin_ms / 1000)
        return (f"st(0,t-({since}));{_number(piece.a)}+ld(0)*({_number(piece.b)}"
                f"+ld(0)*({_number(piece.c)}+ld(0)*({_number(piece.d)})))")

    return piecewise(
        [value(piece) for piece in pieces],
        [f"lt(t,{_number(piece.start - origin_ms / 1000)})" for piece in pieces[1:]],
    )


def _simple_frame_filter(
    shot: CompiledShot, *, width: int, height: int, origin_ms: int = 0
) -> str:
    """Closed single-input framing filters.

    A crop that moves has to see the frames of the source, at their own time, in
    seconds since ``origin_ms``: see :func:`_center_expression`.

    ``fit_blur`` needs a split/overlay graph and is handled by
    :func:`_append_framing`. ``pip_proof`` cannot be represented honestly until
    the EDL carries an authorised proof asset, so it is rejected rather than
    silently rendered as a different effect.
    """
    mode = shot.framing.mode
    if mode == "source_safe":
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black"
        )
    if mode == "pip_proof":
        raise EDLRenderError("pip_proof requires an authorised visual insert asset")
    if mode == "fit_blur":
        raise EDLRenderError("fit_blur must be compiled through its split graph")

    center_x = _center_expression(shot, origin_ms=origin_ms)
    scale = _number(shot.framing.base_scale)
    if mode == "screen_focus":
        center_x = "0.5"
    exact = ""
    if _crop_moves(shot):
        # To the pixel: rounded to every other one, a slow glide shakes.
        center_x, exact = f"({center_x})", ":exact=1"
    return (
        f"scale=w='trunc({width}*{scale}/2)*2':h='trunc({height}*{scale}/2)*2':"
        f"force_original_aspect_ratio=increase,"
        f"crop={width}:{height}:x='max(0,min(iw-ow,iw*{center_x}-ow/2))':y='(ih-oh)/2'{exact}"
    )


def _region_crop_filter(region: FramingRegion) -> str:
    """Return the fixed, source-relative crop for a validated proof ROI.

    Even-pixel truncation keeps yuv420p output encodable.  Because both the
    origin and extent truncate inward, the crop cannot spill beyond the
    normalized in-frame ROI supplied by the evidence layer.
    """
    x = _number(region.x)
    y = _number(region.y)
    width = _number(region.width)
    height = _number(region.height)
    return (
        f"crop=w='trunc(iw*{width}/2)*2':h='trunc(ih*{height}/2)*2':"
        f"x='trunc(iw*{x}/2)*2':y='trunc(ih*{y}/2)*2'"
    )


def _append_screen_region_framing(
    lines: list[str],
    *,
    source_label: str,
    target_label: str,
    shot: CompiledShot,
    shot_index: int,
    width: int,
    height: int,
) -> None:
    """Compose a validated on-screen proof over a blurred source canvas.

    This intentionally does *not* use the old centre crop.  The proof region
    is cropped in source coordinates, scaled only with
    ``force_original_aspect_ratio=decrease`` and centred on a complete-frame
    blurred background.  It therefore preserves the evidence region even when
    it is wide (a browser, dashboard or receipt) in a vertical output.
    """
    assert shot.framing.screen_region is not None  # checked before lowering
    background = f"frame_{shot_index}_proof_bg"
    proof = f"frame_{shot_index}_proof_crop"
    blurred = f"frame_{shot_index}_proof_blurred"
    fitted = f"frame_{shot_index}_proof_fitted"
    lines.append(f"[{source_label}]split=2[{background}][{proof}]")
    lines.append(
        f"[{background}]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},boxblur=20:2[{blurred}]"
    )
    lines.append(
        f"[{proof}]{_region_crop_filter(shot.framing.screen_region)},"
        f"scale={width}:{height}:force_original_aspect_ratio=decrease[{fitted}]"
    )
    lines.append(
        f"[{blurred}][{fitted}]overlay=(W-w)/2:(H-h)/2,setsar=1[{target_label}]"
    )


def _append_framing(
    lines: list[str],
    *,
    source_label: str,
    target_label: str,
    shot: CompiledShot,
    shot_index: int,
    width: int,
    height: int,
) -> None:
    """Render a framing preset, including the real fit+blur composition."""
    if shot.framing.mode == "screen_focus" and shot.framing.screen_region is not None:
        _append_screen_region_framing(
            lines,
            source_label=source_label,
            target_label=target_label,
            shot=shot,
            shot_index=shot_index,
            width=width,
            height=height,
        )
        return
    if shot.framing.mode != "fit_blur":
        lines.append(
            f"[{source_label}]"
            f"{_simple_frame_filter(shot, width=width, height=height)}"
            f"[{target_label}]"
        )
        return

    background = f"frame_{shot_index}_bg"
    foreground = f"frame_{shot_index}_fg"
    blurred = f"frame_{shot_index}_blurred"
    fitted = f"frame_{shot_index}_fitted"
    lines.append(f"[{source_label}]split=2[{background}][{foreground}]")
    lines.append(
        f"[{background}]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},boxblur=20:2[{blurred}]"
    )
    lines.append(
        f"[{foreground}]scale={width}:{height}:force_original_aspect_ratio=decrease"
        f"[{fitted}]"
    )
    lines.append(
        f"[{blurred}][{fitted}]overlay=(W-w)/2:(H-h)/2,setsar=1[{target_label}]"
    )


def _split_effect(
    lines: list[str],
    *,
    source_label: str,
    target_label: str,
    prefix: str,
    start_frame: int,
    end_frame: int,
    shot_frames: int,
    fps: int,
    effect_filter: str,
) -> None:
    """Apply an effect only within an output-time interval without re-timing."""
    pieces: list[tuple[int, int, str, str | None]] = []
    if start_frame > 0:
        pieces.append((0, start_frame, f"{prefix}_pre", None))
    pieces.append((start_frame, end_frame, f"{prefix}_mid", effect_filter))
    if end_frame < shot_frames:
        pieces.append((end_frame, shot_frames, f"{prefix}_post", None))

    split_labels = "".join(f"[{name}_in]" for _, _, name, _ in pieces)
    lines.append(f"[{source_label}]split={len(pieces)}{split_labels}")
    output_labels: list[str] = []
    for piece_start, piece_end, name, piece_filter in pieces:
        output = f"{name}_out"
        chain = (
            f"[{name}_in]trim=start_frame={piece_start}:"
            f"end_frame={piece_end},setpts=N/({fps}*TB)"
        )
        if piece_filter:
            chain += f",{piece_filter}"
        chain += ",setsar=1"
        lines.append(f"{chain}[{output}]")
        output_labels.append(f"[{output}]")
    if len(output_labels) == 1:
        lines.append(f"{output_labels[0]}null[{target_label}]")
    else:
        lines.append(
            "".join(output_labels)
            + f"concat=n={len(output_labels)}:v=1:a=0[{target_label}]"
        )


def _freeze_effect(
    lines: list[str],
    *,
    source_label: str,
    target_label: str,
    prefix: str,
    start_frame: int,
    end_frame: int,
    shot_frames: int,
    fps: int,
) -> None:
    """Freeze a moment while preserving the compiled shot's exact duration.

    The hold replaces source material after the sampled frame.  This is the
    only duration-conserving implementation without asking the EDL compiler to
    reserve extra source time for a freeze.
    """
    hold_frames = end_frame - start_frame
    hold = _number(hold_frames / fps)
    pieces: list[tuple[str, str]] = []
    split_names: list[str] = []
    if start_frame > 0:
        split_names.append(f"{prefix}_pre_in")
    split_names.append(f"{prefix}_frame_in")
    if end_frame < shot_frames:
        split_names.append(f"{prefix}_post_in")
    lines.append(
        f"[{source_label}]split={len(split_names)}"
        + "".join(f"[{name}]" for name in split_names)
    )
    if start_frame > 0:
        lines.append(
            f"[{prefix}_pre_in]trim=start_frame=0:end_frame={start_frame},"
            f"setpts=N/({fps}*TB),setsar=1[{prefix}_pre_out]"
        )
        pieces.append((f"{prefix}_pre_out", "pre"))
    lines.append(
        f"[{prefix}_frame_in]trim=start_frame={start_frame}:"
        f"end_frame={start_frame + 1},setpts=N/({fps}*TB),"
        f"tpad=stop_mode=clone:stop_duration={hold},trim=end_frame={hold_frames},"
        f"setpts=N/({fps}*TB),setsar=1[{prefix}_frame_out]"
    )
    pieces.append((f"{prefix}_frame_out", "frame"))
    if end_frame < shot_frames:
        lines.append(
            f"[{prefix}_post_in]trim=start_frame={end_frame}:"
            f"end_frame={shot_frames},setpts=N/({fps}*TB),"
            f"setsar=1[{prefix}_post_out]"
        )
        pieces.append((f"{prefix}_post_out", "post"))
    labels = "".join(f"[{label}]" for label, _ in pieces)
    if len(pieces) == 1:
        lines.append(f"{labels}null[{target_label}]")
    else:
        lines.append(f"{labels}concat=n={len(pieces)}:v=1:a=0[{target_label}]")


def _effect_filter(kind: str, *, intensity: float, width: int, height: int, fps: int) -> str:
    if kind == "punch_in":
        zoom = _number(1.04 + intensity * 0.16)
        return (
            f"scale=w='trunc(iw*{zoom}/2)*2':h='trunc(ih*{zoom}/2)*2',"
            f"crop={width}:{height}:x='(iw-ow)/2':y='(ih-oh)/2'"
        )
    if kind == "zoom_out":
        start_zoom = _number(1.04 + intensity * 0.16)
        decrement = _number(0.001 + intensity * 0.005)
        return (
            f"zoompan=z='if(eq(on,0),{start_zoom},max(1.0,zoom-{decrement}))':"
            f"d=1:s={width}x{height}:fps={fps}"
        )
    if kind == "flash":
        alpha = _number(0.15 + intensity * 0.55)
        return (
            f"drawbox=x=0:y=0:w=iw:h=ih:color=white@{alpha}:t=fill,"
            "format=yuv420p"
        )
    if kind == "shake":
        pixels = _number(2 + intensity * 10)
        return (
            "scale=w='trunc(iw*1.05/2)*2':h='trunc(ih*1.05/2)*2',"
            f"crop={width}:{height}:x='(iw-ow)/2+{pixels}*sin(t*35)':"
            f"y='(ih-oh)/2+{pixels}*sin(t*29)'"
        )
    if kind == "blur":
        radius = _number(1 + intensity * 5)
        return f"boxblur=luma_radius={radius}:luma_power=1"
    if kind == "color_pop":
        contrast = _number(1.03 + intensity * 0.22)
        saturation = _number(1.05 + intensity * 0.75)
        return f"eq=contrast={contrast}:saturation={saturation}"
    if kind == "speed_ramp":
        raise EDLRenderError(
            "speed_ramp needs explicit source reservation/keyframes and is not renderable yet"
        )
    raise EDLRenderError(f"unsupported compiled effect {kind!r}")


def _apply_effects(
    lines: list[str],
    *,
    shot: CompiledShot,
    shot_index: int,
    source_label: str,
    transcript: Transcript,
    width: int,
    height: int,
    fps: int,
) -> tuple[str, list[RenderedEffect]]:
    current = source_label
    rendered: list[RenderedEffect] = []
    shot_frames = shot.timeline_out_frame - shot.timeline_in_frame
    for index, effect in enumerate(shot.effects):
        start_absolute_frame = _effect_timeline_frame(
            effect,
            shot=shot,
            transcript=transcript,
        )
        start_relative_frame = max(
            0,
            start_absolute_frame - shot.timeline_in_frame,
        )
        duration_frames = max(1, round(effect.duration_ms * fps / 1000))
        end_relative_frame = min(shot_frames, start_relative_frame + duration_frames)
        if end_relative_frame <= start_relative_frame:
            continue
        # Never put an LLM-visible shot ID in an FFmpeg stream label.  The EDL
        # compiler validates it, but numeric labels keep this layer standalone
        # safe even if FFmpeg's label grammar changes.
        target = f"v_fx_{shot_index}_{index}"
        prefix = f"fx_{shot_index}_{index}"
        if effect.kind == "freeze":
            _freeze_effect(
                lines,
                source_label=current,
                target_label=target,
                prefix=prefix,
                start_frame=start_relative_frame,
                end_frame=end_relative_frame,
                shot_frames=shot_frames,
                fps=fps,
            )
        else:
            _split_effect(
                lines,
                source_label=current,
                target_label=target,
                prefix=prefix,
                start_frame=start_relative_frame,
                end_frame=end_relative_frame,
                shot_frames=shot_frames,
                fps=fps,
                effect_filter=_effect_filter(
                    effect.kind,
                    intensity=effect.intensity,
                    width=width,
                    height=height,
                    fps=fps,
                ),
            )
        rendered.append(
            RenderedEffect(
                shot_id=shot.shot_id,
                kind=effect.kind,
                timeline_in_ms=round(
                    (shot.timeline_in_frame + start_relative_frame) * 1000 / fps
                ),
                timeline_out_ms=round(
                    (shot.timeline_in_frame + end_relative_frame) * 1000 / fps
                ),
                timeline_in_frame=shot.timeline_in_frame + start_relative_frame,
                timeline_out_frame=shot.timeline_in_frame + end_relative_frame,
                intensity=effect.intensity,
            )
        )
        current = target
    return current, rendered


def _apply_transitions(
    lines: list[str], *, edl: CompiledEDL, source_label: str
) -> tuple[str, list[RenderedTransition]]:
    """Realise closed transitions without overlapping or changing the EDL time.

    The current V2 compiler describes butt edits.  This gives the three visual
    transitions a brief treatment over that exact cut rather than adding an
    xfade overlap that would silently shorten a user-approved timeline.
    """
    current = source_label
    rendered: list[RenderedTransition] = []
    for index, (outgoing, incoming) in enumerate(zip(edl.shots, edl.shots[1:], strict=False)):
        kind = outgoing.transition_out
        cut_ms = outgoing.timeline_out_ms
        rendered.append(
            RenderedTransition(
                from_shot_id=outgoing.shot_id,
                to_shot_id=incoming.shot_id,
                kind=kind,
                timeline_at_ms=cut_ms,
            )
        )
        target = f"v_transition_{index}"
        if kind in {"hard_cut", "time_jump"}:
            # Concat already implements a frame-accurate butt cut.
            continue
        if kind in {"white_dip", "flash", "whip", "rewind"}:
            # Baked into the shots before concat (see compile_ffmpeg_render_plan).
            continue
        if kind == "reveal":
            cut_frame = outgoing.timeline_out_frame
            fade_frames = min(
                max(1, round(edl.fps * 0.09)),
                cut_frame,
                edl.duration_frames - cut_frame,
            )
            if fade_frames <= 0:
                continue
            # A fade-to-black at both sides of the cut produced a visible
            # black flash in short-form playback.  Keep the incoming image
            # visible and reveal it with a three-frame exposure/contrast ramp.
            # The expression is evaluated on the authoritative output PTS, so
            # this remains duration- and frame-preserving without an overlap.
            start = _number(cut_frame / edl.fps)
            duration = _number(fade_frames / edl.fps)
            progress = f"(t-{start})/{duration}"
            active = f"between(t,{start},{_number((cut_frame + fade_frames) / edl.fps)})"
            lines.append(
                f"[{current}]eq="
                f"brightness='if({active},-0.12*(1-{progress}),0)':"
                f"contrast='if({active},1.12-0.12*{progress},1)':"
                f"eval=frame[{target}]"
            )
        elif kind == "contrast":
            start = _seconds(max(0, cut_ms - 80))
            end = _seconds(min(edl.duration_ms, cut_ms + 80))
            lines.append(
                f"[{current}]eq=contrast=1.18:saturation=1.12:"
                f"enable='between(t,{start},{end})'[{target}]"
            )
        elif kind == "hard_impact":
            start = _seconds(max(0, cut_ms - 33))
            end = _seconds(min(edl.duration_ms, cut_ms + 33))
            lines.append(
                f"[{current}]drawbox=x=0:y=0:w=iw:h=ih:color=white@0.45:t=fill:"
                f"enable='between(t,{start},{end})'[{target}]"
            )
        else:
            raise EDLRenderError(f"unsupported compiled transition {kind!r}")
        current = target
    return current, rendered


def _shot_timing(shot: CompiledShot, fps: int, *, pace: float = 1.0) -> str:
    # A cutaway runs in real time, whatever the speed of the voice over it, or slower
    # when its picture is too short.
    cutaway = shot.treatment is not None and shot.treatment.picture is not None
    speed = pace if cutaway else shot.speed
    clock = "PTS-STARTPTS" if cutaway and pace == 1 else f"(PTS-STARTPTS)/{_number(speed)}"
    return f"setpts={clock},fps={fps}"


# Where the light of a face is read: its width and height, and how far under the eyes,
# as shares of the picture. The nose and the cheeks, of a close-up as of a wide shot.
_FACE_LIGHT = (0.16, 0.09, 0.03)
# Side of the grey squares the frames of a shot are compared on.
COMPARED_SIDE = 120


def shot_probe_graph(shot: CompiledShot, *, fps: int, origin_ms: int) -> str:
    """The frames of a shot as the render times and frames them, small, from
    ``origin_ms`` on. ``[measured]`` prints for each one how much it differs from the one
    before it and how bright it is; ``[compared]`` gives them as grey squares.

    A look also needs the light of the face, printed apart, where the eyes were measured.
    """
    steps = [_shot_timing(shot, fps), "scale=320:-2"]
    if shot.framing.mode in {"locked_face", "follow_primary_face"}:
        steps[1] = _simple_frame_filter(shot, width=180, height=320, origin_ms=origin_ms)
        if _crop_moves(shot):  # it reads the time of the frames of the source
            steps.reverse()
    printed = "metadata=mode=print:file=-:direct=1"
    measures = ["scdet=threshold=100", "signalstats", printed]
    if shot.framing.track and shot.treatment is not None and shot.treatment.look != "none":
        shown = shot.treatment.picture or shot
        speed = 1.0 if shot.treatment.picture else shot.speed
        lead = round((shown.source_in_ms - origin_ms) * fps / 1000 / speed)
        eyes = _zoom_anchors(shot, source_aspect=None, canvas=1, fps=fps)
        before = [f"lt(n,{lead + place.from_frame})" for place in eyes[1:]]
        width, height, under = _FACE_LIGHT
        left = piecewise([_number(place.x - width / 2) for place in eyes], before)
        top = piecewise([_number(place.y + under - height / 2) for place in eyes], before)
        measures += [
            f"crop=iw*{width}:ih*{height}:'iw*({left})':'ih*({top})'",
            "signalstats", "metadata=mode=add:key=part:value=face", printed,
        ]
    return (
        f"[0:v:0]{','.join(steps)},split=2[shown][small];[shown]{','.join(measures)}[measured];"
        f"[small]scale={COMPARED_SIDE}:{COMPARED_SIDE}:flags=area,format=gray[compared]"
    )


def _zoom_anchors(
    shot: CompiledShot, *, source_aspect: float | None, canvas: float, fps: int
) -> tuple[ZoomAnchor, ...]:
    """The point of the output frame a camera move turns around: the face.

    Measured eyes come with the way of the crop, one point for each jump. Otherwise the
    face is where the crop was centred, and the eyes at their usual height.
    """
    if shot.framing.track:
        picture = shot.treatment.picture if shot.treatment else None
        # Within a frame of the jump of the crop: the frames of the source are not known
        # here, and nobody sees a zoom turn around the wrong point for so long.
        per_ms = fps / 1000 / (1.0 if picture else shot.speed)
        frames = [
            max(0, round((span.keys[0][0] - (picture or shot).source_in_ms) * per_ms))
            for span in shot.framing.track
        ]
        # A picture held after the last word stays as it is, whatever came next.
        shown = shot.spoken_out_frame - shot.timeline_in_frame
        return tuple(
            ZoomAnchor(frame, *span.eyes)
            for index, (frame, span) in enumerate(zip(frames, shot.framing.track, strict=True))
            if index == 0 or frame < shown
        )
    if shot.framing.mode not in {"locked_face", "follow_primary_face"}:
        return (ZoomAnchor(0, shot.framing.center_x, ANCHOR_Y_WIDE),)
    if source_aspect is None or source_aspect <= canvas:
        return (ZoomAnchor(0, 0.5, ANCHOR_Y_FACE),)
    # The crop follows the face until it meets the edge of the source.
    seen = canvas / (source_aspect * shot.framing.base_scale)
    left = min(max(0.0, shot.framing.center_x - seen / 2), 1 - seen)
    x = min(1.0, max(0.0, (shot.framing.center_x - left) / seen))
    return (ZoomAnchor(0, x, ANCHOR_Y_FACE),)


def _passages(edl: CompiledEDL, shot_to_island: Mapping[str, str]) -> dict[str, list[CompiledShot]]:
    """The shots that speak in one breath, by the first of them. Read in one piece, the
    voice crosses their cuts as it does in the source."""
    passages: dict[str, list[CompiledShot]] = {}
    current: list[CompiledShot] = []
    for shot in edl.shots:
        together = shot.carries_on and (
            shot_to_island[shot.shot_id] == shot_to_island[current[-1].shot_id]
        )
        if not together:
            current = passages[shot.shot_id] = []
        current.append(shot)
    return passages


def compile_ffmpeg_render_plan(
    edl: CompiledEDL,
    transcript: Transcript,
    *,
    source_has_audio: bool = True,
    source_aspect: float | None = None,
    pictures: Mapping[str, ShotPictures] | None = None,
) -> FFmpegRenderPlan:
    """Lower a validated EDL into an island-aware, source-audio FFmpeg graph.

    This function is deterministic: the same EDL/transcript returns byte-for-
    byte identical graph text.  It does not call FFmpeg and never resolves an
    external asset ID to a filesystem path. ``source_aspect`` (width / height)
    tells a zoom where the face of a crop held at the frame edge really is, and
    ``pictures`` what was measured on the frames of each shot (see
    ``shot_pictures.py``).
    """
    if not transcript.words:
        raise EDLRenderError("a transcript is required for word-timed effects")
    islands = _validate_edl(edl, transcript)
    measured = {
        shot.shot_id: (pictures or {}).get(shot.shot_id, ShotPictures()) for shot in edl.shots}

    inputs = tuple(
        DecodeIslandInput(
            island_id=island.island_id,
            input_index=index,
            source_in_ms=island.source_in_ms,
            source_out_ms=island.source_out_ms,
        )
        for index, island in enumerate(edl.decode_islands)
    )
    input_by_island = {item.island_id: item for item in inputs}
    # A cutaway is decoded on its own: its pictures are elsewhere in the source.
    cutaways: dict[str, DecodeIslandInput] = {}
    for shot_index, shot in enumerate(edl.shots):
        if shot.treatment is not None and shot.treatment.picture is not None:
            window, seen = shot.treatment.picture, measured[shot.shot_id]
            starts_at = window.source_in_ms + seen.slide_ms
            cutaways[shot.shot_id] = DecodeIslandInput(
                island_id=f"picture_{shot_index:02d}",
                input_index=len(inputs) + len(cutaways),
                source_in_ms=starts_at,
                source_out_ms=starts_at + math.ceil(
                    (window.source_out_ms - window.source_in_ms) * seen.pace),
            )
    inputs += tuple(cutaways.values())
    shot_to_island = {
        shot_id: island.island_id for island in edl.decode_islands for shot_id in island.shot_ids
    }
    passages = _passages(edl, shot_to_island)

    lines: list[str] = []
    # The dialogue has openings of the source and a chain of its own.
    sound_inputs: list[DecodeIslandInput] = []
    sound_heads: list[str] = []
    heads: set[str] = set()
    audio_lines: list[str] = []
    video_source_by_shot: dict[str, str] = {}
    audio_source_by_shot: dict[str, str] = {}
    # Each accurately sought island is decoded exactly once.  Split that
    # decoded stream into the EDL occurrences that reuse it; referencing one
    # input label repeatedly is invalid for a complex filtergraph.
    for island in edl.decode_islands:
        input_spec = input_by_island[island.island_id]
        ordered_shot_ids = tuple(
            shot.shot_id for shot in edl.shots if shot_to_island[shot.shot_id] == island.island_id
        )
        seen_shot_ids = tuple(item for item in ordered_shot_ids if item not in cutaways)
        video_labels = tuple(
            f"island_{input_spec.input_index}_v_{index}"
            for index in range(len(seen_shot_ids))
        )
        if len(video_labels) == 1:
            lines.append(f"[{input_spec.input_index}:v]null[{video_labels[0]}]")
        elif video_labels:
            labels = "".join(f"[{label}]" for label in video_labels)
            lines.append(f"[{input_spec.input_index}:v]split={len(video_labels)}{labels}")
        video_source_by_shot.update(dict(zip(seen_shot_ids, video_labels, strict=True)))

        if source_has_audio:
            heard_shot_ids = tuple(item for item in ordered_shot_ids if item in passages)
            audio_labels = tuple(
                f"island_{input_spec.input_index}_a_{index}"
                for index in range(len(heard_shot_ids))
            )
            if len(audio_labels) == 1:
                head = f"anull[{audio_labels[0]}]"
            else:
                labels = "".join(f"[{label}]" for label in audio_labels)
                head = f"asplit={len(audio_labels)}{labels}"
            audio_line = f"[{input_spec.input_index}:a]{head}"
            lines.append(audio_line)
            heads.add(audio_line)
            sound_inputs.append(input_spec)
            sound_heads.append(head)
            audio_source_by_shot.update(dict(zip(heard_shot_ids, audio_labels, strict=True)))

    rendered_shots: list[RenderedShot] = []
    rendered_effects: list[RenderedEffect] = []
    video_concat_inputs: list[str] = []
    audio_concat_inputs: list[str] = []
    fades = joint_fades(edl, transcript)
    for shot_index, shot in enumerate(edl.shots):
        island = islands[shot_to_island[shot.shot_id]]
        input_spec = input_by_island[island.island_id]
        offset_in = shot.source_in_ms - island.source_in_ms
        offset_out = shot.source_out_ms - island.source_in_ms
        raw_video = f"v_raw_{shot_index}"
        framed_video = f"v_frame_{shot_index}"
        base_audio = f"a_base_{shot_index}"
        shot_frames = shot.timeline_out_frame - shot.timeline_in_frame
        seen = measured[shot.shot_id]
        timing = _shot_timing(shot, edl.fps, pace=seen.pace) + without_leftovers(
            seen, frames=shot.spoken_out_frame - shot.timeline_in_frame, fps=edl.fps)
        if shot.shot_id in cutaways:
            cutaway = cutaways[shot.shot_id]
            source, origin_ms, taken = f"{cutaway.input_index}:v", cutaway.source_in_ms, ""
        else:
            source, origin_ms = video_source_by_shot[shot.shot_id], island.source_in_ms
            taken = f"trim=start={_seconds(offset_in)}:end={_seconds(offset_out)},"
        if _crop_moves(shot):
            # On the frames of the source, before any is dropped or doubled: the crop
            # jumps on the very frame where the source cuts.
            framed = _simple_frame_filter(
                shot, width=edl.width, height=edl.height, origin_ms=origin_ms
            )
            lines.append(f"[{source}]{taken}{framed},{timing}[{framed_video}]")
        else:
            lines.append(f"[{source}]{taken}{timing}[{raw_video}]")
            _append_framing(
                lines,
                source_label=raw_video,
                target_label=framed_video,
                shot=shot,
                shot_index=shot_index,
                width=edl.width,
                height=edl.height,
            )
        passage = passages.get(shot.shot_id)
        if passage is not None:
            last = passage[-1]
            passage_out = last.source_out_ms - island.source_in_ms
            heard_seconds = _number((last.timeline_out_frame - shot.timeline_in_frame) / edl.fps)
            last_index = shot_index + len(passage) - 1
            joint_audio = ""
            if shot_index > 0 and fades[shot_index - 1].in_ms:
                joint_audio += (
                    f",afade=t=in:st=0:d={_number(fades[shot_index - 1].in_ms / 1000)}"
                )
            if last_index < len(edl.shots) - 1 and fades[last_index].out_ms:
                fade_out = fades[last_index].out_ms / 1000
                spoken_frames = last.spoken_out_frame - shot.timeline_in_frame
                fade_start = max(0.0, spoken_frames / edl.fps - fade_out)
                joint_audio += (
                    f",afade=t=out:st={_number(fade_start)}:d={_number(fade_out)}"
                )
            mutes = [
                replace(window, in_ms=window.in_ms + late, out_ms=window.out_ms + late)
                for item in passage if item.treatment is not None
                for late in [item.timeline_in_ms - shot.timeline_in_ms]
                for window in item.treatment.mutes
            ]
            if mutes:
                joint_audio += f",{mute_filter(mutes)}"
            if source_has_audio:
                audio_line = (
                    f"[{audio_source_by_shot[shot.shot_id]}]"
                    f"atrim=start={_seconds(offset_in)}:end={_seconds(passage_out)},"
                    f"asetpts=PTS-STARTPTS,atempo={_number(shot.speed)},aresample=48000,"
                    f"aformat=sample_rates=48000:channel_layouts=stereo,"
                    f"apad=pad_dur={heard_seconds},atrim=duration={heard_seconds},"
                    f"asetpts=PTS-STARTPTS{joint_audio}[{base_audio}]"
                )
            else:
                audio_line = (
                    "anullsrc=r=48000:cl=stereo,"
                    f"atrim=duration={heard_seconds},asetpts=PTS-STARTPTS[{base_audio}]"
                )
            lines.append(audio_line)
            audio_lines.append(audio_line)
            audio_concat_inputs.append(f"[{base_audio}]")
        video_label, effect_records = _apply_effects(
            lines,
            shot=shot,
            shot_index=shot_index,
            source_label=framed_video,
            transcript=transcript,
            width=edl.width,
            height=edl.height,
            fps=edl.fps,
        )
        rendered_effects.extend(effect_records)
        entering = edl.shots[shot_index - 1].transition_out if shot_index else "hard_cut"
        if shot.treatment is not None or {entering, shot.transition_out} & {"flash", "whip"}:
            video_label = append_treated_pictures(
                lines,
                source_label=video_label,
                shot_index=shot_index,
                treatment=shot.treatment,
                shot_frames=shot_frames,
                entering=entering,
                leaving=shot.transition_out,
                fps=edl.fps,
                width=edl.width,
                height=edl.height,
                anchors=seen.own_anchors(_zoom_anchors(
                    shot, source_aspect=source_aspect, canvas=edl.width / edl.height, fps=edl.fps
                )),
                light=seen.light,
            )
        normalized_video = f"v_shot_{shot_index}"
        dips = ""
        if shot_index > 0 and edl.shots[shot_index - 1].transition_out == "white_dip":
            dips += f",fade=t=in:s=0:n={_white_dip_frames(edl, shot)}:color=white"
        if shot.transition_out == "white_dip" and shot_index < len(edl.shots) - 1:
            dip = _white_dip_frames(edl, shot)
            dips += f",fade=t=out:s={shot_frames - dip}:n={dip}:color=white"
        lines.append(
            f"[{video_label}]tpad=stop_mode=clone:stop_duration=0.100,"
            f"trim=end_frame={shot_frames},setpts=N/({edl.fps}*TB),setsar=1{dips}"
            f"[{normalized_video}]"
        )
        video_concat_inputs.append(f"[{normalized_video}]")
        rendered_shots.append(
            RenderedShot(
                shot_id=shot.shot_id,
                island_id=island.island_id,
                input_index=input_spec.input_index,
                island_offset_in_ms=offset_in,
                island_offset_out_ms=offset_out,
                timeline_in_ms=shot.timeline_in_ms,
                timeline_out_ms=shot.timeline_out_ms,
            )
        )

    lines.append(
        "".join(video_concat_inputs)
        + f"concat=n={len(edl.shots)}:v=1:a=0[v_concat]"
    )
    if len(audio_concat_inputs) == 1:
        audio_line = f"{audio_concat_inputs[0]}anull[a_concat]"
    else:
        # Joint fades are already applied per shot: a plain butt join keeps
        # every shot at its exact EDL length.
        audio_line = (
            "".join(audio_concat_inputs)
            + f"concat=n={len(audio_concat_inputs)}:v=0:a=1[a_concat]"
        )
    lines.append(audio_line)
    audio_lines.append(audio_line)
    transitioned_video, transitions = _apply_transitions(
        lines, edl=edl, source_label="v_concat"
    )
    duration = _number(edl.duration_frames / edl.fps)
    # FFmpeg rounds a frame count after speed changes.  Pad a single safe
    # margin, then trim both streams back to the compiler's authoritative EDL.
    lines.append(
        f"[{transitioned_video}]tpad=stop_mode=clone:stop_duration=0.100,"
        f"trim=end_frame={edl.duration_frames},setpts=N/({edl.fps}*TB)[v_dialogue]"
    )
    audio_line = (
        f"[a_concat]apad=pad_dur={duration},atrim=duration={duration},"
        "asetpts=PTS-STARTPTS[a_dialogue]"
    )
    lines.append(audio_line)
    audio_lines.append(audio_line)
    limitations = (
        "Music and SFX catalogue IDs are deferred until a trusted asset resolver provides paths.",
        "pip_proof is rejected until the EDL carries an authorised visual insert asset.",
        "follow_primary_face is a static crop when no face was measured.",
        "speed_ramp is rejected until the EDL reserves source time and keyframes explicitly.",
    )
    return FFmpegRenderPlan(
        inputs=inputs,
        shots=tuple(rendered_shots),
        effects=tuple(rendered_effects),
        transitions=tuple(transitions),
        filter_complex=";".join(lines),
        video_filter_complex=";".join(
            line for line in lines if line not in heads and line not in audio_lines),
        sound_inputs=tuple(sound_inputs),
        sound_heads=tuple(sound_heads),
        sound_chain=";".join(audio_lines),
        video_label="v_dialogue",
        audio_label="a_dialogue",
        duration_ms=edl.duration_ms,
        fps=edl.fps,
        width=edl.width,
        height=edl.height,
        requires_source_audio=source_has_audio,
        joint_fades=fades if source_has_audio else (),
        deferred_music_asset_ids=tuple(track.asset_id for track in edl.music),
        deferred_sfx_asset_ids=tuple(cue.asset_id for cue in edl.sfx),
        limitations=limitations,
    )
