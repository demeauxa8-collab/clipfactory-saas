"""What a clipper does by hand in a timeline editor, as closed operations.

The AI editor says what one shot needs: a camera move on a word, a held breath,
a bleeped word, a label, a sound. It names words of the shot and values from
closed lists, nothing else. This module checks the request and resolves it to
frames of the shot's own clock; ``edl.py`` puts them on the timeline,
``edl_render.py`` draws them and ``audio_render_plan.py`` plays them.

A request that cannot be honoured exactly raises ``TreatmentRejected`` with one
code of ``REJECTIONS``. The only thing ever left out is a sound that would crowd
another one: the voice comes first, and what was left out is recorded.
"""

from __future__ import annotations

import itertools
import math
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

LOOKS = frozenset({"none", "mono", "memory"})
TRANSITIONS = frozenset({"hard_cut", "flash", "whip", "rewind", "white_dip"})
SOUNDS = frozenset({"whoosh", "impact", "riser", "rewind", "pop", "shutter", "heartbeat"})
BLEEP = "bleep"  # carried by a muted word, never asked for

# Camera moves. A cut or a punch lands on a word; a push is a slow camera move.
# Past 1.12 a wide shot loses its sides and a source caption its first letters.
PUNCH_EASE_MS = (80, 300)
PUSH_EASE_MS = (600, 8_000)
MAX_SCALE_FACE = 1.30
MAX_SCALE_WIDE = 1.12
MAX_ZOOM_KEYS = 8
MIN_ZOOM_KEY_GAP_MS = 200  # shorter than this, a new scale reads as a glitch

# The suspended second: the picture keeps drifting in while it is frozen.
HOLD_MS = (200, 1_200)
HOLD_DRIFT = 0.04
HEARTBEAT_HOLD_MS = 500
HEARTBEAT_DELAY_MS = 100

SPEED = (0.9, 1.3)  # outside, the voice stops sounding like its owner

MAX_LABELS = 3
LABEL_MAX_CHARS = 28
LABEL_MS = (600, 4_000)
LABEL_READING_MS_PER_CHAR = 40
LABEL_MIN_READING_MS = 600

# ASR clocks are coarse at word joins: the voice is cut a little wider than the
# word so that no consonant of it is left.
MUTE_GUARD_BEFORE_MS = 50
MUTE_GUARD_AFTER_MS = 70
MUTE_JOIN_MS = 120  # two muted words this close share one bleep
MAX_MUTE_MS = 2_500

WHIP_FRAMES = 4  # on each side of the cut
REWIND_MS = 400  # inserted after the shot: a rewind never covers speech

# Sounds. Where the ear places each one: a riser by its start (it ends dead on
# its word), a whoosh by its loudest point, the others by their attack.
WHOOSH_PEAK = 0.43
MIN_RISER_MS = 600  # a rise shorter than that is just a noise before the word
MIN_SOUND_GAP_MS = 250
SECONDS_PER_SOUND = 3.5
MAX_SOUNDS = 10
MAX_SOUNDS_PER_SHOT = 4
SOUND_IMPORTANCE = ("rewind", "impact", "riser", "heartbeat", "whoosh", "shutter", "pop")

REJECTIONS = frozenset({
    "malformed", "speed", "look",
    "transition", "transition_on_last_shot", "shot_too_short_for_transition",
    "hold_duration", "hold_on_last_shot",
    "zoom_word", "zoom_scale", "zoom_ease", "zoom_order", "zoom_keys_too_close",
    "too_many_zooms",
    "muted_word", "muted_every_word", "muted_too_long", "muted_on_source_captions",
    "emphasis_word", "emphasis_on_muted_word", "emphasis_on_source_captions",
    "label_word", "label_text", "label_duration", "label_too_short_to_read",
    "label_overlap", "label_under_hook", "label_on_source_captions", "too_many_labels",
    "sound_word", "sound_kind", "riser_without_room", "too_many_sounds",
    "sound_pack_unavailable",
    "picture_bounds", "picture_is_the_voice",
})


