"""The music of one clip, composed on its own edit."""

from __future__ import annotations

from array import array
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any

import numpy as np

from .desk import UNDER_VOICE_DB, Desk
from .events import SAME_MS, Story, read_story
from .grid import Grid, choose
from .listen import listen
from .sheet import heat_at, sheet, tonic_of
from .sounds import SR
from .styles import STYLES

# The temperament of a clip, and the style that plays it.
MOODS = {
    "unease": "clock", "tension": "clock", "suspense": "clock",
    "energy": "street", "business": "street", "revelation": "street",
    "sadness": "piano", "tenderness": "piano", "hope": "piano",
}
# Noises the music now plays itself, on the beat and in its own key.
PLAYED = ("impact", "riser", "heartbeat", "pop")


def compose(
    timeline: Mapping[str, Any], voice: Sequence[float] | np.ndarray, *, mood: str, seed: int = 1,
    move: bool = True, under_voice_db: float = UNDER_VOICE_DB,
) -> tuple[np.ndarray, dict[str, Any]]:
    """The music of a clip and the timeline that goes with it.

    ``voice`` is the voice as it is laid in the clip: 48 kHz stereo, one row per instant, or
    interleaved. ``mood`` is one of ``MOODS``, or the name of a style. The music comes back as
    32-bit floats, one row per instant, exactly as long as the clip, and at its final level: add
    it to that same voice, with nothing else to set.
    """
    style = STYLES.get(MOODS.get(mood, mood))
    if style is None:
        raise ValueError(f"unknown mood {mood!r}: one of {', '.join([*MOODS, *STYLES])}")
    frames = round(int(timeline["duration"]) * SR / 1000)
    heard = listen(_rows(voice), frames)
    story = read_story(timeline)
    grid = choose(story, style.tempo, move=move)
    story = grid.story
    page = sheet(story, grid, heard, tonic_of(heard.height, style.from_voice), seed, frames)
    desk = Desk(frames, style.strips(), echo_s=grid.beat_s * 0.75, room=style.room,
                colour=style.colour)
    style.play(page, desk)
    silences = [(grid.times[a], grid.times[b]) for a, b in grid.stops]
    heat = np.array([heat_at(story, n / 100) for n in range(len(heard.level))])
    music, facts = desk.mix(heard, silences, heat, under_voice_db)
    line = _recut(timeline, grid)
    line["sounds"] = _without_doubles(line.get("sounds") or [], story)
    line["music"] = {"file": "", "from": 0, "silences": [
        {"at": round(1000 * a), "until": round(1000 * b)} for a, b in silences]}
    line["_score"] = {
        "style": style.name, "bpm": round(60 / grid.beat_s, 1), "bend": round(grid.bend, 4),
        "tonic_hz": round(page.tonic, 2), "voice_hz": round(heard.height, 1), **facts,
        "hits": [{"at": round(1000 * hit.at), "kind": hit.event.kind, "moved": hit.moved_ms}
                 for hit in grid.hits],
        "beside": [{"at": event.at, "kind": event.kind} for event in grid.beside],
        "bars": [round(float(1000 * grid.times[k])) for k in grid.bars],
    }
    return music.T.copy(), line


def _rows(voice: Sequence[float] | np.ndarray) -> np.ndarray:
    x = np.frombuffer(voice, np.float32) if isinstance(voice, array) else np.asarray(
        voice, np.float32)
    return x.reshape(-1, 2) if x.ndim == 1 else x


def _recut(timeline: Mapping[str, Any], grid: Grid) -> dict[str, Any]:
    """The pictures moved to the beat, two frames at most. The lips stay with the voice: what is
    moved is the instant we look elsewhere, never what is seen at that instant."""
    line = deepcopy(dict(timeline))
    pictures, sounds, bands = (line.get(track) or [] for track in ("pictures", "sounds", "bands"))
    for hit in grid.hits:
        n, by = hit.event.picture, hit.moved_ms
        if n is None or not by:
            continue
        before, after = pictures[n - 1], pictures[n]
        was = after["at"]
        before["until"] += by
        after["at"] += by
        for view in (after, *(after.get("stack") or ())):
            if not view.get("freeze"):
                view["from"] = round(view["from"] + by * (view.get("speed") or 1))
        for sound in sounds:
            if abs(sound["at"] - was) <= 20:
                sound["at"] += by
        for band, edge in ((band, edge) for band in bands for edge in ("at", "until")):
            if band[edge] == was:     # what came or left with a picture still does
                band[edge] += by
    return line


def _without_doubles(sounds: list[dict[str, Any]], story: Story) -> list[dict[str, Any]]:
    """The noises the music does not play. In a silence of the music, they stay."""
    return [sound for sound in sounds if sound["kind"] not in PLAYED or any(
        stop.at <= sound["at"] < stop.back - SAME_MS for stop in story.stops)]
