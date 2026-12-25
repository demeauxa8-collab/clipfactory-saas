"""Caption planning and ASS rendering directly from a compiled V2 EDL.

The EDL compiler is the authority for all output-timeline timestamps.  This
module deliberately never looks at source segment seconds: it reads each
``CompiledWordOccurrence`` in final timeline order, retrieves its exact text
from the normalized transcript, then emits a small closed set of ASS styles.

That distinction matters for non-linear edits.  A source word may appear twice
in a replay, and may have a different duration after speed changes; each EDL
occurrence remains a separate caption occurrence with its own timestamp.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path
from typing import Literal

from ..models import Transcript
from .edl import CaptionTheme, CompiledEDL, CompiledShot
from .opening import (
    BOX_PADDING,
    DEFAULT_HOOK_SECONDS,
    HOOK_LAYER,
    HOOK_STYLE_NAME,
    HOOK_TOP,
    box_height,
    boxed_line,
    hook_events,
    hook_style_line,
)
from .typeface import FONT_BOLD, FONT_NAME, text_width
from .wording import dangles, is_weak_word


class EDLCaptionError(ValueError):
    """The compiled EDL cannot produce an unambiguous caption timeline."""


CaptionPosition = Literal["upper", "lower"]

ASS_STYLE_FORMAT = (
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
    "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
    "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
    "MarginL, MarginR, MarginV, Encoding"
)

HIGHLIGHT_BGR = "76E600"  # #00E676 in ASS BBGGRR order.
_THEMES = frozenset({"hook_bold", "standard_karaoke", "proof_clean", "reaction_pop", "none"})


@dataclass(frozen=True)
class CaptionThemeStyle:
    """A closed ASS visual style.  The model can select a theme, not CSS."""

    name: str
    font_size: int
    outline: int
    shadow: int
    active_scale: int
    max_words: int


THEME_STYLES: dict[str, CaptionThemeStyle] = {
    "hook_bold": CaptionThemeStyle("CFHook", 166, 8, 3, 114, 2),
    "standard_karaoke": CaptionThemeStyle("CFStandard", 150, 7, 3, 108, 3),
    "proof_clean": CaptionThemeStyle("CFProof", 128, 6, 2, 105, 3),
    "reaction_pop": CaptionThemeStyle("CFReaction", 158, 8, 3, 116, 2),
}
# A caption is one line, two when its words are long, and never touches the edges.
_LINE_WIDTH = 940
_MIN_FONT_SIZE = 84

# These preserve the safe placement policy in captions.py when no richer
# vision-derived safe zone is available.  A screen or PiP proof reserves more
# bottom space; a face crop keeps captions above the lower face/chest area.
_FALLBACK_POSITION_BY_FRAMING: dict[str, CaptionPosition] = {
    "source_safe": "lower",
    "fit_blur": "lower",
    "locked_face": "lower",
    "follow_primary_face": "lower",
    "screen_focus": "upper",
    "pip_proof": "upper",
}
_MARGIN_V_BY_POSITION: dict[CaptionPosition, int] = {"upper": 960, "lower": 400}
_PAUSE_CUT_MS = 300
_MIN_CUE_MS = 350  # shorter than that, a cue is gone before it is read
# A bleeped word is a censor bar about as wide as the word: enough to be missed,
# never enough to be read.
_MASK_CHARS = (3, 8)
_MASK_CHAR_EMS = 0.5
_MASK_HEIGHT_EMS = 0.66
# The word the shot is about: alone on the last line of its cue, larger, in the
# accent colour. It lands when it is said and never pushes its neighbours.
_EMPHASIS_SCALE = 1.36
_EMPHASIS_MIN_MS = 400  # said in 150 ms, it still has to be seen
_EMPHASIS_MAX_WIDTH = 940
_EMPHASIS_POP = "\\fscx82\\fscy82\\t(0,90,0.6,\\fscx107\\fscy107)\\t(90,190,\\fscx100\\fscy100)"
# A label speaks with the hook's voice (same box, same type), smaller. Above the
# captions on a wide shot; on a face, up where the hook was: the captions already
# sit against the chin.
LABEL_FONT_SIZE = 80
_LABEL_MAX_WIDTH = 900
_LABEL_FADE_MS = 120
_LABEL_RISE = 14
_LABEL_GAP_ABOVE_CAPTIONS = 36
_SENTENCE_WORD_END_TOLERANCE_SECONDS = 0.025


def sentence_word_ids(transcript: Transcript) -> tuple[int | None, ...]:
    """Conservatively assign real transcript words to timed ASR sentences.

    This is deliberately one shared timing contract for captions and editorial
    QC.  Sentence punctuation is useful only if it can be aligned forward to
    the transcript words that own output timing.  A word belongs to a sentence
    when it *ends* no later than that sentence end (with a tiny ASR tolerance),
    never because its midpoint happens to land in a neighbouring segment.

    Sentence starts are also checked against the next unconsumed word.  This
    filters stale or disconnected ASR segments while accepting normal slight
    overlap where a word straddles the next sentence start.  Empty word
    placeholders advance the cursor but cannot become semantic evidence.
    """

    words = transcript.words
    if not words or not transcript.sentences:
        return tuple(None for _ in words)
    if any(
        not math.isfinite(word.start) or not math.isfinite(word.end) or word.end < word.start
        for word in words
    ) or any((right.start, right.end) < (left.start, left.end) for left, right in pairwise(words)):
        return tuple(None for _ in words)

    sentence_ids: list[int | None] = [None] * len(words)
    word_cursor = 0
    previous_sentence_end: float | None = None
    for sentence_index, sentence in enumerate(
        sorted(transcript.sentences, key=lambda item: (item.start, item.end))
    ):
        if (
            not math.isfinite(sentence.start)
            or not math.isfinite(sentence.end)
            or sentence.end <= sentence.start
            or (previous_sentence_end is not None and sentence.end <= previous_sentence_end)
        ):
            continue
        if word_cursor >= len(words):
            break
        next_word = words[word_cursor]
        # The new segment must plausibly cover the next source word.  A slight
        # ASR segment overlap is accepted; a stale segment wholly before/after
        # that word is ignored rather than inventing a phrase boundary.
        if (
            sentence.start > next_word.end + _SENTENCE_WORD_END_TOLERANCE_SECONDS
            or sentence.end < next_word.start - _SENTENCE_WORD_END_TOLERANCE_SECONDS
        ):
            continue
        previous_sentence_end = sentence.end
        while word_cursor < len(words):
            word = words[word_cursor]
            if word.end > sentence.end + _SENTENCE_WORD_END_TOLERANCE_SECONDS:
                break
            if word.word.strip():
                sentence_ids[word_cursor] = sentence_index
            word_cursor += 1
    return tuple(sentence_ids)


def _semantic_break_after_word_ids(transcript: Transcript) -> frozenset[int]:
    """Return transcript word IDs which end a reliably mapped ASR sentence.

    ``Transcript.sentences`` and ``Transcript.words`` are parallel ASR views:
    the former has punctuation and semantic phrasing, while the latter owns the
    exact word timings.  We deliberately map a sentence boundary *only* when a
    forward, timestamp-based walk can assign real transcript words to it.  This
    keeps captions grounded in the compiled word occurrences: no segment text
    is copied, punctuated, or assigned an invented output time.

    Adjacent ASR segments may overlap by a few milliseconds.  That is normal,
    so sentence starts are not used as hard cutoffs; their increasing end times
    provide the unambiguous forward boundary.  A word must *finish* at that end
    (within a small ASR tolerance): midpoint matching can steal the first word
    of the next sentence when it straddles a segment boundary.  Empty ASR words
    advance the timing cursor but never become a semantic break. Crossed/nested
    segments and segments that map to zero meaningful words are ignored.  With
    no usable sentence boundary, callers retain the established pause-aware
    grouping behaviour.
    """

    breaks: set[int] = set()
    sentence_ids = sentence_word_ids(transcript)
    previous_meaningful_word_id: int | None = None
    previous_sentence_id: int | None = None
    for word_id, sentence_id in enumerate(sentence_ids):
        if not transcript.words[word_id].word.strip():
            continue
        # Empty timing placeholders never form a visual cue and must not hide
        # an otherwise validated sentence boundary between real words.
        if (
            previous_meaningful_word_id is not None
            and previous_sentence_id is not None
            and sentence_id is not None
            and previous_sentence_id != sentence_id
        ):
            breaks.add(previous_meaningful_word_id)
        previous_meaningful_word_id = word_id
        previous_sentence_id = sentence_id

    return frozenset(breaks)


@dataclass(frozen=True)
class CaptionSafeZone:
    """Trusted per-shot placement supplied by vision/QC, when available."""

    position: CaptionPosition

    @property
    def margin_v(self) -> int:
        return _MARGIN_V_BY_POSITION[self.position]


@dataclass(frozen=True)
class CaptionWord:
    """Exact transcript word at a resolved occurrence on the output timeline.

    A bleeped word keeps its place but not its text: ``masked`` draws a bar, and
    the word itself never reaches the caption plan.
    """

    occurrence_id: str
    shot_id: str
    word_id: int
    text: str
    timeline_in_ms: int
    timeline_out_ms: int
    masked: bool = False
    emphasis: bool = False


@dataclass(frozen=True)
class CaptionCue:
    """One grouped karaoke cue; one ASS event is emitted for each active word."""

    cue_id: str
    shot_id: str
    theme: CaptionTheme
    style_name: str
    margin_v: int
    words: tuple[CaptionWord, ...]
    timeline_in_ms: int
    timeline_out_ms: int


@dataclass(frozen=True)
class LabelCue:
    """One on-screen label, by the top of its band."""

    shot_id: str
    text: str
    top_y: int
    timeline_in_ms: int
    timeline_out_ms: int


@dataclass(frozen=True)
class CaptionPlan:
    """A deterministic, renderer-independent caption representation."""

    duration_ms: int
    cues: tuple[CaptionCue, ...]
    labels: tuple[LabelCue, ...] = ()
    # libass truncates the clock of a frame: 11.9 s is read as 11899 ms and still
    # shows what ends there. With tools on the cut, a caption left over on the
    # first frame of the next shot is seen: events then change a hair early.
    lead_ms: int = 0


def _format_ass_time(milliseconds: int) -> str:
    milliseconds = max(0, milliseconds)
    centiseconds = milliseconds // 10
    hours, remainder = divmod(centiseconds, 360_000)
    minutes, seconds = divmod(remainder, 6_000)
    return f"{hours}:{minutes:02d}:{seconds // 100:02d}.{seconds % 100:02d}"


def _ass_text(text: str) -> str:
    """Keep transcript text verbatim except ASS control delimiters.

    Literal braces would be interpreted as override blocks by libass.  Replacing
    only those delimiters is the same safety rule as the existing caption path;
    every ordinary word, punctuation mark and casing remains transcript-owned.
    """

    return text.replace("{", "(").replace("}", ")").replace("\r", " ").replace("\n", " ")


def _is_highlightable(text: str) -> bool:
    token = "".join(character for character in text.lower() if character.isalnum())
    return len(token) > 2 and token not in {
        "les",
        "des",
        "une",
        "dans",
        "pour",
        "avec",
        "mais",
        "pas",
        "sans",
        "que",
        "qui",
        "est",
        "sont",
        "this",
        "that",
        "the",
        "and",
        "for",
        "with",
        "you",
        "are",
    }


def _style_lines() -> list[str]:
    lines: list[str] = []
    for style in THEME_STYLES.values():
        lines.append(
            "Style: "
            f"{style.name},{FONT_NAME},{style.font_size},"
            "&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,"
            f"{FONT_BOLD},0,0,0,100,100,0,0,1,{style.outline},{style.shadow},2,60,60,400,1"
        )
    return lines


def ass_header(*, with_hook: bool = False) -> str:
    """Static header with every approved style; no caller can add a style.

    ``with_hook`` declares the opening-hook style as well; it is left out unless
    a hook is emitted so existing output stays byte-identical.
    """

    styles = [*_style_lines()]
    if with_hook:
        styles.append(hook_style_line())
    return "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            "PlayResX: 1080",
            "PlayResY: 1920",
            "WrapStyle: 2",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            ASS_STYLE_FORMAT,
            *styles,
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            "",
        ]
    )


def _safe_zone_for_shot(
    shot: CompiledShot,
    safe_zones: Mapping[str, CaptionSafeZone] | None,
) -> CaptionSafeZone:
    if safe_zones is not None and shot.shot_id in safe_zones:
        zone = safe_zones[shot.shot_id]
        if not isinstance(zone, CaptionSafeZone):
            raise EDLCaptionError(f"shot {shot.shot_id}: safe zone must be CaptionSafeZone")
        if zone.position not in _MARGIN_V_BY_POSITION:
            raise EDLCaptionError(f"shot {shot.shot_id}: unsupported caption safe zone")
        return zone
    try:
        position = _FALLBACK_POSITION_BY_FRAMING[shot.framing.mode]
    except KeyError as exc:
        raise EDLCaptionError(f"shot {shot.shot_id}: unsupported framing fallback") from exc
    return CaptionSafeZone(position)


def _caption_words_for_shot(
    shot: CompiledShot,
    transcript: Transcript,
) -> tuple[CaptionWord, ...]:
    words: list[CaptionWord] = []
    seen_occurrences: set[str] = set()
    muted = shot.treatment.muted_word_ids if shot.treatment else frozenset()
    emphasised = shot.treatment.emphasis_word_ids if shot.treatment else ()
    for occurrence in sorted(
        shot.word_occurrences,
        key=lambda item: (item.timeline_in_ms, item.timeline_out_ms, item.occurrence_id),
    ):
        if occurrence.occurrence_id in seen_occurrences:
            raise EDLCaptionError(f"duplicate word occurrence {occurrence.occurrence_id!r}")
        seen_occurrences.add(occurrence.occurrence_id)
        if occurrence.shot_id != shot.shot_id:
            raise EDLCaptionError(
                f"word occurrence {occurrence.occurrence_id!r} belongs to {occurrence.shot_id!r}"
            )
        if not shot.from_word_id <= occurrence.word_id <= shot.to_word_id:
            raise EDLCaptionError(
                f"word occurrence {occurrence.occurrence_id!r} is outside shot word range"
            )
        if not 0 <= occurrence.word_id < len(transcript.words):
            raise EDLCaptionError(f"word occurrence has unknown word_id {occurrence.word_id}")
        if not (
            shot.timeline_in_ms
            <= occurrence.timeline_in_ms
            < occurrence.timeline_out_ms
            <= shot.timeline_out_ms
        ):
            raise EDLCaptionError(
                f"word occurrence {occurrence.occurrence_id!r} has invalid output timing"
            )
        if words and occurrence.timeline_in_ms < words[-1].timeline_in_ms:
            raise EDLCaptionError(f"word occurrence {occurrence.occurrence_id!r} is not monotonic")
        text = transcript.words[occurrence.word_id].word
        if not text.strip():
            continue
        masked = occurrence.word_id in muted
        if masked:
            text = "\u2588" * min(max(len(text.strip()), _MASK_CHARS[0]), _MASK_CHARS[1])
        words.append(
            CaptionWord(
                occurrence_id=occurrence.occurrence_id,
                shot_id=shot.shot_id,
                word_id=occurrence.word_id,
                text=text,
                timeline_in_ms=occurrence.timeline_in_ms,
                timeline_out_ms=occurrence.timeline_out_ms,
                masked=masked,
                emphasis=occurrence.word_id in emphasised,
            )
        )
    return tuple(words)


def _cue_cost(
    phrase: tuple[CaptionWord, ...], start: int, end: int, *, font_size: int, language: str | None
) -> float:
    """What it costs to show these words together. Few cues, of even lengths, on
    one line, long enough to be read, and never closing on a word that waits for
    the next one: "que le | vol de Tesla" is read twice."""
    cue, closes = phrase[start:end], end == len(phrase)
    cost = 1.0 + 0.06 * len(cue) ** 2
    lines = text_width(" ".join(word.text.strip() for word in cue)) * font_size / _LINE_WIDTH
    cost += 0.6 * (lines > 1) + 2.0 * (lines > 1.8)
    if len(cue) == 1 and len(phrase) > 1:
        cost += 0.7
    if not closes:
        last = cue[-1].text.strip()
        cost += 1.5 * (is_weak_word(last, language) or last[-1].isdigit())
        cost += 1.0 * (phrase[end].timeline_in_ms - cue[0].timeline_in_ms < _MIN_CUE_MS)
    return cost


def _cues(
    phrase: tuple[CaptionWord, ...], *, max_words: int, font_size: int, language: str | None
) -> list[tuple[CaptionWord, ...]]:
    """The cheapest way to split one uninterrupted phrase (see ``_cue_cost``)."""
    # Between two equal splits the longer cue comes first, except before an
    # emphasised word: "le plus riche" says more than "riche" on its own.
    lengths = range(1, max_words + 1)
    order = lengths[::-1] if phrase[-1].emphasis else lengths
    best: list[tuple[float, int]] = [(0.0, 0)]
    for end in range(1, len(phrase) + 1):
        best.append(min((
            (best[end - n][0] + _cue_cost(
                phrase, end - n, end, font_size=font_size, language=language), end - n)
            for n in order if n <= end
        ), key=lambda option: round(option[0], 6)))
    cues: list[tuple[CaptionWord, ...]] = []
    end = len(phrase)
    while end:
        start = best[end][1]
        cues.append(phrase[start:end])
        end = start
    return cues[::-1]


def _groups(
    words: tuple[CaptionWord, ...],
    *,
    max_words: int,
    semantic_break_after_word_ids: frozenset[int] = frozenset(),
    font_size: int = THEME_STYLES["standard_karaoke"].font_size,
    language: str | None = None,
) -> list[tuple[CaptionWord, ...]]:
    """Split one shot into caption cues that read well.

    Pauses, the end of an ASR sentence and an emphasised word always close a cue.
    Within an uninterrupted phrase the words are shared out by sense and by
    length (``_cues``). A replay remains correct because the grouping reads the
    occurrence's output timing but asks only whether its real source word ends a
    mapped sentence.
    """

    if max_words <= 0:
        raise EDLCaptionError("caption max_words must be positive")

    phrases: list[tuple[CaptionWord, ...]] = []
    current: list[CaptionWord] = []
    for word in words:
        gap = word.timeline_in_ms - current[-1].timeline_out_ms if current else 0
        # An emphasised word closes its cue: it is the last thing read, and two
        # of them never share a cue.
        semantic_boundary = bool(current) and (
            current[-1].word_id in semantic_break_after_word_ids or current[-1].emphasis
        )
        if current and (semantic_boundary or gap >= _PAUSE_CUT_MS):
            phrases.append(tuple(current))
            current = []
        current.append(word)
    if current:
        phrases.append(tuple(current))

    groups = [
        cue for phrase in phrases
        for cue in _cues(phrase, max_words=max_words, font_size=font_size, language=language)
    ]
    # Several ASR words can start on the same output frame, including words
    # whose source duration is zero. Never put that indivisible time cluster
    # in two cues with the same start: clamping the first cue to the next
    # would otherwise hide it entirely. Keep all text at its compiled time.
    resolved: list[tuple[CaptionWord, ...]] = []
    for group in groups:
        if resolved and resolved[-1][0].timeline_in_ms // 10 == group[0].timeline_in_ms // 10:
            group = resolved.pop() + group
        resolved.append(group)
    return resolved


def _held_words(
    words: tuple[CaptionWord, ...], *, edl: CompiledEDL, shot: CompiledShot
) -> tuple[CaptionWord, ...]:
    """Words that stay on screen longer than they are said: an emphasised one long
    enough to be read, and the last one over a held picture."""
    assert shot.treatment is not None
    hold = shot.treatment.hold_frames
    visible_ms = round((shot.spoken_out_frame + hold) * 1000 / edl.fps)
    held = [
        replace(word, timeline_out_ms=max(
            word.timeline_out_ms, min(word.timeline_in_ms + _EMPHASIS_MIN_MS, visible_ms)
        )) if word.emphasis else word
        for word in words
    ]
    if hold:
        held[-1] = replace(held[-1], timeline_out_ms=visible_ms)
    return tuple(held)


def build_caption_plan(
    edl: CompiledEDL,
    transcript: Transcript,
    *,
    safe_zones: Mapping[str, CaptionSafeZone] | None = None,
) -> CaptionPlan:
    """Build captions solely from compiled output occurrences.

    The shot list is already the editorial timeline order.  Therefore a replay
    naturally creates a second set of cues, while speed changes are inherited
    from occurrence timestamps without any source-time recalculation.
    """

    if edl.duration_ms <= 0:
        raise EDLCaptionError("EDL duration must be positive")
    if not transcript.words:
        raise EDLCaptionError("a transcript is required for EDL captions")

    cues: list[CaptionCue] = []
    semantic_break_after_word_ids = _semantic_break_after_word_ids(transcript)
    for shot_index, shot in enumerate(edl.shots):
        if shot.caption_theme not in _THEMES:
            raise EDLCaptionError(f"shot {shot.shot_id}: unsupported caption theme")
        if shot.caption_theme == "none":
            continue
        style = THEME_STYLES[shot.caption_theme]
        zone = _safe_zone_for_shot(shot, safe_zones)
        words = _caption_words_for_shot(shot, transcript)
        if words and shot.treatment:
            words = _held_words(words, edl=edl, shot=shot)
        for group_index, group in enumerate(
            _groups(
                words,
                max_words=style.max_words,
                semantic_break_after_word_ids=semantic_break_after_word_ids,
                font_size=style.font_size,
                language=transcript.language,
            )
        ):
            start, end = group[0].timeline_in_ms, group[-1].timeline_out_ms
            if not 0 <= start < end <= edl.duration_ms:
                raise EDLCaptionError(f"shot {shot.shot_id}: cue lies outside EDL timeline")
            cues.append(
                CaptionCue(
                    cue_id=f"cue_{shot_index:02d}_{group_index:02d}",
                    shot_id=shot.shot_id,
                    theme=shot.caption_theme,
                    style_name=style.name,
                    margin_v=zone.margin_v,
                    words=group,
                    timeline_in_ms=start,
                    timeline_out_ms=end,
                )
            )
    return CaptionPlan(
        duration_ms=edl.duration_ms, cues=tuple(cues), labels=_label_cues(edl, safe_zones),
        lead_ms=1 if any(shot.treatment for shot in edl.shots) else 0,
    )


def _label_cues(
    edl: CompiledEDL, safe_zones: Mapping[str, CaptionSafeZone] | None
) -> tuple[LabelCue, ...]:
    cues: list[LabelCue] = []
    for shot in edl.shots:
        if shot.treatment is None or not shot.treatment.labels:
            continue
        top = HOOK_TOP
        if shot.framing.mode not in {"locked_face", "follow_primary_face"}:
            # Two lines of captions, then the label.
            captions_top = (
                1920 - _safe_zone_for_shot(shot, safe_zones).margin_v
                - 2 * THEME_STYLES[shot.caption_theme].font_size
            )
            top = captions_top - _LABEL_GAP_ABOVE_CAPTIONS - box_height(LABEL_FONT_SIZE)
        for label in shot.treatment.labels:
            cues.append(LabelCue(
                shot.shot_id, label.text, top,
                round((shot.timeline_in_frame + label.in_frame) * 1000 / edl.fps),
                round((shot.timeline_in_frame + label.out_frame) * 1000 / edl.fps),
            ))
    return tuple(cues)


def _label_events(cue: LabelCue, *, lead_ms: int) -> list[str]:
    """The box and its text, rising into place while they fade in."""
    size = min(LABEL_FONT_SIZE, int(_LABEL_MAX_WIDTH / (text_width(cue.text) + 2 * BOX_PADDING)))

    def place(y: int) -> str:
        return (
            f"\\move(540,{y + _LABEL_RISE},540,{y},0,{_LABEL_FADE_MS})"
            f"\\fad({_LABEL_FADE_MS},{_LABEL_FADE_MS})"
        )

    box, letters = boxed_line(cue.text, font_size=size, top=cue.top_y, place=place)
    clock = (
        f"{_format_ass_time(cue.timeline_in_ms - lead_ms)},"
        f"{_format_ass_time(cue.timeline_out_ms - lead_ms)},{HOOK_STYLE_NAME},,0,0,0,,"
    )
    return [f"Dialogue: {HOOK_LAYER},{clock}{box}", f"Dialogue: {HOOK_LAYER + 1},{clock}{letters}"]


def _mask_bar(characters: int, *, font_size: int) -> str:
    """A censor bar on the baseline, as tall as a capital, as an ASS drawing."""
    width = round(characters * _MASK_CHAR_EMS * font_size)
    height = round(_MASK_HEIGHT_EMS * font_size)
    r = round(0.08 * font_size)
    return (
        f"{{\\p1}}m {r} 0 l {width - r} 0 b {width} 0 {width} 0 {width} {r} "
        f"l {width} {height - r} b {width} {height} {width} {height} {width - r} {height} "
        f"l {r} {height} b 0 {height} 0 {height} 0 {height - r} l 0 {r} b 0 0 0 0 {r} 0{{\\p0}}"
    )


def _emphasis_events(cue: CaptionCue, *, start: int, end: int, active_index: int) -> list[str]:
    """A cue that ends on its emphasised word, placed line by line: the words
    before it above, then the word itself, popping in when it is said."""
    style = THEME_STYLES[cue.theme]
    word = cue.words[-1]
    text = _ass_text(word.text)
    size = min(
        round(_EMPHASIS_SCALE * style.font_size),
        int(_EMPHASIS_MAX_WIDTH / text_width(text)),
    )
    bottom = 1920 - cue.margin_v
    head = (
        f"Dialogue: 0,{_format_ass_time(start)},{_format_ass_time(end)},{cue.style_name},,0,0,0,,"
    )
    events: list[str] = []
    if len(cue.words) > 1:
        before = _cue_text(replace(cue, words=cue.words[:-1]), active_index=active_index)
        events.append(f"{head}{{\\an2\\pos(540,{bottom - size})}}{before}")
    if active_index == len(cue.words) - 1:
        events.append(
            f"{head}{{\\an5\\pos(540,{bottom - size // 2})\\fs{size}\\c&H{HIGHLIGHT_BGR}&"
            f"{_EMPHASIS_POP}}}{text}"
        )
    return events


def _cue_text(cue: CaptionCue, *, active_index: int) -> str:
    style = THEME_STYLES[cue.theme]
    pieces: list[str] = []
    for index, word in enumerate(cue.words):
        text = _ass_text(word.text)
        if word.masked:
            text = _mask_bar(len(word.text), font_size=style.font_size)
        if index == active_index and (word.masked or _is_highlightable(word.text)):
            pieces.append(
                f"{{\\c&H{HIGHLIGHT_BGR}&\\fscx{style.active_scale}\\fscy{style.active_scale}}}"
                f"{text}{{\\c&HFFFFFF&\\fscx100\\fscy100}}"
            )
        else:
            pieces.append(text)
    lines, font_size = _layout(
        [_ass_text(word.text) for word in cue.words], style.font_size, cue_id=cue.cue_id
    )
    prefix = f"{{\\fs{font_size}}}" if font_size != style.font_size else ""
    return prefix + "\\N".join(" ".join(pieces[i] for i in line) for line in lines)


def _layout(
    displays: Sequence[str], font_size: int, *, cue_id: str
) -> tuple[list[list[int]], int]:
    """The lines of one cue, by word index, and the size at which they fit: one
    line when it holds, else the break that leaves neither line hanging and both
    of a length."""

    def width(line: Sequence[int]) -> float:
        return text_width(" ".join(displays[i] for i in line)) * font_size

    ids = list(range(len(displays)))
    lines = [ids]
    if len(ids) > 1 and width(ids) > _LINE_WIDTH:
        lines = list(min(
            ((ids[:i], ids[i:]) for i in range(1, len(ids))),
            key=lambda pair: (
                max(map(width, pair)) > _LINE_WIDTH, dangles(displays[pair[0][-1]]),
                max(map(width, pair)),
            ),
        ))
    widest = max(map(width, lines))
    if widest > _LINE_WIDTH:
        font_size = int(font_size * _LINE_WIDTH / widest)
    if font_size < _MIN_FONT_SIZE:
        raise EDLCaptionError(f"cue {cue_id}: token exceeds readable caption width")
    return lines, font_size


def render_ass(
    plan: CaptionPlan,
    *,
    hook_text: str | None = None,
    hook_seconds: float = DEFAULT_HOOK_SECONDS,
    hook_face: tuple[int, int] | None = None,
) -> str:
    """Render a fixed-style ASS document from a previously validated plan.

    ``hook_text`` (optional, absent by default) prints the clip's promise as a
    static title over the first ``hook_seconds`` of the timeline. It stays above
    the captions, and out of ``hook_face`` (see opening.hook_layout).
    """

    hook: list[str] = []
    if hook_text:
        hook = hook_events(
            hook_text, end_seconds=min(hook_seconds, plan.duration_ms / 1000.0), face=hook_face,
        )
    lines = [*hook]
    held_until = 0
    for cue_index, cue in enumerate(plan.cues):
        if cue.theme not in THEME_STYLES:
            raise EDLCaptionError(f"cue {cue.cue_id}: unsupported theme")
        cue_limit = (
            plan.cues[cue_index + 1].timeline_in_ms
            if cue_index + 1 < len(plan.cues)
            else plan.duration_ms
        )
        if cue.words[-1].emphasis and cue_index + 1 < len(plan.cues):
            # It may stay over the start of the next cue, never past half of it.
            following = plan.cues[cue_index + 1]
            middle = (following.timeline_in_ms + following.timeline_out_ms) // 2
            cue_limit = max(cue_limit, min(cue.timeline_out_ms, middle))
        emitted = 0
        for index, word in enumerate(cue.words):
            start = max(word.timeline_in_ms, held_until)
            end = (
                cue.words[index + 1].timeline_in_ms
                if index + 1 < len(cue.words)
                else word.timeline_out_ms
            )
            end = min(end, cue_limit)
            if end // 10 <= start // 10:
                # Tied ASR timestamps share the next visible active-word event;
                # the whole cue stays visible, without two superimposed lines.
                continue
            start, end = start - plan.lead_ms, end - plan.lead_ms
            if cue.words[-1].emphasis:
                lines += _emphasis_events(cue, start=start, end=end, active_index=index)
                emitted += 1
                continue
            lines.append(
                "Dialogue: 0,"
                f"{_format_ass_time(start)},{_format_ass_time(end)},"
                f"{cue.style_name},,0,0,{cue.margin_v},,{_cue_text(cue, active_index=index)}"
            )
            emitted += 1
        if not emitted:
            raise EDLCaptionError(f"cue {cue.cue_id}: no visible ASS interval")
        held_until = cue_limit if cue.words[-1].emphasis else 0
    lines += [event for label in plan.labels
              for event in _label_events(label, lead_ms=plan.lead_ms)]
    with_hook = bool(hook or plan.labels)
    return ass_header(with_hook=with_hook) + "\n".join(lines) + ("\n" if lines else "")


def write_ass_for_edl(
    plan: CaptionPlan,
    *,
    out_path: str,
    hook_text: str | None = None,
    hook_seconds: float = DEFAULT_HOOK_SECONDS,
    hook_face: tuple[int, int] | None = None,
) -> bool:
    """Write the ASS file when there is anything to burn in.

    Without a hook this keeps the old contract exactly: no cue, no file. A hook
    alone is still worth burning — the promise is what holds the viewer.
    """

    document = render_ass(
        plan, hook_text=hook_text, hook_seconds=hook_seconds, hook_face=hook_face
    )
    if "Dialogue:" not in document:
        return False
    Path(out_path).write_text(document, encoding="utf-8")
    return True