class TreatmentRejected(ValueError):
    """The edit asks for something the renderer cannot do as asked."""

    def __init__(self, code: str, *, shot_index: int | None = None) -> None:
        if code not in REJECTIONS:
            raise AssertionError(f"unknown treatment rejection {code!r}")
        super().__init__(code)
        self.code = code
        self.shot_index = shot_index


@contextmanager
def treating_shot(index: int) -> Iterator[None]:
    """Names the shot in any refusal raised while working on it."""
    try:
        yield
    except TreatmentRejected as exc:
        raise TreatmentRejected(exc.code, shot_index=index) from exc


# --- what the editor asks for ---------------------------------------------------


@dataclass(frozen=True)
class ZoomKey:
    """The camera reaches ``scale`` from this word on, and stays until the next key.

    One word can carry two keys, a jump (cut or punch) then a slow push: the
    picture lands on a scale and drifts from there.
    """

    at_word_id: int
    scale: float  # 1.0 to 1.30, on top of the framing
    ease_ms: int = 0  # 0 = cut on the word, 80-300 = punch, 600-8000 = slow push


@dataclass(frozen=True)
class ShotLabel:
    """A short text above the captions. It leaves with its shot."""

    text: str
    at_word_id: int
    duration_ms: int = 1_600


@dataclass(frozen=True)
class ShotSound:
    """A sound on a word. A riser stops dead on it, the others start there."""

    kind: str
    at_word_id: int


@dataclass(frozen=True)
class ShotTreatment:
    """Everything one shot gets beyond its words, its framing and its captions."""

    zooms: tuple[ZoomKey, ...] = ()
    look: str = "none"
    hold_ms: int = 0
    muted_word_ids: tuple[int, ...] = ()
    transition_out: str | None = None  # None keeps the joint already chosen
    speed: float = 1.0
    labels: tuple[ShotLabel, ...] = ()
    sounds: tuple[ShotSound, ...] = ()
    emphasis_word_ids: tuple[int, ...] = ()
    picture_from_ms: int | None = None


# --- what the renderer gets -----------------------------------------------------


@dataclass(frozen=True)
class WordSpan:
    """One word on the clock of its shot."""

    word_id: int
    in_frame: int
    out_frame: int
    in_ms: float
    out_ms: float


@dataclass(frozen=True)
class CompiledZoom:
    """From ``start`` to ``target`` over ``ease_frames``, on the shot's frames."""

    at_frame: int
    ease_frames: int
    start: float
    target: float


@dataclass(frozen=True)
class MuteWindow:
    word_ids: tuple[int, ...]
    in_ms: int
    out_ms: int


@dataclass(frozen=True)
class CompiledLabel:
    text: str
    in_frame: int
    out_frame: int


@dataclass(frozen=True)
class PictureWindow:
    """Pictures taken elsewhere in the source, under the voice of the shot."""

    source_in_ms: int
    source_out_ms: int


@dataclass(frozen=True)
class CompiledTreatment:
    """One shot's treatment on its own frames: the spoken part, then the tail."""

    hold_frames: int = 0
    rewind_frames: int = 0
    zooms: tuple[CompiledZoom, ...] = ()
    look: str = "none"
    mutes: tuple[MuteWindow, ...] = ()
    labels: tuple[CompiledLabel, ...] = ()
    emphasis_word_ids: tuple[int, ...] = ()
    picture: PictureWindow | None = None

    @property
    def tail_frames(self) -> int:
        return self.hold_frames + self.rewind_frames

    @property
    def muted_word_ids(self) -> frozenset[int]:
        return frozenset(word_id for window in self.mutes for word_id in window.word_ids)


@dataclass(frozen=True)
class CompiledSound:
    """One sound on the output timeline, ``skip_ms`` into its file."""

    kind: str
    shot_id: str
    timeline_in_ms: int
    duration_ms: int
    skip_ms: int = 0
    # Played while the voice is stopped (a hold, a tape rewind): nothing to protect.
    alone: bool = False


