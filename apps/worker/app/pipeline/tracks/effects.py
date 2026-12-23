"""How much happens on a clip: one choice, made on a clip that exists.

``normal`` is the clip as it was written. ``calm`` keeps the cut and the faces. ``strong`` leans
on what is there: the words that hit are hit harder, and a picture from elsewhere is heard coming.

A dose never touches the voice, the cut or the length. It takes the description of a clip and
returns another one: rendered without a model, in the time of a render.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from itertools import pairwise
from statistics import mode
from typing import Any, Literal

from .looks import OVERHEAD

Effects = Literal["calm", "normal", "strong"]
Item = Mapping[str, Any]

# In a second there is room for one event. Closer than a few frames, two of them are the same.
_ROOM_MS, _TOGETHER_MS = 1000, 80
# Where nothing happens for so long on each side, a long word does.
_QUIET_MS, _LONG_WORD = 1600, 6
# How much closer a word brings the picture, and what is heard with it. Levels count from the
# voice: nothing here comes near it.
_PUNCH, _IMPACT_DB, _WHOOSH_DB = 0.12, -11, -18
# A picture taken so far from the one before is not what is being said: it illustrates it.
_ELSEWHERE_MS = 30_000
# A shorter piece of picture is a glitch.
_SHORTEST_MS = 240


def dose(timeline: Item, level: Effects) -> dict[str, Any]:
    """The same clip with less, or more, happening on it. What was given is left as it is."""
    return {"calm": _calm, "normal": dict, "strong": _strong}[level](timeline)


def _items(timeline: Item, track: str) -> Sequence[Item]:
    return timeline.get(track) or ()


# --- calm ---------------------------------------------------------------------------------


def _calm(timeline: Item) -> dict[str, Any]:
    captions = [caption for caption in _items(timeline, "captions") if not _counter(caption)]
    said = [caption for caption in captions if caption.get("style", "word") != "direction"]

    def alone(item: Item) -> bool:
        return not any(caption["at"] < item["until"] and item["at"] < caption["until"]
                       for caption in said)

    sizes = [caption["size"] for caption in captions if caption.get("style", "word") == "word"
             and "size" in caption]
    plain = {"style": "word", **({"size": mode(sizes)} if sizes else {})}
    return {
        **timeline,
        "pictures": [{**picture, "look": "none", "enter": "cut", "punch": 0}
                     for picture in _items(timeline, "pictures")],
        "captions": [{**caption, **plain} if caption.get("style") == "big" else caption
                     for caption in captions],
        # Words that nothing else writes are not an effect.
        "cards": [card for card in _items(timeline, "cards") if alone(card)],
        "messages": [message for message in _items(timeline, "messages") if alone(message)],
        "blacks": [], "rewinds": [], "sounds": [],
    }


def _counter(caption: Item) -> bool:
    """What the clip counts, written over the faces."""
    return caption.get("style") == "big" and caption["y"] < OVERHEAD


# --- strong -------------------------------------------------------------------------------


def _strong(timeline: Item) -> dict[str, Any]:
    pictures = _items(timeline, "pictures")
    events = [*_events(timeline)]
    busy = [(item["at"], item["until"]) for track in ("cards", "blacks", "rewinds", "messages")
            for item in _items(timeline, track)]

    def fits(at: int, room: int = _ROOM_MS) -> bool:
        return not any(start <= at < end for start, end in busy) and all(
            abs(at - event) <= _TOGETHER_MS or abs(at - event) >= room for event in events)

    hits, punches, sounds = _hits(timeline), [], [*_items(timeline, "sounds")]
    # The strongest first: what comes after takes the room that is left.
    for at, room in (*((at, _ROOM_MS) for at in (*hits, *_ends(timeline))),
                     *((at, _QUIET_MS) for at in _long_words(timeline))):
        if fits(at, room):
            punches.append(at)
            if at in hits and all(abs(at - sound["at"]) >= _ROOM_MS for sound in sounds):
                sounds.append({"at": at, "kind": "impact", "gain_db": _IMPACT_DB})
            events.append(at)
    for before, picture in pairwise(pictures):
        at = picture["at"]
        far = abs(picture["from"] - before["from"]) >= _ELSEWHERE_MS
        if fits(at) and (far or (picture.get("stack") and not before.get("stack"))):
            sounds.append({"at": at, "kind": "whoosh", "gain_db": _WHOOSH_DB})
            events.append(at)
    return {
        **timeline,
        "pictures": [part for picture in pictures
                     for part in _punched(picture, punches, timeline["fps"])],
        "sounds": sorted(sounds, key=lambda sound: sound["at"]),
    }


def _events(timeline: Item) -> Iterator[int]:
    """When something already happens."""
    for track in ("sounds", "cards", "blacks", "rewinds", "messages"):
        yield from (item["at"] for item in _items(timeline, track))
    before: Item = {}
    for picture in _items(timeline, "pictures"):
        if (picture.get("punch") or picture.get("enter", "cut") != "cut"
                or picture.get("look", "none") != before.get("look", "none")):
            yield picture["at"]
        before = picture


def _hits(timeline: Item) -> list[int]:
    """When a word that hits is said."""
    return [caption["at"] for caption in _items(timeline, "captions")
            if caption.get("style") == "big" and not _counter(caption)]


def _words(timeline: Item) -> list[Item]:
    return [word for caption in _items(timeline, "captions")
            for word in caption.get("words") or ()]


def _ends(timeline: Item) -> list[int]:
    """When the last word of a sentence is said."""
    return [word["at"] for word in _words(timeline) if word["text"][-1:] in ("?", "!", ".", "…")]


def _long_words(timeline: Item) -> list[int]:
    """When the long words are said, the longest first."""
    letters = [(sum(map(str.isalpha, word["text"])), word["at"]) for word in _words(timeline)]
    return [at for long, at in sorted(letters, key=lambda one: (-one[0], one[1]))
            if long >= _LONG_WORD]


def _punched(picture: Item, punches: Sequence[int], fps: float) -> Iterator[Item]:
    """A picture that comes closer on each of these moments: cut there, it goes on where it was,
    as close as it was."""
    if picture.get("punch"):
        picture = {**picture, "punch": max(picture["punch"], _PUNCH)}
    for at in sorted(punches):
        frame = 1000 / fps
        at = round(round(at / frame) * frame)
        if picture["at"] <= at < picture["at"] + _SHORTEST_MS <= picture["until"]:
            picture = {**picture, "punch": _PUNCH}
        elif (picture["at"] < at <= picture["until"] - _SHORTEST_MS
              and _steady(picture) and at - picture["at"] >= _SHORTEST_MS):
            before, picture = _split(picture, at)
            yield before
            picture = {**picture, "punch": _PUNCH, "enter": "cut"}
    yield picture


def _views(picture: Item) -> Sequence[Item]:
    return picture.get("stack") or (picture,)


def _steady(picture: Item) -> bool:
    """A view that pulls back is not brought closer."""
    return all(view.get("zoom_to", 1.0) >= 1 for view in _views(picture))


def _split(picture: Item, at: int) -> tuple[Item, Item]:
    """The same picture in two parts. Played one after the other, nobody sees where."""
    done = (at - picture["at"]) / (picture["until"] - picture["at"])

    def view(one: Item) -> tuple[Item, Item]:
        x, y, zoom = one["crop"]
        ends = one.get("zoom_to", 1.0)
        there = 1 + (ends - 1) * done
        run = 0 if one.get("freeze") else (at - picture["at"]) * one.get("speed", 1.0)
        return ({**one, "zoom_to": there},
                {**one, "from": one["from"] + run, "crop": [x, y, zoom * there],
                 "zoom_to": ends / there})

    first, second = view(picture)
    if picture.get("stack"):
        parts = [view(one) for one in picture["stack"]]
        first = {**first, "stack": [one for one, _ in parts]}
        second = {**second, "stack": [other for _, other in parts]}
    return {**first, "until": at}, {**second, "at": at}
