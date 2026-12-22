"""Published caption files turned into what a viewer hears: opening, call to action."""

from __future__ import annotations

import json
import re
from typing import NamedTuple

from .models import TranscriptWindow, VideoAnalysis
from .settings import NicheSettings
from .validator import clean_untrusted_text

_WINDOW_SECONDS = 5
_STAMP = r"(?:\d+:)?\d{2}:\d{2}[.,]\d{3}"
_TIMING = re.compile(rf"({_STAMP})\s+-->\s+({_STAMP})(?:\s.*)?")
# "[Musique]" and ">>" describe the sound, nobody says them. "[ __ ]" hides a spoken word.
_SOUND_TAG = re.compile(r"\[[^\W\d_][^\]]{0,30}\]|>>+")
# Requests addressed to the viewer. Bare words would match ordinary speech: "comment" means
# "how" in French, "partage" is also a noun.
_CTA = {
    "fr": re.compile(
        r"\babonne[sz]?[- ](?:toi|vous)\b|\b(?:t'|vous )abonner\b"
        r"|\b(?:suis|suivez|rejoins|rejoignez)[- ](?:moi|nous)\b"
        r"|\b(?:mets|mettez|laisse[sz]?|lâche[sz]?|pose[sz]?)[- ](?:(?:moi|nous) )?"
        r"(?:un|une|ton|ta|votre|tes|vos) (?:like|pouce|commentaire|avis|question)"
        r"|\b(?:en|dans les) commentaires?\b"
        r"|\b(?:partage|partagez|enregistre|enregistrez|envoie|envoyez) "
        r"(?:cette|cet|ce|la|ma) (?:vidéo|épisode|short|post)"
        r"|\b(?:clique|cliquez|appuie|appuyez) (?:sur|ici)\b"
        r"|\blien (?:est )?(?:en|dans (?:la|ma)) (?:bio|description)\b"
        r"|\b(?:inscris[- ]toi|inscrivez[- ]vous)\b",
        re.IGNORECASE,
    ),
    "en": re.compile(
        r"\bsubscribe\b"
        r"|\bfollow (?:me|us|for|along|this)\b"
        r"|\b(?:drop|leave) (?:a|me a|your) (?:comment|like|question)"
        r"|\b(?:hit|smash|tap|press) (?:the|that) (?:like|subscribe|follow|bell)"
        r"|\b(?:in the comments|comment below)\b"
        r"|\b(?:share|save|send) this (?:video|short|post|with|to)\b"
        r"|\blink (?:is )?in (?:the|my) (?:bio|description)\b"
        r"|\bsign up\b",
        re.IGNORECASE,
    ),
}


class Caption(NamedTuple):
    start_seconds: float
    text: str


def parse_json3(content: bytes) -> list[Caption]:
    """YouTube's own format. Each word has its time, so three seconds are three seconds."""
    captions = []
    for event in json.loads(content)["events"]:
        if event.get("aAppend"):  # Only scrolls the previous line.
            continue
        for index, segment in enumerate(event.get("segs", [])):
            start = (event["tStartMs"] + segment.get("tOffsetMs", 0)) / 1000
            captions.append(Caption(start, (" " if index == 0 else "") + segment["utf8"]))
    return captions


def parse_vtt(content: bytes) -> list[Caption]:
    """VTT or SRT cues: a cue may run past the opening it starts in."""

    def seconds(stamp: str) -> float:
        parts = [float(p) for p in stamp.replace(",", ".").split(":")]
        return sum(p * 60**i for i, p in enumerate(reversed(parts)))

    lines = content.decode("utf-8-sig", errors="replace").splitlines()
    captions, index = [], 0
    while index < len(lines):
        timing = _TIMING.fullmatch(lines[index].strip())
        index += 1
        if timing is None:
            continue
        # Only an empty line ends a cue; one holding a space does not.
        text = []
        while index < len(lines) and lines[index]:
            text.append(lines[index])
            index += 1
        caption = Caption(seconds(timing[1]), " " + " ".join(text))
        if not captions or captions[-1].text.split() != caption.text.split():
            captions.append(caption)
    return captions


def _spoken(captions: list[Caption], max_chars: int) -> str:
    # Joined before cleaning: a fence or an address may be spread over several captions.
    text = _SOUND_TAG.sub(" ", "".join(c.text for c in captions))
    return clean_untrusted_text(text, max_chars)


def _call_to_action(text: str, lang: str) -> str | None:
    """The last request, with the words around it."""
    pattern = _CTA.get(lang[:2])
    match = None if pattern is None else next(reversed(list(pattern.finditer(text))), None)
    if match is None:
        return None
    start = text.rfind(" ", 0, max(0, match.start() - 60)) + 1
    end = text.find(" ", match.end() + 100)
    return text[start : end if end != -1 else None]


def analyze_captions(
    captions: list[Caption], track: str, settings: NicheSettings, *, word_timing: bool
) -> VideoAnalysis:
    captions = sorted(captions, key=lambda c: c.start_seconds)
    text = _spoken(captions, 10_000)
    if not text:
        return VideoAnalysis(limitations=["captions_unavailable", "no_visual_or_audio_analysis"])
    opening = [c for c in captions if c.start_seconds < settings.niche_hook_seconds]
    windows: dict[int, list[Caption]] = {}
    for caption in captions:
        windows.setdefault(int(caption.start_seconds // _WINDOW_SECONDS), []).append(caption)
    transcript, size, complete = [], 0, True
    for number, content in windows.items():
        spoken = _spoken(content, 400)
        if size + len(spoken) > settings.niche_transcript_chars:
            complete = False
            break
        if spoken:
            size += len(spoken)
            transcript.append(TranscriptWindow(at=number * _WINDOW_SECONDS, text=spoken))
    return VideoAnalysis(
        subtitles_status="available",
        subtitle_language=track,
        hook_text=_spoken(opening, 200) or None,
        cta_text=_call_to_action(text, track),
        transcript=transcript,
        limitations=[
            "captions_may_be_automatic",
            *([] if word_timing else ["hook_may_run_past_three_seconds"]),
            *([] if complete else ["end_of_transcript_not_analyzed"]),
            "cta_is_text_match_not_verified_intent",
            "no_visual_or_audio_analysis",
        ],
    )