@dataclass(frozen=True)
class DroppedSound:
    kind: str
    shot_id: str
    timeline_at_ms: int
    reason: str  # "too_close" or "budget"


@dataclass(frozen=True)
class ShotClock:
    """Where one compiled shot sits, for the sounds that cross shots."""

    shot_id: str
    timeline_in_frame: int
    spoken_frames: int
    words: Mapping[int, WordSpan]
    transition_out: str
    treatment: CompiledTreatment | None
    sounds: tuple[ShotSound, ...] = ()


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return (
        isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    )


def label_text(text: str) -> str | None:
    """The label as it will be drawn, or None when it cannot be."""
    clean = " ".join(text.split())
    if not clean or len(clean) > LABEL_MAX_CHARS or "\n" in text.strip():
        return None
    # An emoji or a control character comes out as an empty box in a text font;
    # braces and backslashes belong to the subtitle format.
    if any(
        c in "{}\\"
        or (unicodedata.category(c) in {"So", "Cc", "Cf", "Cn", "Co", "Cs"} and c not in "°©®™")
        for c in clean
    ):
        return None
    return clean


def max_scale(*, wide: bool, source_captioned: bool) -> float:
    return MAX_SCALE_WIDE if wide or source_captioned else MAX_SCALE_FACE


def check_treatment(
    treatment: ShotTreatment,
    *,
    first_word_id: int,
    last_word_id: int,
    is_last_shot: bool,
    wide: bool,
    source_captioned: bool,
) -> None:
    """Refuse what no timing can fix. ``wide`` is a shot showing the whole frame."""

    def require(condition: bool, code: str) -> None:
        if not condition:
            raise TreatmentRejected(code)

    def spoken(word_id: object) -> bool:
        return _is_int(word_id) and first_word_id <= word_id <= last_word_id

    t = treatment
    require(isinstance(t, ShotTreatment), "malformed")
    require(all(isinstance(group, tuple) for group in (
        t.zooms, t.muted_word_ids, t.labels, t.sounds, t.emphasis_word_ids)), "malformed")
    require(all(isinstance(key, ZoomKey) for key in t.zooms), "malformed")
    require(all(isinstance(label, ShotLabel) for label in t.labels), "malformed")
    require(all(isinstance(sound, ShotSound) for sound in t.sounds), "malformed")

    require(_is_number(t.speed) and SPEED[0] <= t.speed <= SPEED[1], "speed")
    require(t.look in LOOKS, "look")
    require(t.transition_out is None or t.transition_out in TRANSITIONS, "transition")
    require(not is_last_shot or t.transition_out in {None, "hard_cut"}, "transition_on_last_shot")
    require(_is_int(t.hold_ms) and (t.hold_ms == 0 or HOLD_MS[0] <= t.hold_ms <= HOLD_MS[1]),
            "hold_duration")
    require(not (is_last_shot and t.hold_ms), "hold_on_last_shot")

    require(len(t.zooms) <= MAX_ZOOM_KEYS, "too_many_zooms")
    ceiling = max_scale(wide=wide, source_captioned=source_captioned)
    for key in t.zooms:
        require(spoken(key.at_word_id), "zoom_word")
        require(_is_number(key.scale) and 1.0 <= key.scale <= ceiling + 1e-9, "zoom_scale")
        require(_is_int(key.ease_ms) and (
            key.ease_ms == 0
            or PUNCH_EASE_MS[0] <= key.ease_ms <= PUNCH_EASE_MS[1]
            or PUSH_EASE_MS[0] <= key.ease_ms <= PUSH_EASE_MS[1]
        ), "zoom_ease")
    for before, after in itertools.pairwise(t.zooms):
        jump_then_push = before.ease_ms <= PUNCH_EASE_MS[1] and after.ease_ms >= PUSH_EASE_MS[0]
        require(before.at_word_id < after.at_word_id
                or (before.at_word_id == after.at_word_id and jump_then_push), "zoom_order")

    require(all(spoken(word_id) for word_id in t.muted_word_ids), "muted_word")
    require(len(set(t.muted_word_ids)) == len(t.muted_word_ids), "muted_word")
    require(len(t.muted_word_ids) <= last_word_id - first_word_id, "muted_every_word")
    # The picture itself would show the word the sound hides.
    require(not (t.muted_word_ids and source_captioned), "muted_on_source_captions")

    require(all(spoken(word_id) for word_id in t.emphasis_word_ids), "emphasis_word")
    require(len(set(t.emphasis_word_ids)) == len(t.emphasis_word_ids), "emphasis_word")
    require(not set(t.emphasis_word_ids) & set(t.muted_word_ids), "emphasis_on_muted_word")
    require(not (t.emphasis_word_ids and source_captioned), "emphasis_on_source_captions")

    require(len(t.labels) <= MAX_LABELS, "too_many_labels")
    require(not (t.labels and source_captioned), "label_on_source_captions")
    for label in t.labels:
        require(spoken(label.at_word_id), "label_word")
        require(isinstance(label.text, str) and label_text(label.text) is not None, "label_text")
        require(_is_int(label.duration_ms) and LABEL_MS[0] <= label.duration_ms <= LABEL_MS[1],
                "label_duration")

    require(len(t.sounds) <= MAX_SOUNDS_PER_SHOT, "too_many_sounds")
    for sound in t.sounds:
        require(sound.kind in SOUNDS, "sound_kind")
        require(spoken(sound.at_word_id), "sound_word")

    require(t.picture_from_ms is None or (_is_int(t.picture_from_ms) and t.picture_from_ms >= 0),
            "picture_bounds")


