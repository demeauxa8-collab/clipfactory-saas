"""Which face carries which name, from what is said and written, never from the face itself.

Nobody is recognised here: no face is compared with a picture, on the internet or anywhere
else. The proofs are the ones somebody who discovers the episode would use, and no others:

- the text: the host asks the questions, welcomes, presents the others and says goodbye;
- a first name: somebody is called by it, and it is the other one who listens;
- a banner: the name is laid over the picture while one person is alone in it;
- the page of the video, which says who receives whom: the roles of ``people``.

Each proof has a weight, how many times likelier it is when the link is true than when it is
not, and every way to give the names out is weighed as a whole. That is what keeps a proof
honest: a name is on one face only, somebody rarely calls themselves, and "Paul, …" says
nothing when two people in the room are called Paul.

A name is written from ``SURE`` on. A missing name leaves "personne 2" in the hands of the
editor; a wrong one puts somebody's name under another face, in public. Said to be twenty times
worse, it has to be twenty times less likely: 20 / 21, or 0.95. The page alone, the questions
alone, or both, stay under it: a name takes a second kind of proof.

Times are in seconds.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations, permutations
from statistics import fmean
from typing import Any

from ..models import Transcript
from .shot_calls import CALLED, Name, Sentence, calls, plain, sentences_of, text_of

SURE = 0.95
_SUREST = 0.99  # nothing here is worth more: the voices and the lips can be wrong too
_LEAST_TOLD = 0.2  # a name less likely than this is not even said to be possible

HOST, GUEST = "host", "guest"
_SAID_OF = {HOST: "hôte", GUEST: "invité"}  # in the sentences somebody reads
FIRST_NAME, INTRODUCTION, BANNER = "first_name", "introduction", "banner"
OFF = "?"  # a voice nobody on screen owns
_HOSTS = ("hote", "host", "animat", "anime", "interview", "present", "journalist", "createur",
          "podcaste")
_GUESTS = ("invite", "guest", "interviewe", "recu")

# --- who is there ---------------------------------------------------------------
# Names and people weighed together: more of them never talk to each other in one episode, and
# the ways to give the names out multiply.
_MOST_PEOPLE, _MOST_NAMES = 5, 6
# The page is right about who receives whom this often. When it is wrong it is wrong about
# everybody at once: the roles are the other way round, one time out of two (a guest who puts the
# interview on their own channel), or it says nothing.
_PAGE = 0.975
_NOT_SEEN = 0.01  # somebody the page gives a role to is never on screen, though there is room
# A name without a role may be anybody the page speaks of: a sponsor, somebody absent.
_MAYBE_THERE = 0.5
# The host is behind the camera: rare, but not when the page speaks of more people than there
# are on screen.
_HOST_UNSEEN, _HOST_MISSING = 0.1, 0.5
_NEVER = 0.002

# --- the text -------------------------------------------------------------------
# Measured on three talks, the questions the other one answers: 17 to 1, 22 to 2 and 16 to 1
# for the host. Some guests ask more than the host, so all the questions together are one proof.
_ASKS, _ANSWERS = 3.0, 1.0
_MOST_ASKED = 2.5
_ANSWER_WITHIN, _ANSWER_LEAST = 5.0, 1.0
_MOST_SAID, _MOST_ROLE = 4.0, 5.0  # log-odds of the formulas, and of all the text
_PRESENTS = 1.5  # somebody who says who is there receives them
_SPOKEN_BY = 0.7  # share of the words that has to be the voice of one person
_DOUBTED = 0.5  # share of them under which a doubt of the map does not matter
_ASKED = 2.5  # seconds of voice that say who asks, or who welcomes
_A_VOICE = 3.0  # seconds of speech that make a voice of the talk

# --- the first names ------------------------------------------------------------
# On fifty-seven French episodes, nine names out of ten that shot_calls.py says are called
# belong to somebody who is there: 9 to 1.
_CALLED = 9.0
_CALLS_ONESELF = 0.05
# Who says it may be wrong, and more often near a change of voice, where two short words go to
# the neighbour. The name is then on the other side.
_WRONG_VOICE, _WRONG_NEAR_A_CHANGE = 0.05, 0.25
_NEAR_A_CHANGE = 0.7  # seconds
# Three people or more: what is left for those who do not speak next, after a question and
# after anything else.
_ASIDE_ASKED, _ASIDE = 0.1, 0.4
_APART = 10.0  # seconds between two calls that are two proofs
# What is counted at most from one person. The doubtful ones may all be wrong for the same reason,
# a map that is late: they never give a name on their own.
_MOST_CALLS, _MOST_DOUBTFUL = 4, 2
_ANSWERS_A_CALL = 15.0  # seconds
# --- the banners ----------------------------------------------------------------
_BANNER, _BANNER_ELSEWHERE = 40.0, 0.1
_BANNER_SAID = 0.5  # share of its words heard at that time: a caption, not a banner
_BANNER_WORDS = 6  # a longer text only counts when it begins with the name

_OPENING, _OPENING_SHARE = 300.0, 0.15  # when people are presented, in seconds and as a share


# --- what is given --------------------------------------------------------------


@dataclass(frozen=True)
class _Known:
    """Somebody the page or a search speaks of."""

    name: Name
    role: str
    index: int


def _field(row: Any, *keys: str) -> Any:
    for key in keys:
        value = row.get(key) if isinstance(row, Mapping) else getattr(row, key, None)
        if value:
            return value
    return None


def _role(value: Any) -> str:
    said = plain(str(value or ""))
    if said.startswith(_GUESTS) or "invite" in said or "guest" in said:
        return GUEST
    return HOST if any(word in said for word in _HOSTS) else ""


def _known(people: Iterable[Any]) -> list[_Known]:
    out, seen = [], set()
    for row in people:
        full = row if isinstance(row, str) else _field(row, "name", "nom")
        if not full or plain(str(full)) in seen:
            continue
        seen.add(plain(str(full)))
        aliases = [] if isinstance(row, str) else _field(row, "aliases", "alias") or []
        role = "" if isinstance(row, str) else _role(_field(row, "role", "rôle"))
        aliases = [aliases] if isinstance(aliases, str) else aliases
        out.append(_Known(Name.of(str(full), aliases), role, len(out)))
    return out


class _Talk:
    """Who speaks and who is in the picture, from the people of the map."""

    def __init__(self, persons: Sequence[Mapping[str, Any]]) -> None:
        self.ids = [str(person["id"]) for person in persons]
        self.turns = sorted(
            (float(turn[0]), float(turn[1]), str(person["id"]))
            for person in persons for turn in person.get("turns") or ())
        self.lasts = max((end for _, end, _ in self.turns), default=0.0)
        self.doubts = sorted((float(a), float(b)) for person in persons
                             for a, b in person.get("doubts") or ())

    def said(self, start: float, end: float) -> Counter[str]:
        out: Counter[str] = Counter()
        for since, until, who in self.turns:
            if since >= end:
                break
            if (time := min(until, end) - max(since, start)) > 0:
                out[who] += time
        return out

    def voice(self, start: float, end: float) -> str | None:
        """Whose voice says this, ``OFF`` for somebody who is not seen, None when it is not
        clear."""
        said = self.said(start, end)
        if not said:
            return OFF
        who, time = said.most_common(1)[0]
        doubted = sum(max(0.0, min(b, end) - max(a, start)) for a, b in self.doubts)
        if doubted >= _DOUBTED * time:
            return None
        return who if time >= _SPOKEN_BY * max(sum(said.values()), 0.5 * (end - start)) else None

    def voices(self, sentences: Sequence[Sentence]) -> int:
        """How many people are heard, somebody who is never seen included."""
        spoken = Counter({OFF: sum(
            sentence[-1].end - sentence[0].start for sentence in sentences
            if not self.said(sentence[0].start, sentence[-1].end))})
        for start, end, who in self.turns:
            spoken[who] += end - start
        return sum(time >= _A_VOICE for time in spoken.values())

    def answers(self, who: str, at: float, within: float, least: float) -> str | None:
        """The first other person who speaks after this moment."""
        times: Counter[str] = Counter()
        for since, until, other in self.turns:
            if until <= at or since >= at + within or other == who:
                continue
            times[other] += min(until, at + within + least) - max(since, at)
            if times[other] >= least:
                return other
        return None

    def changes_near(self, start: float, end: float) -> bool:
        return any(start - _NEAR_A_CHANGE < edge < end + _NEAR_A_CHANGE
                   for since, until, _ in self.turns for edge in (since, until)
                   if self._voices(edge) > 1)

    def _voices(self, edge: float) -> int:
        return len(self.said(edge - 1.2, edge + 1.2))


# --- the proofs -----------------------------------------------------------------


@dataclass
class _Proof:
    """Something that speaks for, or against, some ways to give the names out."""

    kind: str
    at: float
    by: str | None
    text: str = ""
    names: frozenset[int] = frozenset()  # everybody it may be about
    to: str | None = None  # the one it points at
    weight: float = 1.0
    wrong: float = _WRONG_VOICE  # how often it is somebody else who said it
    aside: float = _ASIDE
    everybody: tuple[str, ...] = ()

    def log(self, given: Mapping[int, str]) -> float:
        """How much likelier it is with these names than with nobody of that name there."""
        owners = {given[index] for index in self.names if index in given}
        if not owners:
            return 0.0
        if self.kind == BANNER:
            return math.log(_BANNER if self.to in owners else _BANNER_ELSEWHERE) * self.weight
        others = [self._said_by(voice, owners) for voice in self.everybody if voice != self.by]
        told = self._said_by(self.by, owners)
        if others:
            told = (1 - self.wrong) * told + self.wrong * fmean(others)
        return math.log(told) * self.weight

    def _said_by(self, voice: str | None, owners: set[str]) -> float:
        others = owners - {voice}
        if not others:
            return _CALLS_ONESELF
        aimed = voice != self.by or self.to is None or self.to in others
        return _CALLED * (1.0 if aimed else self.aside)

    def speaks_for(self, who: str) -> bool:
        return self.to == who if self.kind == BANNER else self.by != who


_WELCOMES = [(re.compile(pattern), weight) for pattern, weight in (
    (r"\bbienvenue (dans|sur|a|au|chez|pour|a tous|toi)\b", 2.0),
    (r"\b(je|on|nous) (recois|recoit|recevons|accueille|accueillons) (aujourd hui|ce soir"
     r"|cette semaine|(mon|ma|notre|un|une) (\w+ )?invitee?)\b", 1.5),
    (r"\b(ravie?|heureu\w+|contente?|plaisir|honneur|chance) (de |d )(te |t |vous )"
     r"(accueillir|recevoir|avoir)", 2.0),
    (r"\bmerci (beaucoup )?(encore )?(de |d )(etre (la|venue?|avec|passee?)|avoir accepte"
     r"|t etre|vous etre|m avoir accorde|nous rejoindre|me rejoindre)", 1.5),
    (r"\b(mon|notre) invitee?\b", 1.0),
    (r"\b(te|vous) presenter\b.{0,40}$", 0.7),
    (r"\babonnez vous\b|\bvous abonner\b|\bmettre (un |5 |cinq )?(pouce|like|etoiles)", 1.5),
    (r"\bon se retrouve (\w+ ){0,4}(prochain\w*|bientot|semaine|episode|video|chaine|pour)", 1.5),
    (r"\b(dans la|en) description\b|\b(en |au )dessous de la video\b|\bnotes de l episode\b", 1.0),
    (r"\bwelcome (back )?to\b|\bmy guest\b|\bthanks? (you )?(so much )?for (being|coming|joining)",
     2.0),
    (r"\bsubscribe\b|\bsee you (next|in the next|soon)\b", 1.5),
)]
_RECEIVED = [(re.compile(pattern), weight) for pattern, weight in (
    (r"\bmerci (beaucoup |encore )?(de |pour |a toi de |a vous de )(\w+ )?"
     r"(m avoir (invite|recu|accueilli)|me recevoir|m accueillir|l invitation|ton invitation"
     r"|votre invitation|nous avoir (invite|recu))", 2.0),
    (r"\bthanks? (you )?(so much )?for having (me|us)\b", 2.0),
)]


def _spoken(sentence: Sentence) -> str:
    return " ".join(piece.plain for piece in sentence)


def _when(sentence: Sentence, found: re.Match[str]) -> tuple[float, float]:
    """When these words of ``_spoken`` are said, with the ones that follow: a sentence may go
    from one person to another."""
    start = sentence[found.string.count(" ", 0, found.start())].start
    last = min(found.string.count(" ", 0, found.end()), len(sentence) - 1)
    return start, max(sentence[last].end, min(sentence[-1].end, start + _ASKED))


def _questions(sentences: Sequence[Sentence], talk: _Talk) -> dict[str, list[Sentence]]:
    """The questions somebody else answers, by who asks them."""
    out: dict[str, list[Sentence]] = defaultdict(list)
    for sentence in sentences:
        if "?" not in sentence[-1].mark:
            continue
        end = sentence[-1].end
        start = max(sentence[0].start, end - _ASKED)
        who = talk.voice(start, end)
        if who is None:
            continue  # two people at once, or a doubt
        answer = talk.answers(who, end, _ANSWER_WITHIN, _ANSWER_LEAST)
        after = talk.said(end, end + _ANSWER_WITHIN)
        if answer is not None and after[answer] > 0.5 * after[who]:
            out[who].append(sentence)
    return out


@dataclass(frozen=True)
class _Formula:
    """Something only a host says (a weight over 0), or only a guest."""

    who: str
    weight: float
    at: float
    text: str


def _formulas(sentences: Sequence[Sentence], talk: _Talk) -> list[_Formula]:
    """The formulas of everybody, once each."""
    found: dict[tuple[str, int], _Formula] = {}
    for sentence in sentences:
        said = _spoken(sentence)
        for number, (pattern, weight) in enumerate(
            [*_WELCOMES, *((p, -w) for p, w in _RECEIVED)]
        ):
            words = pattern.search(said)
            if words is None or (who := talk.voice(*_when(sentence, words))) is None:
                continue
            first, last = (said.count(" ", 0, edge) for edge in words.span())
            found.setdefault((who, number), _Formula(
                who, weight, sentence[first].start, text_of(sentence, first, last + 1)))
    return sorted(found.values(), key=lambda row: row.at)


def _called(
    sentences: Sequence[Sentence], known: Sequence[_Known], talk: _Talk
) -> Iterator[_Proof]:
    """The names that put somebody in the room, each with the one who listens."""
    until = max(_OPENING, _OPENING_SHARE * talk.lasts)
    last: dict[tuple[frozenset[int], str], float] = {}
    for index, sentence in enumerate(sentences):
        before = sentences[index - 1] if index else ()
        after = sentences[index + 1] if index + 1 < len(sentences) else ()
        found: dict[float, tuple[Any, set[int]]] = {}
        for person in known:
            for call in calls(sentence, person.name, before=before, after=after,
                              opening=sentence[0].start < until):
                best, names = found.setdefault(call.start, (call, set()))
                if call.sure > best.sure:  # the one whose name is written as it was heard
                    found[call.start] = (call, {person.index})
                elif call.sure == best.sure:
                    names.add(person.index)
        for call, names in found.values():
            by = talk.voice(call.start - 0.5, call.end + 0.5) or talk.voice(
                sentence[0].start, sentence[-1].end)
            if by is None:
                continue
            unsure = by == OFF or talk.changes_near(call.start, call.end)
            key = (frozenset(names), by)
            if call.start - last.get(key, -math.inf) < _APART:
                continue
            last[key] = call.start
            yield _Proof(
                FIRST_NAME if call.kind == CALLED else INTRODUCTION, call.start, by, call.text,
                frozenset(names), talk.answers(by, sentence[-1].end, _ANSWERS_A_CALL, 0.6),
                call.sure,
                _WRONG_NEAR_A_CHANGE if unsure else _WRONG_VOICE,
                _ASIDE_ASKED if call.asks else _ASIDE, tuple(talk.ids))


def _banners(
    persons: Sequence[Mapping[str, Any]], known: Sequence[_Known], sentences: Sequence[Sentence],
) -> Iterator[_Proof]:
    """The names laid over the picture while somebody is alone in it."""
    pieces = [piece for sentence in sentences for piece in sentence]
    for person in known:
        ways = ["".join(map(plain, way)) for way in person.name.ways]
        if not ways:
            continue  # "Ben", or a single letter: too short to be told from another word
        shown: dict[str, tuple[float, float, str]] = {}  # who -> when it began, how long, text
        for who in persons:
            for text in who.get("texts") or ():
                written, start, end = str(text["text"]), float(text["from"]), float(text["to"])
                letters = plain(written)
                words = [word for word in map(plain, written.split()) if word]
                whole = len(ways[0]) >= 4 and (letters.startswith(ways[0]) or (
                    ways[0] in letters and len(words) <= _BANNER_WORDS))
                if not whole and letters not in ways:
                    continue
                heard = {piece.plain for piece in pieces if start - 1 < piece.start < end + 1}
                if sum(word in heard for word in words) > _BANNER_SAID * len(words):
                    continue
                first, lasts, _ = shown.get(str(who["id"]), (start, 0.0, written))
                shown[str(who["id"])] = (min(first, start), lasts + end - start, written)
        if not shown:
            continue
        ranked = sorted(shown.items(), key=lambda row: -row[1][1])
        if len(ranked) > 1 and ranked[1][1][1] > 0.25 * ranked[0][1][1]:
            continue  # over everybody: the title of the show
        who, (start, _, written) = ranked[0]
        yield _Proof(BANNER, start, None, written, frozenset({person.index}), who)


# --- weighing them --------------------------------------------------------------


@dataclass
class _Weighed:
    """Everything the proofs say together."""

    links: dict[tuple[str, int], float] = field(default_factory=dict)
    host: dict[str, float] = field(default_factory=dict)  # ``OFF`` for somebody never seen


def _host_scores(
    ids: Sequence[str], asked: Mapping[str, Sequence[Sentence]], formulas: Sequence[_Formula],
    unseen: float,
) -> dict[str, float]:
    """How much the text says that each of them receives the others, in log-odds. ``unseen``:
    how often it is somebody who is never on screen."""
    total = sum(map(len, asked.values()))

    def questions(who: str) -> float:
        mine = len(asked.get(who, ()))
        first, second = _ASKS + mine, _ANSWERS + total - mine
        return math.lgamma(first) + math.lgamma(second) - math.lgamma(first + second)

    everybody = [*ids, OFF]
    asks = {who: questions(who) for who in everybody}
    most = max(asks.values())
    said: Counter[str] = Counter()
    for formula in formulas:
        said[formula.who] += formula.weight
    scores = {
        who: max(-_MOST_ASKED, asks[who] - most) + max(-_MOST_SAID, min(_MOST_SAID, said[who]))
        for who in everybody
    }
    most = max(scores.values())
    return {who: max(-_MOST_ROLE, score - most) + (math.log(unseen) if who == OFF else 0.0)
            for who, score in scores.items()}


def _ways(names: Sequence[int], ids: Sequence[str]) -> Iterator[dict[int, str]]:
    """Every way to give some of the names to some of the people."""
    for size in range(min(len(names), len(ids)) + 1):
        for some in combinations(names, size):
            for whom in permutations(ids, size):
                yield dict(zip(some, whom, strict=True))


def _weigh(
    ids: Sequence[str], known: Sequence[_Known], proofs: Sequence[_Proof],
    hosts: Mapping[str, float],
) -> _Weighed:
    counted, page = _strongest(proofs), _Page(known, ids)
    logs: list[tuple[float, str, dict[int, str]]] = []
    for given in _ways([person.index for person in known], ids):
        told = sum(proof.log(given) for proof in counted)
        for host, score in hosts.items():
            logs.append((told + score + math.log(page(given, host)), host, given))
    most = max(total for total, _, _ in logs)
    out = _Weighed()
    everything = 0.0
    for total, host, given in logs:
        share = math.exp(total - most)
        everything += share
        out.host[host] = out.host.get(host, 0.0) + share
        for index, who in given.items():
            out.links[who, index] = out.links.get((who, index), 0.0) + share
    out.links = {key: value / everything for key, value in out.links.items()}
    out.host = {key: value / everything for key, value in out.host.items()}
    return out


class _Page:
    """How likely some links are for somebody who only read the page."""

    def __init__(self, known: Sequence[_Known], ids: Sequence[str]) -> None:
        self.ids = ids
        self.readings = [  # what the page may mean, and how often
            (weight, [(person.index, roles.get(person.role, "")) for person in known])
            for weight, roles in (
                (_PAGE, {HOST: HOST, GUEST: GUEST}),
                ((1 - _PAGE) / 2, {HOST: GUEST, GUEST: HOST}),
                ((1 - _PAGE) / 2, {}))]

    def __call__(self, given: Mapping[int, str], host: str) -> float:
        """``host``: the one who receives the others."""
        total = 0.0
        for weight, roles in self.readings:
            hosts = sum(role == HOST for _, role in roles)
            for index, role in roles:
                weight *= self._in_this_role(role, given.get(index), host, hosts)
            total += weight
        return total

    def _in_this_role(self, role: str, who: str | None, host: str, hosts: int) -> float:
        others = len(self.ids) - (host != OFF)  # the seats beside the one who receives
        if role == GUEST:
            if who is None:
                return _NOT_SEEN if others else 1.0
            return _NEVER if who == host else (1 - _NOT_SEEN) / others
        if role == HOST:  # one of the hosts leads, the others sit with the guests
            if who is None:
                return 1.0 if host == OFF else _NOT_SEEN
            if who == host:
                return (1 - _NOT_SEEN) / hosts
            return max(_NEVER, (1 - _NOT_SEEN) * (1 - 1 / hosts)) / others
        return 1 - _MAYBE_THERE if who is None else _MAYBE_THERE / len(self.ids)


def _strongest(proofs: Sequence[_Proof]) -> list[_Proof]:
    """No more than a few calls of one person by another: more of them say it again."""
    kept, times = [], Counter()
    for proof in sorted(proofs, key=lambda p: (p.wrong, -p.weight, p.at)):
        group = proof.names, proof.by, proof.to if proof.kind == BANNER else ""
        doubtful = proof.wrong > _WRONG_VOICE
        if times[group] < _MOST_CALLS and not (
                doubtful and times[group, "doubtful"] >= _MOST_DOUBTFUL):
            kept.append(proof)
            times[group] += 1
            times[group, "doubtful"] += doubtful
    return kept


# --- the answer -----------------------------------------------------------------


def name_them(
    persons: Sequence[Mapping[str, Any]], people: Iterable[Any], words: Transcript | Iterable[Any],
) -> dict[str, dict[str, Any]]:
    """The name of each person of the map, with its proofs, or an empty one.

    ``persons``: the ``persons`` of ``read_plans``. ``people``: who the page speaks of, each
    ``{"name": …, "role": "host" | "guest" | None, "aliases": […]}``, or an object with these
    fields; any other role is no role. ``words``: the ``Transcript``, or its words when they
    carry their punctuation.

    For every person: ``name`` ("" under ``SURE``), ``confidence`` (from 0 to 1, of that name or
    of the best one that was not given), ``role`` ("host", "guest" or None), ``proofs`` (what
    speaks for it: ``kind``, ``at``, ``says``, ``text``), ``maybe``, the name that was not sure
    enough to be written, and ``against``, the proofs that speak for somebody else."""
    known = _known(people)
    talk = _Talk(persons)
    sentences = sentences_of(words)
    # A single voice is somebody alone, or two voices taken for one: the welcome of the host would
    # then name the guest. Nothing that is said counts, only what is written.
    spoken = sentences if talk.voices(sentences) > 1 else []
    ids = _who_matters(persons)
    asked = _questions(spoken, talk)
    formulas = _formulas(spoken, talk)
    proofs = [*_called(spoken, known, talk), *_banners(persons, known, sentences)]
    proofs = [proof for proof in proofs if proof.kind != BANNER or proof.to in ids]
    known = _worth_weighing(known, proofs)
    formulas += [_Formula(proof.by, _PRESENTS, proof.at, proof.text) for proof in proofs
                 if proof.kind == INTRODUCTION and proof.by in ids][:1]
    unseen = _HOST_MISSING if sum(bool(p.role) for p in known) > len(ids) else _HOST_UNSEEN
    weighed = _weigh(ids, known, proofs, _host_scores(ids, asked, formulas, unseen))
    return {
        str(person["id"]): _answer(str(person["id"]), known, weighed, proofs, asked, formulas)
        for person in persons
    }


def _who_matters(persons: Sequence[Mapping[str, Any]]) -> list[str]:
    ranked = sorted(persons, key=lambda p: -(3 * float(p.get("speaks") or 0)
                                             + float(p.get("seen") or 0)))
    return [str(person["id"]) for person in ranked[:_MOST_PEOPLE]]


def _worth_weighing(known: Sequence[_Known], proofs: Sequence[_Proof]) -> list[_Known]:
    """The names with a role or a proof, and those that share a first name with them."""
    told = Counter(index for proof in proofs for index in proof.names)
    ranked = sorted(known, key=lambda p: (not p.role, -told[p.index], p.index))
    return [p for p in ranked if p.role or told[p.index]][:_MOST_NAMES]


def _answer(
    who: str, known: Sequence[_Known], weighed: _Weighed, proofs: Sequence[_Proof],
    asked: Mapping[str, Sequence[Sentence]], formulas: Sequence[_Formula],
) -> dict[str, Any]:
    out: dict[str, Any] = {"name": "", "confidence": 0.0, "role": None, "proofs": []}
    if who not in weighed.host:
        return out  # hardly there: nothing was asked about them
    host = weighed.host[who]
    if max(weighed.host.values()) >= SURE:
        out["role"] = HOST if host >= SURE else GUEST
    links = {index: share for (person, index), share in weighed.links.items() if person == who}
    index = max(links, key=links.__getitem__, default=None)
    if index is None or links[index] < _LEAST_TOLD:
        return out
    share, best = min(_SUREST, links[index]), next(p for p in known if p.index == index)
    out["confidence"] = round(share, 3)
    out["name" if share >= SURE else "maybe"] = best.name.full
    out["proofs"] = _proofs_of(who, best, proofs, asked, formulas, host)
    against = [proof for proof in proofs if best.index in proof.names
               and not proof.speaks_for(who)]
    if against:
        out["against"] = [_told(proof, who) for proof in against[:4]]
    return out


def _proofs_of(
    who: str, best: _Known, proofs: Sequence[_Proof],
    asked: Mapping[str, Sequence[Sentence]], formulas: Sequence[_Formula], host: float,
) -> list[dict[str, Any]]:
    out = [_told(proof, who) for proof in proofs
           if best.index in proof.names and proof.speaks_for(who)][:8]
    if best.role:
        total = sum(map(len, asked.values()))
        mine = len(asked.get(who, ()))
        if host >= 0.5 and mine:
            out.append({"kind": "questions", "at": round(asked[who][0][0].start, 2),
                        "says": f"pose {mine} des {total} questions auxquelles l'autre répond",
                        "text": text_of(asked[who][0])})
        elif host < 0.5 and total > mine:
            most = max(asked, key=lambda other: len(asked[other]) * (other != who))
            asks = "une voix hors champ" if most == OFF else most
            out.append({"kind": "questions", "at": round(asked[most][0][0].start, 2),
                        "says": f"répond : {asks} pose {len(asked[most])} des {total} questions",
                        "text": text_of(asked[most][0])})
        out += [
            {"kind": "welcome", "at": round(formula.at, 2), "text": formula.text,
             "says": "parle en hôte" if formula.weight > 0 else "remercie de l'invitation"}
            for formula in formulas
            if formula.who == who and (formula.weight > 0) == (host >= 0.5)]
        out.append({"kind": "page", "at": None, "text": "",
                    "says": f"la page donne à {best.name.full} le rôle « {_SAID_OF[best.role]} »"})
    return out


def _told(proof: _Proof, who: str) -> dict[str, Any]:
    by = "une voix hors champ" if proof.by == OFF else proof.by
    says = {
        FIRST_NAME: f"{by} l'appelle par son nom, et c'est l'autre qui écoute"
        if proof.by != who else f"{who} dit ce nom à quelqu'un d'autre",
        INTRODUCTION: f"{by} le présente" if proof.by != who
        else f"{who} présente quelqu'un d'autre sous ce nom",
        BANNER: f"le nom est écrit à l'image pendant que {proof.to} y est seul",
    }[proof.kind]
    return {"kind": proof.kind, "at": round(proof.at, 2), "says": says, "text": proof.text}


# --- using the names ------------------------------------------------------------


def call_by_name(plans: Any, links: Mapping[str, Mapping[str, Any]]) -> Any:
    """The same map with the names that are sure in the place of "personne 1": in its keys, in
    its values and in its sentences."""
    names = {who: str(link["name"]) for who, link in links.items() if link.get("name")}
    if not names:
        return plans
    found = re.compile("|".join(
        rf"(?<!\w){re.escape(who)}(?!\w)" for who in sorted(names, key=len, reverse=True)))

    def renamed(value: Any) -> Any:
        if isinstance(value, str):
            return found.sub(lambda match: names[match.group(0)], value)
        if isinstance(value, Mapping):
            return {renamed(key): renamed(inside) for key, inside in value.items()}
        if isinstance(value, list | tuple):
            return [renamed(inside) for inside in value]
        return value

    return renamed(plans)
