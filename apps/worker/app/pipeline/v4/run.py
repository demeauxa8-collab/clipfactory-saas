"""The editor V4 from one end to the other: an episode goes in, timelines ready to render come out.

    read     the scenes a scout sees, and every passage of the episode sorted by a blind judge
    write    plain cuts of the best places, bolder ideas for the very best ones
    fight    every script against the others, blind
    tell     for each story: several openings, and the voice of two versions
    present  for all the clips together: the texts at the top, then the pictures, then the timelines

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
from . import duel, headline, ideas, music, opening, passages, rules, scout, straight, timeline
from .asking import together, trusted
from .cut import Cut
from .dress import Dress
from .ideas import Idea
from .material import Face, Material, extract_text
from .opening import Marks
from .scout import Moment
from .voice import heard

READ, WRITE, JUDGE = "read", "write", "judge"


@dataclass(frozen=True)
class Step:
    """One kind of question: who answers it, how hard they think, and how long their thinking and
    their answer may be together. Four fifths of it may go into thinking hard, half into thinking
    a little.

    `max_tokens` is money held until the answer comes, and a low balance has room for little of it
    at once (openrouter.py): each step asks for what its longest answer needs, and some more.
    `tests/test_v4_run.py` keeps the longest ones seen."""

    name: str
    role: str
    effort: str = "high"
    max_tokens: int = 32_000
    web: bool = False


SCOUT = Step("scout", READ)
SPLIT = Step("split", READ, "medium", 12_000)
DUEL = Step("duel", JUDGE, "medium", 4_000)
PLAIN = Step("plain", WRITE, max_tokens=24_000)
IDEAS = Step("ideas", WRITE, "medium", 18_000)
OPENING = Step("opening", WRITE, max_tokens=18_000)
CUT = Step("cut", WRITE, max_tokens=14_000)
CHECK = Step("check", JUDGE, "medium", 4_000)
TITLE = Step("title", WRITE, "medium", 20_000)
PICK = Step("pick", JUDGE, "medium", 6_000)
MUSIC = Step("music", JUDGE, "medium", 6_000)
DRESS = Step("dress", WRITE, max_tokens=20_000)
READ_RULES = Step("read_rules", READ, "medium", 8_000)
HOLD_RULES = Step("hold_rules", JUDGE, "medium", 10_000)

Send = Callable[[Step, str, str, str], Awaitable[Any]]  # (step, system, text, about) -> its JSON

SORT_ROUNDS, FIGHT_ROUNDS = 6, 5
PLACES_PER_STORY, FEWEST_PLACES, MOST_PLACES = 6, 12, 24  # places that get plain cuts
IDEAS_PER_STORY, MOST_IDEAS = 2, 8  # places that also get bolder ideas
LETTERS = "abcdefgh"  # the scripts of one place; a writer who sends more is not read further
SPARE_STORIES = 2
VERSIONS = 2
HEARD_SECONDS = 12.0  # of a place, kept with what its editor wrote about it
OPENING_TRIES = CUT_TRIES = TITLE_TRIES = PICK_TRIES = DRESS_TRIES = 2
UNPAID = 100.0  # taken from the strength of a clip whose length its campaign refuses


class NothingToEdit(Exception):
    """The episode was read, and none of its scenes can stand alone."""


class Unanswered(Exception):
    """An answer could not be used: nobody can say whether the episode is worth a clip."""


def _forget(name: str, value: Any) -> None:
    """Nobody asked for the working papers."""


async def _unwatched(name: str) -> None:
    """Nobody follows the work."""


@dataclass
class Desk:
    """What the editor has in front of it for one episode."""

    m: Material
    send: Send
    brief: dict[str, Any]
    about: str = ""  # who speaks, as the page of the video says it
    stars: Sequence[str] = ()  # the people of the video that its audience recognises
    dossier: str = ""  # what breaks through for this campaign
    models: str = ""  # real clips taken apart
    seen: str = ""  # real pairs with their result, for the judge
    doubtful: Sequence[int] = ()  # words the transcription is unsure of
    beats: Mapping[str, music.Beat] = field(default_factory=dict)  # the music that may be laid
    look: str | None = None  # how the clips are written, when their owner chose it
    rules: Sequence[rules.Rule] = ()  # of the campaign the clips are for, when it has a brief
    keep: Callable[[str, Any], None] = _forget  # the working papers, by name
    enter: Callable[[str], Awaitable[None]] = _unwatched  # told the name of each part it starts
    web: bool = False  # the writer may search the web
    seed: int = 7
    at_once: int = 8
    silences: list[ProviderError] = field(default_factory=list, init=False)  # answers of no use

    def __post_init__(self) -> None:
        self._slots = asyncio.Semaphore(self.at_once)

    @property
    def language(self) -> str | None:
        return self.m.transcript.language

    async def ask(self, step: Step, system: str, text: str, about: str = "") -> Any:
        """The answer as JSON, or None when it cannot be used: the caller goes on without it. A
        provider that went away is not one of these silences: it stops everything (door.Away)."""
        async with self._slots:
            try:
                return await self.send(step, trusted(system), text, about)
            except ProviderError as exc:
                self.silences.append(exc)
                self.keep(f"silence/{step.name}-{about or 'all'}", f"{exc.kind}: {exc}"[:300])
                return None

    def paid_first(
        self, strength: Mapping[str, float], seconds: Mapping[str, float]
    ) -> dict[str, float]:
        """A clip whose length its campaign refuses comes after all the others, however strong:
        it is only told when there is nothing else."""
        low, high = rules.seconds_allowed(self.rules)
        return {n: s if low <= seconds[n] <= high else s - UNPAID for n, s in strength.items()}

    async def judge(self, system: str, text: str) -> Any:
        return await self.ask(DUEL, system, text)

    def nothing(self, why: str) -> Exception:
        """The episode is only called empty when everybody who was asked about it answered."""
        return self.unanswered(why) if self.silences else NothingToEdit(why)

    def unanswered(self, why: str) -> Unanswered:
        """It carries the last silence, for whoever reads the journal."""
        exc = Unanswered(why)
        exc.__cause__ = self.silences[-1] if self.silences else None
        return exc


@dataclass
class Version:
    """One clip of a story, down to the milliseconds."""

    name: str
    kind: str  # how it opens
    asks: str  # what one wants to know at the third second
    strength: float
    cut: Cut
    marks: Marks | None
    faces: list[Face]
    titles: list[str] = field(default_factory=list)  # texts for the top, the one it wears first
    held: Mapping[int, rules.Verdict] = field(default_factory=dict)  # what was read of each rule
    beat: music.Beat | None = None
    dress: Dress | None = None
    timeline: dict[str, Any] = field(default_factory=dict)

    @property
    def laid(self) -> dict[str, Any] | None:
        """The beat, laid on the voice as it is now."""
        return music.under(self.cut, self.marks, self.beat) if self.beat and self.marks else None

    @property
    def left_to_fix(self) -> list[str]:
        return self.dress.problems if self.dress else []

    @property
    def words(self) -> rules.Words:
        top = self.titles[0] if self.titles else ""
        return rules.Words(heard(self.cut.voice, self.cut.spelling), top)

    def record(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "opens_on": self.kind,
            "asks": self.asks,
            "strength": round(self.strength, 2),
            **self.cut.record(),
            "titles": self.titles,
            "beat": self.beat.name if self.beat else "",
            "left_to_fix": self.left_to_fix,
        }


@dataclass
class Story:
    name: str
    idea: Idea
    strength: float
    versions: list[Version]


async def edit(desk: Desk, *, stories: int, versions: int = VERSIONS) -> list[Story]:
    """The clips of an episode, best first: `stories` of them at most, `versions` of each to choose
    from. Never empty: without a clip it says why, NothingToEdit or Unanswered."""
    await desk.enter("read")
    places, who = await read(desk, stories=stories)
    await desk.enter("write")
    scripts = await write(desk, places, stories=stories)
    await desk.enter("fight")
    strength = await fight(desk, scripts)
    strength = desk.paid_first(strength, {n: scripts[n].voice.duration for n in strength})
    chosen = ideas.batch(scripts, strength, count=stories + SPARE_STORIES)
    desk.keep("chosen", [{"id": n, "strength": round(strength[n], 2)} for n in chosen])
    hands = dressing.deal(desk.m, {n: scripts[n].spans for n in chosen})
    await desk.enter("tell")
    waiting, told = list(chosen), []
    while waiting and len(told) < stories:
        batch = [waiting.pop(0) for _ in range(min(len(waiting), stories - len(told)))]
        found = await together(
            *(tell(desk, n, scripts[n], strength[n], hands[n], versions=versions) for n in batch)
        )
        for story in found:
            story.versions = [clip for clip in story.versions if not _repeats(clip, told)]
            if story.versions:
                told.append(story)
    if not told:
        raise desk.nothing("no voice was accepted")
    told.sort(key=lambda s: -s.strength)
    await desk.enter("present")
    await present(desk, [story.versions for story in told], who=who)
    return told


def _repeats(clip: Version, told: Sequence[Story]) -> bool:
    """It says what a story already told says. The scripts of a batch were chosen apart from one
    another, but an opening may fetch its words in the air around its passage, where the next
    story lives."""
    return any(
        ideas.alike(clip.cut.voice, other.cut.voice) > ideas.MAX_SAME_WORDS
        for story in told
        for other in story.versions
    )


# --- read -----------------------------------------------------------------------


async def read(desk: Desk, *, stories: int) -> tuple[list[Moment], str]:
    """The places worth writing: the top of the sorted passages and the scout's own best scenes.
    And who one listens to, in the words of the video itself."""
    m, wanted = desk.m, max(FEWEST_PLACES, min(MOST_PLACES, PLACES_PER_STORY * stories))
    scouted, (pieces, strength) = await together(
        desk.ask(
            SCOUT,
            scout.system_prompt(
                desk.language, replayed=m.heatmap is not None, stars=bool(desk.stars)
            ),
            scout.request(m, brief=desk.brief, dossier=desk.dossier, models=desk.models),
        ),
        _sorted(desk),
    )
    scenes = scout.parse(scouted, m)
    if not scenes and not pieces:
        raise desk.nothing("no scene stands alone")
    if pieces and not strength:  # passages nobody compared are in no order
        pieces = []
        if not scenes:
            raise desk.unanswered("nobody compared the passages")
    places = (
        passages.gather(m, pieces, strength, scenes, wanted=wanted)
        if pieces
        else scout.pick(scenes, m, wanted=wanted)
    )
    desk.keep("scenes", [scene.record() for scene in scenes])
    desk.keep("sorted", [{**p.record(), "strength": round(strength[p.id], 2)} for p in pieces])
    desk.keep("places", [_noted(place, m) for place in places])
    who = "\n".join(text for text in (desk.about, scout.who_speaks(scouted, m)) if text)
    desk.keep("who", who)
    return places, who


def _noted(place: Moment, m: Material) -> dict[str, Any]:
    """A place as its editor wrote it, with its time and its first words: whoever writes about the
    video once the clip is made has neither the episode nor its clock."""
    lines = m.units[place.first : place.last + 1]
    start = lines[0].start
    return {
        **place.record(),
        "at": start,
        "until": lines[-1].end,
        "heard": " ".join(line.text for line in lines if line.start < start + HEARD_SECONDS),
    }


async def _sorted(desk: Desk) -> tuple[list[passages.Passage], dict[str, float]]:
    """Every passage of the episode and its strength for a blind judge, who does not wait for the
    scout. No strength at all when nobody compared them."""
    m = desk.m
    found = await desk.ask(
        SPLIT, passages.split_prompt(desk.language), passages.split_request(m)
    )
    pieces = passages.parse(found, m)
    if not pieces:
        return [], {}
    board = await duel.play(
        {p.id: passages.text_of(m, p) for p in pieces},
        desk.judge,
        rounds=SORT_ROUNDS,
        seed=desk.seed,
        seen=desk.seen,
        halve=True,
    )
    return pieces, board.strengths() if board.duels or len(pieces) == 1 else {}


# --- write ----------------------------------------------------------------------


async def write(desk: Desk, places: Sequence[Moment], *, stories: int) -> dict[str, Idea]:
    """Scripts by name: "d4a" is a plain cut of the fourth place, "4a" an idea written on it."""
    best = places[: min(MOST_IDEAS, max(1, IDEAS_PER_STORY * stories))]
    groups = [places[i : i + straight.PER_CALL] for i in range(0, len(places), straight.PER_CALL)]
    found = await together(
        *(_plain(desk, group) for group in groups), *(_bold(desk, place) for place in best)
    )
    scripts: dict[str, Idea] = {}
    for idea in (idea for group in found for idea in group):
        stem = f"{'d' if idea.form == straight.FORM else ''}{idea.moment + 1}"
        letter = next((x for x in LETTERS if f"{stem}{x}" not in scripts), None)
        if letter:
            scripts[f"{stem}{letter}"] = idea
    if not scripts:
        raise desk.nothing("no script could be written")
    desk.keep("scripts", {name: idea.record() for name, idea in scripts.items()})
    return scripts


async def _plain(desk: Desk, group: Sequence[Moment]) -> list[Idea]:
    m = desk.m
    seen = [(place, *ideas.passage(m, place, doubtful=desk.doubtful)) for place in group]
    answer = await desk.ask(
        PLAIN,
        straight.system_prompt(desk.language, stars=bool(desk.stars)),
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
        ideas.system_prompt(desk.language, web=desk.web, stars=bool(desk.stars)),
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
    if len(scripts) > 1 and not board.duels:
        raise desk.unanswered("nobody compared the scripts")
    desk.keep("duels", [duel_.__dict__ for duel_ in board.duels])
    return board.strengths()


# --- tell -----------------------------------------------------------------------


async def tell(
    desk: Desk, name: str, idea: Idea, strength: float, faces: list[Face], *, versions: int
) -> Story:
    """The voices of one story, the favourite first."""
    clips, power, _ = await openings(desk, name, idea)
    made = await voiced(desk, name, clips, power, faces, versions=versions)
    return Story(name, idea, strength, made)


async def voiced(
    desk: Desk,
    name: str,
    clips: Mapping[str, opening.Opening],
    power: Mapping[str, float],
    faces: list[Face],
    *,
    versions: int,
) -> list[Version]:
    """The best openings whose voice somebody vouches for. One that is refused gives its place to
    the next one that begins on other words."""
    order = opening.versions({k: o.idea for k, o in clips.items()}, power, count=len(clips))
    made: list[Version] = []
    while order and len(made) < versions:
        batch = [order.pop(0) for _ in range(min(len(order), versions - len(made)))]
        chosen = [(f"{name}-{k}", clips[k], power.get(k, 0.0)) for k in batch]
        cuts = await together(*(cut_voice(desk, n, o.idea, o.marks) for n, o, _ in chosen))
        for (n, o, strength), cut in zip(chosen, cuts, strict=True):
            # a cut may take out the very sentence that made an opening another one
            if cut and not any(opening.same_start(cut.voice, v.cut.voice) for v in made):
                made.append(Version(n, o.kind, o.asks, strength, cut, o.marks, faces))
    return made


async def openings(
    desk: Desk, name: str, idea: Idea
) -> tuple[dict[str, opening.Opening], dict[str, float], Marks | None]:
    """The same story begun several ways, how strong each whole clip is, and the marks named last.
    The code refuses the ones that come too late or say too much; the judge only chooses between
    those that pass."""
    text = extract_text(desk.m, idea.spans, doubtful=desk.doubtful)
    kept: list[opening.Opening] = []
    marks, refused = None, []
    for _ in range(OPENING_TRIES):
        answer = await desk.ask(
            OPENING,
            opening.system_prompt(desk.language, stars=bool(desk.stars)),
            opening.request(idea, text, brief=desk.brief, refused=refused),
            about=name,
        )
        named, found, refused = opening.parse(answer, desk.m, idea)
        marks, kept = named or marks, kept + found
        if len(kept) >= VERSIONS:
            break
    clips = {f"o{k}": o for k, o in enumerate(kept, 1)}
    # the clip as it was stays in the race when nothing is wrong with it, or when it is all we have
    if not clips or (marks and not opening.faults(idea, marks)):
        clips["o0"] = opening.Opening("comme avant", idea, marks=marks)
    words = {k: ideas.text_of(o.idea) for k, o in clips.items()}
    power = (await duel.compare(words, desk.judge)).strengths() if len(words) > 1 else {}
    power = desk.paid_first(power, {k: clips[k].idea.voice.duration for k in power})
    desk.keep(
        f"openings/{name}",
        {
            "marks": marks.__dict__ if marks else None,
            "refused": refused,
            "openings": {k: {**o.record(), "strength": power.get(k)} for k, o in clips.items()},
        },
    )
    return clips, power, marks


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
        cut, refused = cutting.parse(answer, desk.m, idea)  # held to the opening that won
        if cut:
            refused = await _against(desk, name, cut, marks, first)
            now = replace(now, pieces=cut.pieces, voice=cut.voice)
        log.append({"refused": refused, "cut": cut.record() if cut else None})
        if cut and not refused:
            break
    else:
        cut = Cut(idea, idea.pieces, idea.voice)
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
        now = replace(cut.idea, pieces=cut.pieces, voice=cut.voice)
        wrong = " ; ".join(opening.faults(now, marks))
    after = " ".join(word.text for word in cut.voice.spoken)
    if not wrong and after != first and (weaker := await duel.lost_by(after, first, desk.judge)):
        wrong = f"Un juge à l'aveugle préfère le clip d'avant ta coupe : {weaker}"
    return wrong


# --- present --------------------------------------------------------------------


async def present(desk: Desk, stories: Sequence[Sequence[Version]], *, who: str) -> None:
    """What is read and seen besides the voices, down to the timelines. `who` is one of the two
    places a name or a figure at the top may come from; the other is what is heard."""
    clips = [clip for versions in stories for clip in versions]
    await title(desk, stories, who=who)
    await hold(desk, clips)
    await score(desk, clips)
    await together(*(dress(desk, clip) for clip in clips))
    for clip in clips:
        lay_out(desk, clip)


async def title(desk: Desk, stories: Sequence[Sequence[Version]], *, who: str) -> None:
    """The text at the top of every clip, chosen together so that no two sound alike. A text that a
    reader has not checked is not worn: a clip can go without, it cannot lie."""
    clips = [clip for versions in stories for clip in versions]
    asked = [
        headline.Clip(
            clip.name,
            heard(clip.cut.voice, clip.cut.spelling),
            desk.m.said(clip.marks.answer) if clip.marks else "",
            who,
        )
        for clip in clips
    ]
    texts: dict[str, list[str]] = {clip.id: [] for clip in asked}
    refused: dict[str, list[str]] = {}
    system = headline.system_prompt(desk.language)
    for _ in range(TITLE_TRIES):
        groups = _groups(
            [
                clip
                for clip in asked
                if len(texts[clip.id]) < headline.OFFERED
                or headline.unnamed(texts[clip.id], desk.stars)
            ]
        )
        answers = await together(
            *(
                desk.ask(
                    TITLE,
                    system,
                    headline.request(group, brief=desk.brief, refused=refused),
                    about=group[0].id,
                )
                for group in groups
            )
        )
        for group, answer in zip(groups, answers, strict=True):
            refused |= headline.refusals(answer, group, language=desk.language)
            for name, found in headline.parse(answer, group, language=desk.language).items():
                texts[name] = list(dict.fromkeys([*found, *texts[name]]))[: headline.KEPT]
                if texts[name] and (forgot := headline.unnamed(texts[name], desk.stars)):
                    refused.setdefault(name, []).append(forgot)
    ranked, unread = await _checked(desk, asked, texts)
    names = [[clip.name for clip in versions] for versions in stories]
    chosen = headline.choose(ranked, stories=names, stars=desk.stars)
    for clip in clips:
        worn = chosen.get(clip.name, "")
        clip.titles = headline.offered(ranked[clip.name], worn, desk.stars) if worn else []
        clip.cut = replace(clip.cut, strip=headline.lines(worn))
    desk.keep(
        "titles", {"ranked": ranked, "chosen": chosen, "refused": refused, "unread": unread}
    )


async def _checked(
    desk: Desk, clips: Sequence[headline.Clip], texts: Mapping[str, list[str]]
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """The texts of each clip that a reader vouches for, the best first, and those it never judged.
    When a clip is left with none, the reader is asked once more, in one question whatever the
    number of these clips, and only for what it forgot of them."""
    ranked: dict[str, list[str]] = {}
    unread = dict(texts)
    groups = _groups([clip for clip in clips if texts[clip.id]])
    for _ in range(PICK_TRIES):
        answers = await together(
            *(
                desk.ask(
                    PICK,
                    headline.pick_prompt(),
                    headline.pick_request(unread, group, seed=desk.seed, stars=desk.stars),
                    about=group[0].id,
                )
                for group in groups
            )
        )
        for group, answer in zip(groups, answers, strict=True):
            mine = {clip.id: unread[clip.id] for clip in group}
            good, forgotten = headline.pick_parse(answer, mine, seed=desk.seed)
            ranked |= good
            unread |= forgotten
        left = [clip for clip in clips if unread[clip.id] and not ranked[clip.id]]
        groups = [left] if left else []
    return ranked, unread


def _groups(clips: Sequence[headline.Clip]) -> list[Sequence[headline.Clip]]:
    return [clips[i : i + headline.PER_CALL] for i in range(0, len(clips), headline.PER_CALL)]


async def hold(desk: Desk, clips: Sequence[Version]) -> None:
    """The clips against the rules of their campaign, for those one can judge by reading. Without
    an answer the clipper is told to look for themselves."""
    if not any(rule.kind == rules.CLIP for rule in desk.rules):
        return
    words = {clip.name: clip.words for clip in clips}
    answer = await desk.ask(
        HOLD_RULES, rules.judge_prompt(), rules.judge_request(desk.rules, words)
    )
    found = rules.judged(answer, words)
    for clip in clips:
        clip.held = found.get(clip.name, {})
    desk.keep("rules", answer)


async def score(desk: Desk, clips: Sequence[Version]) -> None:
    """A beat, or none, for each clip: asked for all of them at once, because an account keeps its
    sound. Without an answer there is no music, and the voice is what it was."""
    asked = [
        music.Clip(
            clip.name, heard(clip.cut.voice, clip.cut.spelling), desk.m.said(clip.marks.answer)
        )
        for clip in clips
        if clip.marks
    ]
    if not desk.beats or not asked:
        return
    answer = await desk.ask(
        MUSIC, music.system_prompt(desk.beats), music.request(asked, brief=desk.brief)
    )
    chosen = music.parse(answer, asked, desk.beats)
    for clip in clips:
        if beat := chosen.get(clip.name):
            clip.beat, clip.cut = beat, music.with_room(desk.m, clip.cut, clip.marks, beat)
    desk.keep("music", {"answer": answer, "chosen": {k: b.name for k, b in chosen.items()}})


async def dress(desk: Desk, clip: Version) -> None:
    """What is seen, read and heard besides the voice. Without a usable answer, the plain one."""
    previous, problems, laid = None, None, clip.laid
    for _ in range(DRESS_TRIES):
        answer = await desk.ask(
            DRESS,
            dressing.system_prompt(
                mirrors=desk.m.mirrors, stars=bool(desk.stars), beats=laid is not None
            ),
            dressing.request(
                clip.cut,
                desk.m,
                clip.faces,
                brief=desk.brief,
                previous=previous,
                problems=problems,
                beat_at=laid["pieces"][-1]["at"] / 1000 if laid else None,
            ),
            about=clip.name,
        )
        shown = dressing.parse(answer, desk.m, clip.cut, clip.faces, stars=desk.stars)
        desk.keep(f"dress/{clip.name}", {
            "answer": answer,
            "asked_to_correct": problems,
            "left": shown.problems if shown else None,
        })
        if shown and (clip.dress is None or len(shown.problems) <= len(clip.dress.problems)):
            clip.dress = shown
        if shown and not shown.problems:
            break
        previous = answer
        problems = shown.problems if shown else ["Réponds avec un seul objet JSON, complet."]
    clip.dress = clip.dress or dressing.plain(desk.m, clip.cut)


def lay_out(desk: Desk, clip: Version) -> None:
    """The timeline the renderer reads. One that would render wrong says so in its problems."""
    clip.timeline = timeline.build(desk.m, clip.cut, clip.dress, clip.faces, clip.laid, desk.look)
    clip.dress.problems.extend(timeline.faults(clip.timeline))
    desk.keep(f"timeline/{clip.name}", clip.timeline)