# --- camera ---------------------------------------------------------------------


def _progress(zoom: CompiledZoom, done: float, *, punch_frames: int) -> float:
    if done >= 1:
        return 1.0
    if zoom.ease_frames <= punch_frames:
        return 1 - (1 - done) ** 3
    ramp = push_ramp(zoom.ease_frames, punch_frames=punch_frames)
    if done < ramp:
        return done**2 / (2 * ramp * (1 - ramp))
    if done <= 1 - ramp:
        return (done - ramp / 2) / (1 - ramp)
    return 1 - (1 - done) ** 2 / (2 * ramp * (1 - ramp))


def punch_frames(fps: int) -> int:
    """The longest punch, in frames: a longer ease is a camera move."""
    return math.ceil(PUNCH_EASE_MS[1] * fps / 1000)


def push_ramp(ease_frames: int, *, punch_frames: int) -> float:
    """Share of a push spent starting, and as much stopping: constant speed in
    between, so that a slow move never looks like it hesitates."""
    return min(0.5, punch_frames / ease_frames)


def scale_at(zooms: Sequence[CompiledZoom], frame: int, *, fps: int) -> float:
    """The scale of one frame of the shot; ``edl_render`` writes the same curve
    as an FFmpeg expression."""
    current = None
    for zoom in zooms:
        if zoom.at_frame <= frame:
            current = zoom
    if current is None:
        return 1.0
    done = 1.0 if current.ease_frames == 0 else (
        min(1.0, (frame - current.at_frame + 1) / current.ease_frames)
    )
    progress = _progress(current, done, punch_frames=punch_frames(fps))
    return current.start + (current.target - current.start) * progress


