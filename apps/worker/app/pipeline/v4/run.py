"""The editor V4 from one end to the other: an episode goes in, timelines ready to render come out.

    read    the scenes a scout sees, and every passage of the episode sorted by a blind judge
    write   plain cuts of the best places, bolder ideas for the very best ones
    fight   every script against the others, blind
    tell    for each story: several openings, two versions, the voice, the pictures, the title

There is one way out to the models, `Desk.ask`, so the lab, the tests and the product run the same
code: only what stands behind it changes. An answer that never comes, or that cannot be used, costs
one version; a story without any version leaves its place to the next best script. Nothing here
chooses a moment, a sentence or a cut by itself.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from ...providers.base import ProviderError
from . import cut as cutting
from . import dress as dressing
from . import duel, ideas, opening, passages, scout, straight, timeline
from .cut import Cut
from .dress import Dress
from .ideas import Idea
from .material import Face, Material, extract_text
from .opening import Marks
from .scout import Moment
from .timeline import Bed

READ, WRITE, JUDGE = "read", "write", "judge"


@dataclass(frozen=True)
class Step:
    """One kind of question: who answers it, how hard they think, how long the answer may be."""

    name: str
    role: str
    effort: str = "high"
    max_tokens: int = 16_000
    web: bool = False


SCOUT = Step("scout", READ)
SPLIT = Step("split", READ, "medium")
DUEL = Step("duel", JUDGE, "medium", 6_000)
PLAIN = Step("plain", WRITE, max_tokens=20_000)
IDEAS = Step("ideas", WRITE, max_tokens=20_000)
OPENING = Step("opening", WRITE, max_tokens=20_000)
CUT = Step("cut", WRITE)
CHECK = Step("check", JUDGE, "medium", 6_000)
DRESS = Step("dress", WRITE)

Send = Callable[[Step, str, str, str], Awaitable[Any]]  # (step, system, text, about) -> its JSON

SORT_ROUNDS, FIGHT_ROUNDS = 6, 5
PLACES_PER_STORY, FEWEST_PLACES, MOST_PLACES = 6, 12, 24  # places that get plain cuts
IDEAS_PER_STORY, MOST_IDEAS = 2, 8  # places that also get bolder ideas
SPARE_STORIES = 2
VERSIONS = 2
OPENING_TRIES = CUT_TRIES = DRESS_TRIES = 2


class NothingToEdit(Exception):
    """No scene of the episode can stand alone, or nobody could read it."""


def _forget(name: str, value: Any) -> None:
    """Nobody asked for the working papers."""


@dataclass
class Desk:
    """What the editor has in front of it for one episode."""

    m: Material
    send: Send
    brief: dict[str, Any]
    dossier: str = ""  # what breaks through for this campaign
    models: str = ""  # real clips taken apart
    seen: str = ""  # real pairs with their result, for the judge
    doubtful: Sequence[int] = ()  # words the transcription is unsure of
    moods: Mapping[str, str] = field(default_factory=dict)  # a music bed -> what it makes one feel
    beds: Mapping[str, Bed] = field(default_factory=dict)
    sound_seconds: Mapping[str, float] = field(default_factory=dict)
    keep: Callable[[str, Any], None] = _forget  # the working papers, by name
    web: bool = False  # the writer may search the web
    seed: int = 7
    at_once: int = 8

    def __post_init__(self) -> None:
        self._slots = asyncio.Semaphore(self.at_once)

    @property
    def language(self) -> str | None:
        return self.m.transcript.language

    async def ask(self, step: Step, system: str, text: str, about: str = "") -> Any:
        """The answer as JSON, or None when the model gives none: the caller goes on without it."""
        async with self._slots:
            try:
                return await self.send(step, system, text, about)
            except ProviderError as exc:
                self.keep(f"silence/{step.name}-{about or 'all'}", f"{exc.kind}: {exc}"[:300])
                return None

    async def judge(self, system: str, text: str) -> Any:
        return await self.ask(DUEL, system, text)


@dataclass
class Version:
    """One clip of a story, down to the milliseconds."""

    name: str
    kind: str  # how it opens
    asks: str  # what one wants to know at the third second
    strength: float
    cut: Cut
    marks: Marks | None
    dress: Dress
    faces: list[Face]
    timeline: dict[str, Any] = field(default_factory=dict)

    def record(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "opens_on": self.kind,
            "asks": self.asks,
            "strength": round(self.strength, 2),
            **self.cut.record(),
            "left_to_fix": self.dress.problems,
        }


@dataclass
class Story:
    name: str
    idea: Idea
    strength: float
    versions: list[Version]


async def edit(desk: Desk, *, stories: int, versions: int = VERSIONS) -> list[Story]:
    """The clips of an episode, best first: `stories` of them, `versions` of each to choose from."""
    places = await read(desk, stories=stories)
    scripts = await write(desk, places, stories=stories)
    strength = await fight(desk, scripts)
    chosen = ideas.batch(scripts, strength, count=stories + SPARE_STORIES)
    desk.keep("chosen", [{"id": n, "strength": round(strength[n], 2)} for n in chosen])
    hands = dressing.deal(desk.m, {n: scripts[n].spans for n in chosen})
    waiting, told = list(chosen), []
    while waiting and len(told) < stories:
        batch = [waiting.pop(0) for _ in range(min(len(waiting), stories - len(told)))]
        found = await asyncio.gather(
            *(tell(desk, n, scripts[n], strength[n], hands[n], versions=versions) for n in batch)
        )
        told += [story for story in found if story.versions]
    told.sort(key=lambda s: -s.strength)
    for story in told:
        for version in story.versions:
            lay_out(desk, version)
    return told


# --- read -----------------------------------------------------------------------


async def read(desk: Desk, *, stories: int) -> list[Moment]:
    """The places worth writing: the top of the sorted passages and the scout's own best scenes."""
    m, wanted = desk.m, max(FEWEST_PLACES, min(MOST_PLACES, PLACES_PER_STORY * stories))
    scouted, found = await asyncio.gather(
        desk.ask(
            SCOUT,
            scout.system_prompt(desk.language, replayed=m.heatmap is not None),
            scout.request(m, brief=desk.brief, dossier=desk.dossier, models=desk.models),
        ),
        desk.ask(SPLIT, passages.split_prompt(desk.language), passages.split_request(m)),
    )
    scenes, pieces = scout.parse(scouted, m), passages.parse(found, m)
    if not scenes and not pieces:
        raise NothingToEdit("no scene of the episode stands alone")
    strength: dict[str, float] = {}
    if pieces:
        board = await duel.play(
            {p.id: passages.text_of(m, p) for p in pieces},
            desk.judge,
            rounds=SORT_ROUNDS,
            seed=desk.seed,
            seen=desk.seen,
            halve=True,
        )
        strength = board.strengths()
    places = (
        passages.gather(m, pieces, strength, scenes, wanted=wanted)
        if pieces
        else scout.pick(scenes, m, wanted=wanted)
    )
    desk.keep("scenes", [scene.record() for scene in scenes])
    desk.keep("sorted", [{**p.record(), "strength": round(strength[p.id], 2)} for p in pieces])
    desk.keep("places", [place.record() for place in places])
    return places


