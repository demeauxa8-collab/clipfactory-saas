"""Word-clock ASS captions: group-level pop, active word and sparse keyword role."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from PIL import ImageFont

from .settings import EffectsSettings

# Function words are never eligible for either emphasis role (FR + EN).
STOPWORDS = frozenset(
    """a à au aux avec ce ces cet cette c ça ca d dans de des du en et est
il ils elle elles je j la le les leur lui l ma mais me mes mon ne n ni nos notre nous on
ou où par pas pour qu que qui sa se ses si son sur ta te tes ton tu un une vos votre vous
y c'est d'un d'une s'est the a an and as at be been but by for from he her his i if in is it
its me my no not of on or our she so that their them there they this to was we were with
you your am are do does did have has had than then en fait c est qu on s m t un peu""".split()
)


def lexical(text: str) -> str:
    return re.sub(r"[^\w'\u2019]+", "", text.casefold()).strip("'\u2019")


@dataclass(frozen=True)
class CaptionWord:
    word_id: int
    text: str
    start_s: float
    end_s: float

    def __post_init__(self) -> None:
        if (
            not self.text.strip()
            or self.word_id < 0
            or not math.isfinite(self.start_s)
            or not math.isfinite(self.end_s)
            or not 0 <= self.start_s < self.end_s
        ):
            raise ValueError("invalid_caption_word")


@dataclass(frozen=True)
class CaptionGroup:
    words: tuple[CaptionWord, ...]
    lines: tuple[str, ...]
    size: int
    keyword_id: int | None
    # Worst-case animated glyph envelope, including outline/shadow.
    bounds: tuple[int, int, int, int]


def _case(text: str, uppercase: bool) -> str:
    return text.upper() if uppercase else text


def _layout(
    words: tuple[CaptionWord, ...], settings: EffectsSettings, uppercase: bool = True
) -> tuple[tuple[str, ...], int, tuple[int, int, int, int]]:
    padding = settings.caption_outline * 2 + 8
    for size in range(settings.caption_size, settings.caption_min_size - 1, -2):
        font = ImageFont.truetype(str(settings.font_path), size)
        variants = [[" ".join(_case(w.text, uppercase) for w in words)]]
        variants += [
            [
                " ".join(_case(w.text, uppercase) for w in words[:i]),
                " ".join(_case(w.text, uppercase) for w in words[i:]),
            ]
            for i in range(1, len(words))
        ]
        for lines in variants:
            width = math.ceil(max(font.getlength(line) for line in lines) * 1.06) + padding
            height = math.ceil(size * 1.4 * len(lines) * 1.06) + padding
            left, top = (settings.width - width) // 2, settings.caption_y - height // 2
            bounds = (left, top, left + width, top + height)
            if left >= 90 and bounds[2] <= 990 and top >= 260 and bounds[3] <= 1660:
                return tuple(lines), size, bounds
    raise ValueError("caption_cannot_fit_safe_zone")


def plan_caption_groups(
    words: tuple[CaptionWord, ...],
    hook_text: str,
    settings: EffectsSettings,
    *,
    max_words: int = 3,
    uppercase: bool = True,
    break_after: frozenset[int] = frozenset(),
) -> tuple[CaptionGroup, ...]:
    """Group words for display. ``break_after`` forces a new group after those word IDs
    (a cut between a teaser and the story must not share a caption)."""
    if any(b.start_s < a.start_s for a, b in pairwise(words)):
        raise ValueError("non_monotonic_caption_clock")
    chunks: list[tuple[CaptionWord, ...]] = []
    pending: list[CaptionWord] = []
    for word in words:
        if pending and (
            len(pending) >= max_words
            or word.start_s - pending[-1].end_s >= settings.caption_pause_s
            or re.search(r"[.!?…]$", pending[-1].text)
            or pending[-1].word_id in break_after
            or word.word_id <= pending[-1].word_id
        ):
            chunks.append(tuple(pending))
            pending = []
        pending.append(word)
    if pending:
        chunks.append(tuple(pending))
    hook_tokens = {lexical(w) for w in hook_text.split()} - STOPWORDS
    result = []
    for index, chunk in enumerate(chunks):
        eligible = [
            w
            for w in chunk
            if lexical(w.text) not in STOPWORDS
            and (lexical(w.text) in hook_tokens or any(c.isdigit() for c in w.text))
        ]
        keyword = (
            max(eligible, key=lambda w: len(w.text)).word_id
            if eligible and index % settings.keyword_every_groups == 0
            else None
        )
        lines, size, bounds = _layout(chunk, settings, uppercase)
        result.append(CaptionGroup(chunk, lines, size, keyword, bounds))
    return tuple(result)


def _clock(seconds: float) -> str:
    centis = round(seconds * 100)
    return f"{centis // 360000}:{centis // 6000 % 60:02}:{centis // 100 % 60:02}.{centis % 100:02}"


def _color(rgb: str) -> str:
    return rgb[5:7] + rgb[3:5] + rgb[1:3]


def _text(text: str) -> str:
    # Never allow transcript text to introduce ASS overrides or line breaks.
    return (
        text.replace("\\", "\uff3c")
        .replace("{", "\uff5b")
        .replace("}", "\uff5d")
        .replace("\n", " ")
        .replace("\r", " ")
    )


def _pop(elapsed_ms: int) -> str:
    # Resume the same group envelope on every active-word event. No re-pop.
    if elapsed_ms < 90:
        scale = 82 + 24 * elapsed_ms / 90
        return (
            f"\\fscx{scale:.2f}\\fscy{scale:.2f}"
            f"\\t(0,{90 - elapsed_ms},\\fscx106\\fscy106)"
            f"\\t({90 - elapsed_ms},{170 - elapsed_ms},\\fscx100\\fscy100)"
        )
    if elapsed_ms < 170:
        scale = 106 - 6 * (elapsed_ms - 90) / 80
        return f"\\fscx{scale:.2f}\\fscy{scale:.2f}\\t(0,{170 - elapsed_ms},\\fscx100\\fscy100)"
    return "\\fscx100\\fscy100"


def write_pop_ass(
    groups: tuple[CaptionGroup, ...],
    path: Path,
    settings: EffectsSettings,
    *,
    animated: bool = True,
    uppercase: bool = True,
) -> None:
    header = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {settings.width}\n"
        f"PlayResY: {settings.height}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding\n"
        f"Style: Pop,{settings.font_family},{settings.caption_size},&H00FFFFFF,&H00FFFFFF,"
        f"&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,{settings.caption_outline},2,5,90,90,400,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
    )
    events = []
    for group in groups:
        first = group.words[0].start_s
        line_break = len(group.lines[0].split()) if len(group.lines) > 1 else len(group.words)
        for i, active in enumerate(group.words):
            end = group.words[i + 1].start_s if i + 1 < len(group.words) else active.end_s
            if end - active.start_s < 0.01:
                continue
            pop = _pop(round((active.start_s - first) * 1000)) if animated else ""
            tags = f"{{\\an5\\pos(540,{settings.caption_y})\\fs{group.size}{pop}}}"
            tokens = []
            for j, word in enumerate(group.words):
                color = "FFFFFF"
                if animated and word.word_id == group.keyword_id:
                    color = _color(settings.caption_keyword)
                if word.word_id == active.word_id and lexical(word.text) not in STOPWORDS:
                    color = _color(settings.caption_active)
                tokens.append(f"{{\\c&H{color}&}}" + _text(_case(word.text, uppercase)))
                if j + 1 < len(group.words):
                    tokens.append(r"\N" if j + 1 == line_break else " ")
            events.append(
                f"Dialogue: 0,{_clock(active.start_s)},{_clock(end)},Pop,,0,0,0,,"
                + tags
                + "".join(tokens)
            )
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