def _compile_zooms(
    keys: Sequence[ZoomKey],
    *,
    words: Mapping[int, WordSpan],
    first_word_id: int,
    fps: int,
    spoken_frames: int,
    hold_frames: int,
    ceiling: float,
) -> tuple[CompiledZoom, ...]:
    zooms: list[CompiledZoom] = []
    minimum_gap = _frames(MIN_ZOOM_KEY_GAP_MS, fps)
    jumped_at: int | None = None  # the last cut or punch, and where it has landed
    landed_at = 0
    for key in keys:
        at = words[key.at_word_id].in_frame
        # A move on the first word opens the shot, and so does a cut within its first
        # frames: a few frames at another scale would read as a second cut.
        if key.at_word_id == first_word_id or not (zooms or key.ease_ms or at >= minimum_gap):
            at = 0
        ease = _frames(key.ease_ms, fps) if key.ease_ms else 0
        last = zooms[-1] if zooms else None
        if key.ease_ms >= PUSH_EASE_MS[0]:
            at = max(at, landed_at)
            if last is not None and last.at_frame == at and not last.ease_frames:
                zooms[-1] = CompiledZoom(at, ease, last.target, key.scale)
                continue
        else:
            if jumped_at is not None and at - jumped_at < minimum_gap:
                raise TreatmentRejected("zoom_keys_too_close")
            jumped_at, landed_at = at, at + ease
        if (last is not None and at <= last.at_frame) or at >= spoken_frames:
            raise TreatmentRejected("zoom_keys_too_close")
        start = scale_at(zooms, at - 1, fps=fps) if at else 1.0
        zooms.append(CompiledZoom(at, ease, round(start, 5) if ease else key.scale, key.scale))
    if hold_frames:
        start = scale_at(zooms, spoken_frames - 1, fps=fps)
        zooms.append(CompiledZoom(
            spoken_frames, hold_frames, round(start, 5),
            round(max(start, min(start * (1 + HOLD_DRIFT), ceiling + HOLD_DRIFT)), 5),
        ))
    return tuple(zooms)


# --- one shot -------------------------------------------------------------------


def _frames(milliseconds: float, fps: int) -> int:
    return max(1, round(milliseconds * fps / 1000))


def _compile_mutes(
    word_ids: Sequence[int], *, words: Mapping[int, WordSpan], spoken_ms: float
) -> tuple[MuteWindow, ...]:
    windows: list[MuteWindow] = []
    for word_id in sorted(word_ids):
        span = words[word_id]
        start = max(0, math.floor(span.in_ms - MUTE_GUARD_BEFORE_MS))
        end = min(math.ceil(spoken_ms), math.ceil(span.out_ms + MUTE_GUARD_AFTER_MS))
        last = windows[-1] if windows else None
        neighbours = last is not None and last.word_ids[-1] == word_id - 1
        if last and start - last.out_ms <= (MUTE_JOIN_MS if neighbours else 0):
            windows[-1] = MuteWindow((*last.word_ids, word_id), last.in_ms, end)
        else:
            windows.append(MuteWindow((word_id,), start, end))
    if any(window.out_ms - window.in_ms > MAX_MUTE_MS for window in windows):
        raise TreatmentRejected("muted_too_long")
    return tuple(windows)


def _compile_labels(
    labels: Sequence[ShotLabel], *, words: Mapping[int, WordSpan], fps: int, visible_frames: int
) -> tuple[CompiledLabel, ...]:
    compiled: list[CompiledLabel] = []
    for label in sorted(labels, key=lambda item: item.at_word_id):
        text = label_text(label.text)
        assert text is not None  # checked before compiling
        start = words[label.at_word_id].in_frame
        end = min(start + _frames(label.duration_ms, fps), visible_frames)
        reading_ms = max(LABEL_MIN_READING_MS, LABEL_READING_MS_PER_CHAR * len(text))
        if end - start < _frames(reading_ms, fps):
            raise TreatmentRejected("label_too_short_to_read")
        if compiled and start < compiled[-1].out_frame:
            raise TreatmentRejected("label_overlap")
        compiled.append(CompiledLabel(text, start, end))
    return tuple(compiled)