# --- write ----------------------------------------------------------------------


async def write(desk: Desk, places: Sequence[Moment], *, stories: int) -> dict[str, Idea]:
    """Scripts by name: "d4a" is a plain cut of the fourth place, "4a" an idea written on it."""
    best = places[: min(MOST_IDEAS, max(1, IDEAS_PER_STORY * stories))]
    groups = [places[i : i + straight.PER_CALL] for i in range(0, len(places), straight.PER_CALL)]
    found = await asyncio.gather(
        *(_plain(desk, group) for group in groups), *(_bold(desk, place) for place in best)
    )
    scripts: dict[str, Idea] = {}
    for idea in (idea for group in found for idea in group):
        stem = f"{'d' if idea.form == straight.FORM else ''}{idea.moment + 1}"
        letter = next(x for x in "abcdefgh" if f"{stem}{x}" not in scripts)
        scripts[f"{stem}{letter}"] = idea
    if not scripts:
        raise NothingToEdit("no script could be written")
    desk.keep("scripts", {name: idea.record() for name, idea in scripts.items()})
    return scripts


async def _plain(desk: Desk, group: Sequence[Moment]) -> list[Idea]:
    m = desk.m
    seen = [(place, *ideas.passage(m, place, doubtful=desk.doubtful)) for place in group]
    answer = await desk.ask(
        PLAIN,
        straight.system_prompt(desk.language),
        straight.request(
            [(place, text) for place, _, text in seen], brief=desk.brief, dossier=desk.dossier
        ),
        about=f"{group[0].rank + 1}-{group[-1].rank + 1}",
    )
    return straight.parse(answer, m, [(place, spans) for place, spans, _ in seen])


