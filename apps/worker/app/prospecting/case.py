"""What the writer of a message may know, and nothing else.

A clip was cut from the video of somebody who has never heard of us. The message that goes with it
is worth sending only when nobody could have written it without seeing the clip, so everything it
says comes from here: the words heard in the clip, the minute they are at in the video, what is
known of the person with its source, and what the sender says of themselves. `flaws.py` reads the
same text: what is not in it was made up, and goes back to the writer.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

AROUND_CHARS = 700  # what is heard just before the clip: enough to understand it
HEARD_CHARS = 1400  # of the clip
OPENING_WORDS = 16  # of another moment of the video
OPENING_CHARS = 260  # of the other version: enough to say what happens in it, not to quote a scrap
OTHERS_WRITTEN = 6  # messages already written to other people that the writer is shown


@dataclass(frozen=True)
class Road:
    """How a message travels. It decides its length, and whether the clip can go with it."""

    key: str
    least: int  # words
    most: int
    carries: bool  # the clip, or a link to it, goes with the first message
    chars: int = 1000


# A stranger may write once on Instagram, and only words, until they are accepted; TikTok takes no
# picture and no video in a first message; a free LinkedIn invitation holds 200 characters
# (TechCrunch, 3 August 2023 and 29 August 2025; LinkedIn's help page a563153, read on 29 December
# 2026).
REQUEST = Road("request", 18, 45, False)
NOTE = Road("note", 14, 36, False, chars=200)
DIRECT = Road("direct", 22, 55, True)
EMAIL = Road("email", 45, 100, True, chars=1400)

# Once they answered, or in the same thread: short, with a clip under it.
REPLY = Road("reply", 9, 45, True)
# To what they said, in their own words: nothing goes with it.
ANSWER = Road("answer", 6, 60, False)

NETWORKS = {  # the name it is given in the message to the writer, and the road it takes
    "instagram": ("Instagram", REQUEST),
    "tiktok": ("TikTok", REQUEST),
    "linkedin": ("LinkedIn", NOTE),
    "discord": ("Discord", DIRECT),
    "x": ("X", DIRECT),
    "email": ("e-mail", EMAIL),
    "other": ("message privé", DIRECT),
}


@dataclass(frozen=True)
class Passage:
    """Something heard in their video."""

    at: float  # seconds from the start of the video
    words: str
    who: str = ""  # who says it; empty when nobody can tell
    scene: str = ""  # what happens, written by the editor who read the whole video


@dataclass(frozen=True)
class Cut:
    """One version of the clip: its passages, in the order they are heard."""

    seconds: float
    passages: tuple[Passage, ...]

    @property
    def shown(self) -> int:
        """Its length as every player shows it: a clip of 20.8 seconds reads 0:20."""
        return int(self.seconds)

    @property
    def heard(self) -> str:
        return " ".join(passage.words for passage in self.passages)


@dataclass(frozen=True)
class Person:
    """The one who receives the message."""

    name: str  # as it is written to them; empty when nobody knows it
    close: bool = True  # French: "tu" when true, "vous" when false
    known: tuple[str, ...] = ()  # sentences that have a source


@dataclass(frozen=True)
class Sender:
    name: str
    does: str = ""  # in their own words: "je monte des clips pour des streamers"
    offers: str = ""  # what comes after a yes; never in a first message
    true: str = ""  # one true thing they may say to this person


@dataclass(frozen=True)
class Case:
    to: Person
    sender: Sender
    title: str  # of the video
    channel: str
    published: str  # "26 décembre 2026", or empty
    cuts: tuple[Cut, ...]  # the first is the one that is sent first
    language: str = "fr"
    scene: str = ""  # what happens in the clip, by the editor who chose it
    catches: str = ""  # what stops somebody who scrolls past it, by the same
    doubt: str = ""  # their reserves: a word misheard, a figure that has aged
    around: str = ""  # what is heard just before the moment
    others: tuple[Passage, ...] = ()  # other moments of the same video, worth a clip
    before: str = ""  # the message this person already received, or the whole conversation
    answer: str = ""  # what they just said, pasted by the sender
    seen: bool = False  # the second of the cuts is one they already received
    elsewhere: tuple[str, ...] = ()  # what the sender already wrote to other people, last first


def minute(seconds: float) -> str:
    """The minute a player shows: "7:33", "1:12:40"."""
    whole = max(0, int(seconds))
    hours, rest = divmod(whole, 3600)
    minutes, left = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{left:02d}" if hours else f"{minutes}:{left:02d}"


def _passage(passage: Passage) -> str:
    who = f"{passage.who} : " if passage.who else ""
    return f"{minute(passage.at)}  {who}{passage.words.strip()}"


def _version(cut: Cut) -> str:
    lines, left = [], HEARD_CHARS
    for passage in cut.passages:
        if left <= 0:
            break
        lines.append(_passage(passage)[: max(left, 40)])
        left -= len(passage.words)
    heard = "\n".join(lines)
    return f"Il dure {cut.shown} secondes. Dans l'ordre où on l'entend :\n{heard}"


def _moment(passage: Passage) -> str:
    """Another place of the video: what happens there when somebody wrote it down."""
    if not passage.scene:
        return _passage(passage)
    said = " ".join(passage.words.split()[:OPENING_WORDS])
    return f"{minute(passage.at)}  {passage.scene} On y entend : {said}"


def _opening(cut: Cut) -> str:
    """How the other version begins: all a message ever says of it. Whole sentences when it can:
    half a sentence is quoted as it is, and nobody understands it."""
    first = cut.passages[0]
    said = first.words.strip()
    if len(said) > OPENING_CHARS:
        whole = re.match(rf".{{60,{OPENING_CHARS}}}[.!?…](?=\s)", said, re.S)
        said = whole.group() if whole else said[:OPENING_CHARS].rsplit(" ", 1)[0] + " […]"
    return _passage(Passage(first.at, said, first.who))


def the_other(case: Case) -> Case:
    """The same case, when it is the second version that goes with the message."""
    if len(case.cuts) < 2:
        return case
    return replace(case, cuts=(case.cuts[1], case.cuts[0]), seen=True)


def brings_the_other(network: str, kind: str, versions: int) -> bool:
    """Whether the second version travels. A reminder brings it, and so does a yes where the first
    message already had a clip under it: they have seen that one."""
    seen = kind == "again" or (kind == "clip" and NETWORKS[network][1].carries)
    return seen and versions > 1


def road_of(network: str, kind: str = "first") -> Road:
    """A first message travels as its network lets it; the next ones are answers."""
    return NETWORKS[network][1] if kind == "first" else ANSWER if kind == "reply" else REPLY


def told(case: Case) -> str:
    """Everything the writer is given, in words. The checks read this text too."""
    to, sender = case.to, case.sender
    parts = [
        "À QUI\n"
        + (f"Son nom, tel qu'on l'écrit : {to.name}" if to.name else "Son nom n'est pas connu.")
        + ("\n" + "\n".join(f"Vérifié : {fact}" for fact in to.known) if to.known else ""),
        "SA VIDÉO\n"
        + f"« {case.title} »"
        + (f", sur la chaîne {case.channel}" if case.channel else "")
        + (f", publiée le {case.published}" if case.published else ""),
        "LE CLIP, celui dont parle le message\n"
        + _version(case.cuts[0])
        + (f"\nCe qui s'y passe, noté par celui qui l'a monté : {case.scene}" if case.scene else "")
        + (f"\nCe qui y arrête quelqu'un qui passe : {case.catches}" if case.catches else "")
        + (
            f"\nSes réserves, pour toi seul : ce qui y est mis en doute ne se cite pas, et rien "
            f"de ceci ne s'écrit : {case.doubt}"
            if case.doubt
            else ""
        ),
    ]
    if len(case.cuts) > 1:
        what = (
            "LA VERSION DÉJÀ REÇUE commence par :\n"
            if case.seen
            else "UNE AUTRE VERSION DU MÊME CLIP existe. Elle ne sert que dans une question, et "
            "elle commence par :\n"
        )
        parts.append(what + _opening(case.cuts[1]))
    if case.around:
        parts.append("CE QU'ON ENTEND JUSTE AVANT, pour comprendre\n" + case.around[-AROUND_CHARS:])
    if case.others:
        parts.append(
            "D'AUTRES MOMENTS DE LA MÊME VIDÉO\n" + "\n".join(_moment(one) for one in case.others)
        )
    writes = [f"Son nom : {sender.name}"]
    if sender.does:
        writes.append(f"Ce que cette personne dit d'elle : {sender.does}")
    if sender.true:
        writes.append(f"Une chose vraie qu'elle veut dire : {sender.true}")
    if case.answer and sender.offers:  # never before somebody answered
        writes.append(f"Ce qu'elle propose à qui veut la suite : {sender.offers}")
    parts.append("QUI ÉCRIT\n" + "\n".join(writes))
    if case.before:
        parts.append("CE QUI A DÉJÀ ÉTÉ ÉCRIT\n" + case.before)
    if case.elsewhere:
        parts.append(
            "CE QUE TU AS DÉJÀ ÉCRIT À D'AUTRES PERSONNES, qui se connaissent peut-être. Rien "
            "de ce qu'on y lit ne vaut pour celle-ci. La phrase qui dit qu'un clip existe ne "
            "revient pas telle quelle. La question de la fin et ce qui dit qui tu es restent "
            "les plus simples, même déjà écrits :\n"
            + "\n".join(f"- {' '.join(one.split())}" for one in case.elsewhere[:OTHERS_WRITTEN])
        )
    if case.answer:
        parts.append("SA RÉPONSE, qu'on vient de recevoir\n" + case.answer)
    return "\n\n".join(parts)


def voices(case: Case) -> list[str]:
    """Who is heard in the clip, as far as we know."""
    return list(dict.fromkeys(p.who for p in case.cuts[0].passages if p.who))


def speaks(case: Case) -> bool:
    """Whether we know that the person written to is one of them: we were told, or the editor who
    read the whole video names them in what happens."""
    name = _first(case.to.name)
    named = [word.strip(".,;:«»()'").casefold() for word in case.scene.split()]
    return bool(name) and (name in map(_first, voices(case)) or name in named)


def _first(name: str) -> str:
    words: Sequence[str] = name.split()
    return words[0].casefold() if words else ""