def _compile_picture(
    picture_from_ms: int,
    *,
    fps: int,
    spoken_frames: int,
    voice: tuple[int, int],
    source_duration_ms: int,
) -> PictureWindow:
    window = PictureWindow(
        picture_from_ms, picture_from_ms + math.ceil(spoken_frames * 1000 / fps)
    )
    if window.source_out_ms > source_duration_ms:
        raise TreatmentRejected("picture_bounds")
    if window.source_in_ms < voice[1] and voice[0] < window.source_out_ms:
        # The speaker's own mouth, out of step with the voice.
        raise TreatmentRejected("picture_is_the_voice")
    return window


def compile_treatment(
    treatment: ShotTreatment | None,
    *,
    words: Sequence[WordSpan],
    transition_out: str,
    fps: int,
    spoken_frames: int,
    voice: tuple[int, int],
    source_duration_ms: int,
    ceiling: float = MAX_SCALE_FACE,
) -> CompiledTreatment | None:
    """Resolve one checked treatment to the frames of its shot, or None when it
    changes nothing. ``voice`` is the source window the shot speaks from."""
    t = treatment or ShotTreatment()
    by_id = {word.word_id: word for word in words}
    hold_frames = _frames(t.hold_ms, fps) if t.hold_ms else 0
    compiled = CompiledTreatment(
        hold_frames=hold_frames,
        rewind_frames=_frames(REWIND_MS, fps) if transition_out == "rewind" else 0,
        zooms=_compile_zooms(
            t.zooms, words=by_id, first_word_id=words[0].word_id, fps=fps,
            spoken_frames=spoken_frames, hold_frames=hold_frames, ceiling=ceiling,
        ),
        look=t.look,
        mutes=_compile_mutes(
            t.muted_word_ids, words=by_id, spoken_ms=spoken_frames * 1000 / fps
        ),
        labels=_compile_labels(
            t.labels, words=by_id, fps=fps, visible_frames=spoken_frames + hold_frames
        ),
        emphasis_word_ids=tuple(sorted(t.emphasis_word_ids)),
        picture=None if t.picture_from_ms is None else _compile_picture(
            t.picture_from_ms, fps=fps, spoken_frames=spoken_frames, voice=voice,
            source_duration_ms=source_duration_ms,
        ),
    )
    return None if compiled == CompiledTreatment() else compiled


# --- sounds ---------------------------------------------------------------------


@dataclass(frozen=True)
class _Cue:
    sound: CompiledSound
    moment_ms: int  # where the ear places it
    asked: bool


def _shot_cues(
    clock: ShotClock, *, fps: int, seconds: Mapping[str, float], duration_ms: int
) -> list[_Cue]:
    def at(frame: int) -> int:
        return round((clock.timeline_in_frame + frame) * 1000 / fps)

    def length(kind: str) -> int:
        if kind not in seconds:
            raise TreatmentRejected("sound_pack_unavailable")
        return round(seconds[kind] * 1000)

    def cue(kind: str, start: int, *, moment: int | None = None, end: int | None = None,
            asked: bool = False, alone: bool = False) -> _Cue:
        # A sound that would start before the clip loses its head, not its place.
        skip = max(0, -start)
        room = (duration_ms if end is None else end) - max(0, start)
        duration = min(length(kind) - skip, room)
        return _Cue(
            CompiledSound(kind, clock.shot_id, max(0, start), duration, skip, alone),
            max(0, start) if moment is None else moment, asked,
        )

    cues: list[_Cue] = []
    for sound in clock.sounds:
        word = at(clock.words[sound.at_word_id].in_frame)
        if sound.kind == "riser" and word < MIN_RISER_MS:
            raise TreatmentRejected("riser_without_room")
        start = word - length(sound.kind) if sound.kind == "riser" else word
        cues.append(cue(sound.kind, start, asked=True))
    treatment = clock.treatment
    if treatment is not None:
        for label in treatment.labels:
            cues.append(cue("pop", at(label.in_frame)))
        voice_out = at(clock.spoken_frames)
        tape_in = at(clock.spoken_frames + treatment.hold_frames)
        tape_out = at(clock.spoken_frames + treatment.tail_frames)
        if tape_in - voice_out >= HEARTBEAT_HOLD_MS - 1:
            cues.append(
                cue("heartbeat", voice_out + HEARTBEAT_DELAY_MS, end=tape_in, alone=True))
        if treatment.rewind_frames:
            # The tape slows to a stop exactly on the cut.
            played = min(tape_out - tape_in, length("rewind"))
            cues.append(_Cue(CompiledSound(
                "rewind", clock.shot_id, tape_out - played, played, length("rewind") - played, True,
            ), tape_in, False))
        for window in treatment.mutes:
            # As long as the word it hides: the file is looped or cut to it.
            length(BLEEP)
            start = at(0) + window.in_ms
            cues.append(_Cue(CompiledSound(
                BLEEP, clock.shot_id, start, window.out_ms - window.in_ms), start, True))
    if clock.transition_out == "whip":
        cut = at(clock.spoken_frames + (treatment.tail_frames if treatment else 0))
        cues.append(cue("whoosh", cut - round(length("whoosh") * WHOOSH_PEAK), moment=cut))
    return cues