async def _bold(desk: Desk, place: Moment) -> list[Idea]:
    spans, text = ideas.passage(desk.m, place, doubtful=desk.doubtful)
    answer = await desk.ask(
        replace(IDEAS, web=desk.web),
        ideas.system_prompt(desk.language, web=desk.web),
        ideas.request(place, text, brief=desk.brief, dossier=desk.dossier, models=desk.models),
        about=str(place.rank + 1),
    )
    return ideas.parse(answer, desk.m, spans, place.rank, form=place.form)


# --- fight ----------------------------------------------------------------------


async def fight(desk: Desk, scripts: Mapping[str, Idea]) -> dict[str, float]:
    board = await duel.play(
        {name: ideas.text_of(idea) for name, idea in scripts.items()},
        desk.judge,
        rounds=FIGHT_ROUNDS,
        seed=desk.seed,
        seen=desk.seen,
        halve=True,
    )
    desk.keep("duels", [duel_.__dict__ for duel_ in board.duels])
    return board.strengths()


# --- tell -----------------------------------------------------------------------


async def tell(
    desk: Desk, name: str, idea: Idea, strength: float, faces: list[Face], *, versions: int
) -> Story:
    """The versions of one story, the favourite first."""
    clips, power, marks = await openings(desk, name, idea)
    made = await finished(desk, name, clips, power, marks, faces, versions=versions)
    return Story(name, idea, strength, made)


async def finished(
    desk: Desk,
    name: str,
    clips: Mapping[str, opening.Opening],
    power: Mapping[str, float],
    marks: Marks | None,
    faces: list[Face],
    *,
    versions: int,
) -> list[Version]:
    """The best openings, brought to the end. One that cannot be finished gives its place to the
    next one that begins on other words."""
    order = opening.versions({k: o.idea for k, o in clips.items()}, power, count=len(clips))
    made: list[Version] = []
    while order and len(made) < versions:
        batch = [order.pop(0) for _ in range(min(len(order), versions - len(made)))]
        found = await asyncio.gather(
            *(
                finish(desk, f"{name}-{k}", clips[k], marks, power.get(k, 0.0), faces)
                for k in batch
            )
        )
        made += [version for version in found if version]
    return made


async def openings(
    desk: Desk, name: str, idea: Idea
) -> tuple[dict[str, opening.Opening], dict[str, float], Marks | None]:
    """The same story begun several ways, and how strong each whole clip is. The code refuses the
    ones that come too late or say too much; the judge only chooses between those that pass."""
    text = extract_text(desk.m, idea.spans, doubtful=desk.doubtful)
    kept: list[opening.Opening] = []
    marks, refused = None, []
    for _ in range(OPENING_TRIES):
        answer = await desk.ask(
            OPENING,
            opening.system_prompt(desk.language),
            opening.request(idea, text, brief=desk.brief, refused=refused),
            about=name,
        )
        named, found, refused = opening.parse(answer, desk.m, idea)
        marks, kept = named or marks, kept + found
        if len(kept) >= VERSIONS:
            break
    clips = {f"o{k}": o for k, o in enumerate(kept, 1)}
    # the clip as it was stays in the race when nothing is wrong with it, or when it is all we have
    if not clips or (marks and not opening.faults(idea, marks, desk.m)):
        clips["o0"] = opening.Opening("comme avant", idea)
    words = {k: ideas.text_of(o.idea) for k, o in clips.items()}
    power = (await duel.compare(words, desk.judge)).strengths() if len(words) > 1 else {}
    desk.keep(
        f"openings/{name}",
        {
            "marks": marks.__dict__ if marks else None,
            "refused": refused,
            "openings": {k: {**o.record(), "strength": power.get(k)} for k, o in clips.items()},
        },
    )
    return clips, power, marks


