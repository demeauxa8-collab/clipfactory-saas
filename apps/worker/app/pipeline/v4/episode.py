"""The material of the editor, from a video nobody opened: its words, its silences, its shots, its
faces, what is heard besides the words. And who is who in it, once its campaign knows.
"""

from __future__ import annotations

from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from ...models import AudienceHeatmap, Transcript
from ..clauses import build_clauses
from ..phrases import punctuation_marks
from ..shot_names import name_them
from ..shot_picks import bank
from ..shot_plans import read_plans
from ..sound_marks import read_envelope, read_marks
from ..word_clock import true_clock
from .asking import together
from .campaign import Campaign
from .loudness import Gaps, Loudness
from .material import Face, Heard, Material, Seen, frame, shot_from

UNSURE = 0.35  # under this, the transcription itself doubts of its word
STILL = 0.8  # seconds of lips that do not move in a shot: less is a breath between two words


async def look_ahead(source: str, *, workdir: Path) -> dict[str, Any]:
    """The shots and the people of a video: minutes of work that need nothing but the file. The
    pipeline starts it before the words are known, and `read_episode` takes it where it is."""
    workdir.mkdir(parents=True, exist_ok=True)
    return await read_plans(source, workdir=str(workdir / "eye"))


async def read_episode(
    source: str,
    transcript: Transcript,
    *,
    heatmap: AudienceHeatmap | None,
    workdir: Path,
    seen: Awaitable[dict[str, Any]] | None = None,
) -> tuple[Material, list[dict[str, Any]]]:
    """The episode as it was heard and seen, with people called "personne 1", and the faces of
    these people. What takes minutes to measure stays in `workdir` for the next attempt. `seen`:
    the picture, when somebody is already looking at it.

    Raises RuntimeError when the picture cannot be read, FFmpegError when the sound cannot."""
    workdir.mkdir(parents=True, exist_ok=True)
    # First: the silences, the phrases, the marks and the cuts all rest on the time of the words.
    transcript = await true_clock(source, transcript, workdir=str(workdir))
    envelope, sounds, plans = await together(
        read_envelope(source, str(workdir)),
        read_marks(source, transcript, workdir=str(workdir)),
        seen or look_ahead(source, workdir=workdir),
    )
    return lay_out(transcript, envelope, sounds, plans, heatmap), plans["persons"]


def lay_out(
    transcript: Transcript,
    envelope: bytes,
    sounds: Sequence[Mapping[str, Any]],
    plans: Mapping[str, Any],
    heatmap: AudienceHeatmap | None,
) -> Material:
    """The measures side by side, in the words the editor reads them."""
    marks, cameras = punctuation_marks(transcript), plans["cameras"]
    return Material(
        transcript=transcript,
        units=build_clauses(transcript, marks),
        marks=marks,
        gaps=Gaps(transcript.words, Loudness(envelope)),
        heatmap=heatmap,
        shots=sorted(
            (
                replace(shot_from(raw, cameras), listeners=_listeners(plans["persons"], raw))
                for raw in plans["shots"]
            ),
            key=lambda s: s.start,
        ),
        faces=[_face(raw) for raw in bank(plans)],
        sounds=sorted((_heard(raw) for raw in sounds), key=lambda s: s.start),
        cameras={name: camera.get("what", name) for name, camera in cameras.items()},
        turns=[(start, end, who) for start, end, who in plans["turns"]],
        seen=sorted(Seen(*face) for face in plans["faces"]),
    )


def _listeners(persons: Sequence[Mapping[str, Any]], shot: Mapping[str, Any]) -> frozenset[str]:
    """Who can be shown listening in a shot. A camera has a frame for everybody it ever filmed:
    where it moved, the frame of somebody who is not seen any more shows a wall. And whoever is
    there without a word in the whole episode may be chatting behind the speaker, or be the speaker
    seen from a side where the map did not know them: their lips have to be seen still."""

    def still(person: Mapping[str, Any]) -> float:
        both = (min(q["to"], shot["to"]) - max(q["from"], shot["from"]) for q in person["quiet"])
        return sum(max(0.0, seconds) for seconds in both)

    return frozenset(
        person["id"]
        for person in persons
        if any(seen["from"] == shot["from"] for seen in person["shots"])
        and (person["speaks"] or still(person) >= STILL)
    )


def _face(raw: Mapping[str, Any]) -> Face:
    return Face(
        raw["id"],
        raw["who"],
        raw["from"],
        raw["to"],
        raw["feels"],
        frame(raw["crop"], raw.get("zoom_max")),
        never=raw.get("never_on", ""),
        stop=int(raw.get("stop") or 0),
        eyes=raw.get("eyes_y"),
        talks=bool(raw.get("talks")),
        peak=raw.get("peak"),
        writing=raw.get("ecrit"),
        scene=raw.get("scene"),
    )


def _heard(raw: Mapping[str, Any]) -> Heard:
    return Heard(
        float(raw["from"]),
        float(raw["to"]),
        str(raw["what"]),
        int(raw.get("force") or 0),
        raw.get("kind") == "silence",
    )


def doubtful(transcript: Transcript) -> list[int]:
    """The words the transcription is unsure of, when it says so."""
    return [
        i
        for i, word in enumerate(transcript.words)
        if word.probability is not None and word.probability < UNSURE
    ]


def recognised(
    campaign: Campaign, persons: Sequence[Mapping[str, Any]], transcript: Transcript
) -> Campaign:
    """The campaign with each name on the right voice. The model that read the page has guessed who
    speaks; the video has its own proofs (the welcome, a first name, a banner), and they win. Where
    the two disagree nobody is named: the wrong name under a face is worse than none."""
    links = name_them(persons, campaign.people, transcript)
    sure = {link["name"]: who for who, link in links.items() if link["name"]}

    def voice(name: str, guess: str) -> str:
        if name in sure:
            return sure[name]
        link = links.get(guess, {})
        doubt = link.get("name") or link.get("against") or link.get("maybe", name) != name
        return "" if doubt else guess

    people = [replace(person, voice=voice(person.name, person.voice)) for person in campaign.people]
    return replace(campaign, people=tuple(people))