def check_joints(clocks: Sequence[ShotClock]) -> None:
    """A slide or a rewind needs pictures to move, on each side of its cut."""
    for index, (outgoing, incoming) in enumerate(itertools.pairwise(clocks)):
        moving = outgoing.transition_out in {"whip", "rewind"}
        shortest = min(outgoing.spoken_frames, incoming.spoken_frames)
        if moving and shortest < 2 * WHIP_FRAMES:
            raise TreatmentRejected("shot_too_short_for_transition", shot_index=index)


def sound_budget(duration_ms: int) -> int:
    return min(MAX_SOUNDS, max(1, round(duration_ms / 1000 / SECONDS_PER_SOUND)))


def plan_sounds(
    clocks: Sequence[ShotClock], *, fps: int, duration_ms: int, seconds: Mapping[str, float]
) -> tuple[tuple[CompiledSound, ...], tuple[DroppedSound, ...]]:
    """Every sound of the clip: asked for, or carried by another tool.

    ``seconds`` gives the length of each sound of the pack. The bleep of a muted
    word always plays, on top of the budget: without it the voice just drops out.
    The others enter by importance, never within MIN_SOUND_GAP_MS of one already
    in, until the budget is spent.
    """
    cues: list[_Cue] = []
    for index, clock in enumerate(clocks):
        with treating_shot(index):
            cues += _shot_cues(clock, fps=fps, seconds=seconds, duration_ms=duration_ms)
    kept = [cue for cue in cues if cue.sound.kind == BLEEP]
    dropped: list[DroppedSound] = []
    budget = sound_budget(duration_ms)
    ranked = sorted(
        (cue for cue in cues if cue.sound.kind != BLEEP),
        key=lambda cue: (SOUND_IMPORTANCE.index(cue.sound.kind), not cue.asked, cue.moment_ms),
    )
    for cue in ranked:
        close = any(abs(cue.moment_ms - other.moment_ms) < MIN_SOUND_GAP_MS for other in kept)
        if close or sum(other.sound.kind != BLEEP for other in kept) >= budget:
            dropped.append(DroppedSound(
                cue.sound.kind, cue.sound.shot_id, cue.moment_ms,
                "too_close" if close else "budget",
            ))
            continue
        kept.append(cue)
    return (
        tuple(sorted((cue.sound for cue in kept),
                     key=lambda sound: (sound.timeline_in_ms, sound.kind))),
        tuple(sorted(dropped, key=lambda item: (item.timeline_at_ms, item.kind))),
    )


def needs_sounds(treatments: Sequence[ShotTreatment | None]) -> bool:
    """Whether any shot plays something: only then is the pack loaded."""
    return any(
        t.sounds or t.labels or t.muted_word_ids or t.hold_ms >= HEARTBEAT_HOLD_MS
        or t.transition_out in {"whip", "rewind"}
        for t in treatments if t is not None
    )