async def finish(
    desk: Desk,
    name: str,
    opened: opening.Opening,
    marks: Marks | None,
    strength: float,
    faces: list[Face],
) -> Version | None:
    """The voice, then the pictures on it. None when nobody would vouch for what is heard."""
    voice = await cut_voice(desk, name, opened.idea, marks)
    if voice is None:
        return None
    shown = await dress(desk, name, voice, faces)
    return Version(name, opened.kind, opened.asks, strength, voice, marks, shown, faces)


async def cut_voice(desk: Desk, name: str, idea: Idea, marks: Marks | None) -> Cut | None:
    """The voice without a word too many. Every cut is read by somebody else; when none is
    accepted, the opening as it was written is used, provided that reader accepts it."""
    text = extract_text(desk.m, idea.spans, doubtful=desk.doubtful)
    first, now, refused, log = ideas.text_of(idea), idea, "", []
    for _ in range(CUT_TRIES):
        answer = await desk.ask(
            CUT,
            cutting.system_prompt(),
            cutting.request(now, text, brief=desk.brief, refused=refused),
            about=name,
        )
        cut, refused = cutting.parse(answer, desk.m, now)
        if cut:
            refused = await _against(desk, name, cut, marks, first)
            now = replace(now, pieces=cut.pieces, voice=cut.voice, strip=cut.strip)
        log.append({"refused": refused, "cut": cut.record() if cut else None})
        if cut and not refused:
            break
    else:
        cut = Cut(idea, idea.pieces, idea.voice, idea.strip)
        refused = await _against(desk, name, cut, marks, first)
        log.append({"refused": refused, "cut": cut.record()})
        cut = None if refused else cut
    desk.keep(f"voice/{name}", log)
    return cut


async def _against(desk: Desk, name: str, cut: Cut, marks: Marks | None, first: str) -> str:
    """What is wrong with a voice, or nothing: the reader, then the clock, then the blind judge."""
    answer = await desk.ask(
        CHECK, cutting.check_prompt(), cutting.check_request(cut, desk.m), about=name
    )
    wrong = cutting.refusal(answer)
    if not wrong and marks:  # the cut may not undo what the opening is for
        now = replace(cut.idea, pieces=cut.pieces, voice=cut.voice, strip=cut.strip)
        wrong = " ; ".join(opening.faults(now, marks, desk.m))
    after = " ".join(word.text for word in cut.voice.spoken)
    if not wrong and after != first and (weaker := await duel.lost_by(after, first, desk.judge)):
        wrong = f"Un juge à l'aveugle préfère le clip d'avant ta coupe : {weaker}"
    return wrong


async def dress(desk: Desk, name: str, cut: Cut, faces: list[Face]) -> Dress:
    """What is seen, read and heard besides the voice. Without a usable answer, the plain one."""
    best: Dress | None = None
    previous, problems = None, None
    for _ in range(DRESS_TRIES):
        answer = await desk.ask(
            DRESS,
            dressing.system_prompt(desk.moods, mirrors=desk.m.mirrors),
            dressing.request(
                cut, desk.m, faces, brief=desk.brief, previous=previous, problems=problems
            ),
            about=name,
        )
        shown = dressing.parse(answer, desk.m, cut, faces, desk.moods)
        desk.keep(f"dress/{name}", {"answer": answer, "left": shown.problems if shown else None})
        if shown and (best is None or len(shown.problems) <= len(best.problems)):
            best = shown
        if shown and not shown.problems:
            break
        previous = answer
        problems = shown.problems if shown else ["Réponds avec un seul objet JSON, complet."]
    return best or dressing.plain(desk.m, cut.voice)


def lay_out(desk: Desk, version: Version) -> dict[str, Any]:
    """The timeline the renderer reads. One that would render wrong says so in its problems."""
    version.timeline = timeline.build(
        desk.m, version.cut, version.dress, version.faces, dict(desk.sound_seconds), desk.beds
    )
    if wrong := timeline.faults(version.timeline):
        version.dress.problems.extend(wrong)
    desk.keep(f"timeline/{version.name}", version.timeline)
    return version.timeline
