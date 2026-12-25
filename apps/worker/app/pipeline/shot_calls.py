"""How a name is said in a talk: to somebody, about somebody, or in somebody else's mouth.

"Merci Nora." is said to Nora, who listens. "Nora m'a appris ça" is said about her, and she may
be anywhere. "Il me dit : Nora, tu exagères" is said by Nora herself, most of the time, about
what she was told. Only the first one tells who is in the room, so the three are told apart
here, with a few words of French and of English around the name, before anybody is named
(shot_names.py).

A name that cannot be told apart is not an answer. Measured on fifty French episodes with their
automatic captions: see the figures beside the rules.

Times are in seconds.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any

from ..models import Transcript
from .phrases import punctuation_marks

# A silence this long ends a sentence nobody punctuated.
_SILENCE = 1.5
_ENDS = re.compile(r"[.?!…]")
_TAIL = re.compile(r"[\s]*([.?!…,;:]+)[\"'»”)\]\s]*$")
_QUOTES = "«“\""
# The apostrophes and the hyphens of a transcription; "-" stays last, for the brackets below.
_APOSTROPHES, _HYPHENS = "'`\u2019", "\u2011-"
_JOINTS = re.compile(f"([{_APOSTROPHES}{_HYPHENS}])")
# The transcription writes a name as it hears it. The same sounds are the same name; nearly the
# same ones too when there are many, from the same first one to the same last one: Paul is not
# Paula, and Julien is not Julie.
_HEARD_ALIKE, _MANY_SOUNDS, _LEAST_SOUNDS = 0.85, 7, 3
_PARTICLES = {"de", "du", "des", "d", "le", "la", "les", "l", "un", "une", "the", "a", "mon", "ma",
              "van", "von", "el", "al", "ben", "bin", "da"}

CALLED, PRESENTED = "called", "presented"


# --- words ----------------------------------------------------------------------


@dataclass(frozen=True)
class Piece:
    """A word, or one side of its apostrophe or of its hyphen."""

    plain: str  # without capitals and accents
    said: str  # with its accents
    start: float
    end: float
    capital: bool
    mark: str = ""  # the punctuation that follows
    joined: str = ""  # how it holds to the piece before: an apostrophe, a hyphen
    quoted: bool = False  # inside quotation marks


Sentence = tuple[Piece, ...]


@lru_cache(maxsize=65536)
def plain(text: str) -> str:
    """Letters and figures alone, without capitals or accents."""
    letters = unicodedata.normalize("NFKD", text.casefold())
    return "".join(letter for letter in letters if letter.isalnum())


def _word(word: Any) -> tuple[str, float, float]:
    if isinstance(word, dict):
        return str(word["word"]), float(word["start"]), float(word["end"])
    return str(word.word), float(word.start), float(word.end)


def sentences_of(words: Transcript | Iterable[Any]) -> list[Sentence]:
    """The sentences of a transcript, cut into pieces. ``words``: a ``Transcript``, or its words
    alone (objects or dicts) when they carry their punctuation."""
    marks: dict[int, str] = {}
    if isinstance(words, Transcript):
        marks = punctuation_marks(words)
        words = words.words
    sentences: list[Sentence] = []
    here: list[Piece] = []
    quoted = False

    def close() -> None:
        nonlocal quoted
        if here:
            sentences.append(tuple(here))
        here.clear()
        quoted = False

    for index, (text, start, end) in enumerate(map(_word, words)):
        if here and start - here[-1].end >= _SILENCE:
            close()
        tail = _TAIL.search(text)
        mark = marks.get(index) or (tail.group(1) if tail else "")
        core = text[:tail.start()] if tail else text
        if any(quote in core for quote in _QUOTES):
            quoted = True
        joined = ""
        for part in _JOINTS.split(core):
            if _JOINTS.fullmatch(part):
                joined = "'" if part in _APOSTROPHES else "-"
                continue
            letters = plain(part)
            if letters:
                shown = next((letter for letter in part if letter.isalpha()), "")
                said = "".join(letter for letter in part.casefold() if letter.isalnum())
                here.append(Piece(letters, said, start, end, shown.isupper(), "", joined, quoted))
                joined = ""
        if mark and here:
            here[-1] = Piece(**{**here[-1].__dict__, "mark": mark})
        if "»" in text or "”" in text:
            quoted = False
        if mark and _ENDS.search(mark):
            close()
    close()
    return sentences


def text_of(sentence: Sequence[Piece], first: int = 0, last: int | None = None) -> str:
    """The sentence as it reads; with ``first`` and ``last``, only what is around these pieces."""
    begins = max(0, first - 10)
    ends = len(sentence) if last is None else min(len(sentence), last + 12)
    text = _joined(sentence[begins:ends])
    return ("… " if begins else "") + text + (" …" if ends < len(sentence) else "")


def _joined(pieces: Sequence[Piece]) -> str:
    out = ""
    for piece in pieces:
        gap = "" if not out or piece.joined else " "
        if piece.joined:
            out += piece.joined
        out += gap + (piece.said.capitalize() if piece.capital else piece.said)
        out += (" " if piece.mark[:1] in "?!:;" and piece.mark else "") + piece.mark
    return out


# --- names ----------------------------------------------------------------------


@dataclass(frozen=True)
class Name:
    """Somebody's name, and the ways it is said, the longest first."""

    full: str
    ways: tuple[tuple[str, ...], ...]

    @classmethod
    def of(cls, full: str, aliases: Iterable[str] = ()) -> Name:
        parts = _parts(full)
        ways = {parts, parts[:1]}
        if len(parts) > 2 and parts[1] not in _PARTICLES:
            ways.add(parts[:2])
        for alias in aliases:
            other = _parts(alias)
            ways |= {other, other[:1]}
        ordered = tuple(sorted(
            (way for way in ways if len("".join(way)) > 1 and not set(way) <= _PARTICLES),
            key=lambda way: (-len(way), way)))
        return cls(" ".join(full.split()), ordered)


def _parts(name: str) -> tuple[str, ...]:
    """The words of a name, with their accents and without a title."""
    parts = [part for part in re.split(rf"[\s.{_APOSTROPHES}{_HYPHENS}]+", name.casefold())
             if plain(part)]
    while len(parts) > 1 and plain(parts[0]) in _TITLES:
        del parts[0]
    return tuple(parts)


@dataclass(frozen=True)
class Found:
    """A name in a sentence: its first piece, the one after its last, and whether it is written
    as expected and in full."""

    first: int
    after: int
    exact: bool
    whole: bool


_SOUNDS = [(re.compile(pattern), sound) for pattern, sound in (
    # The end is silent first; "'" keeps the consonant that a mute e lets sound. An upper case
    # letter is one sound that several letters write, or a vowel said in the nose.
    (r"(?<=..)e$", "'"), (r"(?<=..)[stdxp]$", ""), (r"[éèêë]", "e"),
    (r"(eau|aux?|ault|ô)", "o"), (r"ph", "f"), (r"(sch|sh|ch)", "C"), (r"h", ""),
    (r"(ck|qu|q|k|c(?![eiy']))", "k"), (r"[cçz]", "s"), (r"g(?=[eiy'])", "j"),
    (r"gu(?=[eiy'])", "g"), (r"y", "i"), (r"w", "v"), (r"(ou|oo)", "U"),
    (r"(ain|ein|in|un|im)(?![aeiouUnm'])", "I"), (r"(an|en|am|em)(?![aeiouUnm'])", "A"),
    (r"(on|om)(?![aeiouUnm'])", "O"), (r"(ai|ei|ee)", "e"), (r"(.)\1+", r"\1"), (r"'", ""),
)]


@lru_cache(maxsize=4096)
def sounds(said: str) -> str:
    """How a name sounds, roughly, in French: Mathilde and Matilde are the same."""
    said = "".join(letter for letter in said.casefold() if letter.isalnum())
    for pattern, sound in _SOUNDS:
        said = pattern.sub(sound, said)
    return said


def _same(window: Sequence[Piece], way: Sequence[str], capitals: bool) -> bool | None:
    """True for the same letters, False for the same sounds, None for something else."""
    if capitals and not window[0].capital:
        return None  # a rose is not Rose
    if "".join(piece.plain for piece in window) == "".join(map(plain, way)):
        return True
    heard, wanted = ("".join(map(sounds, parts))
                     for parts in ((piece.said for piece in window), way))
    if min(len(heard), len(wanted)) < _LEAST_SOUNDS:
        return None
    if heard == wanted:
        return False
    if (
        min(len(heard), len(wanted)) < _MANY_SOUNDS or heard[0] != wanted[0]
        or heard[-1] != wanted[-1]
        or SequenceMatcher(None, heard, wanted, autojunk=False).ratio() < _HEARD_ALIKE
    ):
        return None
    return False


def find_name(sentence: Sentence, name: Name) -> Iterator[Found]:
    """Every time somebody of this name is spoken of: never somebody else with the same first
    name, when the last name says so."""
    index = 0
    while index < len(sentence):
        found = _at(sentence, index, name)
        if found is None:
            index += 1
            continue
        yield found
        index = found.after


def _at(sentence: Sentence, index: int, name: Name) -> Found | None:
    if index and sentence[index].joined == "-":
        return None
    capitals = any(piece.capital for piece in sentence)
    best: Found | None = None
    for way in name.ways:
        for size in (len(way), len(way) + 1, len(way) - 1):
            window = sentence[index:index + size]
            if len(window) < max(1, size) or any(piece.mark for piece in window[:-1]):
                continue
            same = _same(window, way, capitals)
            if same is None or (same is False and best is not None and best.exact):
                continue
            found = Found(index, index + size, same, len(way) == len(name.ways[0]))
            if _somebody_else(sentence, found, name):
                continue
            if best is None or (found.exact, found.after) > (best.exact, best.after):
                best = found
            if same:
                break
    return best


def _somebody_else(sentence: Sentence, found: Found, name: Name) -> bool:
    """Another last name follows, or another first name comes before."""
    last = sentence[found.after - 1]
    following = sentence[found.after] if found.after < len(sentence) else None
    if following is not None and not last.mark:
        if following.joined == "-":
            return True  # Anne-Laure is not Anne
        if following.capital and not (found.whole and len(name.ways[0]) > 1):
            return True
    if found.first == 0:
        return False
    before = sentence[found.first - 1]
    return (before.capital and not before.mark and found.first > 1
            and not sentence[found.first].joined
            and before.plain not in _GREETINGS | _OPENERS | _TITLES)


# --- what is said around a name -------------------------------------------------

_GREETINGS = {
    "merci", "bonjour", "bonsoir", "salut", "bienvenue", "bravo", "felicitations",
    "hello", "hi", "hey", "thanks", "thank", "welcome", "congratulations", "enchante", "enchantee",
}
_BETWEEN = {  # "merci beaucoup à toi, mon cher Paul"
    "beaucoup", "infiniment", "mille", "fois", "encore", "a", "toi", "vous", "tous", "donc",
    "alors", "mon", "ma", "cher", "chere", "bien", "de", "nouveau", "tres", "you", "so", "much",
    "again", "dear", "my", "back", "monsieur", "madame",
}
_TITLES = {"monsieur", "madame", "mademoiselle", "maitre", "docteur", "professeur", "mister",
           "dr", "pr", "mr", "mrs", "ms", "mme", "m"}
_OPENERS = {
    "alors", "bon", "ben", "bah", "hein", "oui", "non", "ok", "okay", "ouais", "donc", "et",
    "mais", "ecoute", "ecoutez", "dis", "dites", "moi", "voila", "super", "parfait", "genial",
    "top", "euh", "ah", "oh", "eh", "he", "tiens", "allez", "attends", "attendez", "franchement",
    "justement", "carrement", "exactement", "accord", "d", "cher", "chere", "mon", "ma", "toi",
    "vous", "maintenant", "enfin", "deja", "puis", "ensuite", "effectivement", "clairement",
    "aujourd", "hui", "du", "coup", "first", "so", "well", "and", "but", "now", "right", "yes",
    "no", "yeah", "listen", "look", "tell", "me", "ca", "va", "comment", "vas", "y",
}
_COMPLEMENTS = {
    "de", "d", "du", "des", "à", "au", "avec", "chez", "pour", "par", "sur", "sans", "contre",
    "comme", "que", "qu", "ou", "le", "la", "les", "l", "un", "une", "ce", "cet", "cette", "son",
    "sa", "notre", "votre", "leur", "petit", "petite", "grand", "grande", "jeune", "vieux", "est",
    "appelle", "appelles", "appelait", "appelé", "appelée", "nommé", "nommée", "prénom", "vu",
    "connais", "connaît", "connaissez", "connaissais", "entre", "selon", "via", "dont",
    "of", "with", "by", "for", "the", "about", "named", "called", "from", "than", "like", "is",
    "was", "know", "met",
}
_ABOUT_THEM = {"il", "elle", "ils", "elles", "lui", "qui", "que", "dont", "he", "she", "who",
               "they", "his", "her"}
_THEIR_VERBS = {"a", "est", "était", "avait", "fait", "va", "is", "was", "has", "had", "did"}
_YOU = {"tu", "te", "toi", "ton", "ta", "tes", "vous", "votre", "vos", "you", "your", "yours"}
# "Tu vois" and "vous savez" are said to nobody in particular.
_FILLERS = {"vois", "sais", "voyez", "savez", "comprends", "comprenez", "imagines", "know", "see"}
_ASKED_TO = {  # what is asked of somebody right after their name
    "raconte", "racontez", "explique", "expliquez", "dis", "dites", "parle", "parlez", "attends",
    "attendez", "ecoute", "ecoutez", "regarde", "regardez", "arrete", "arretez", "viens", "venez",
    "allez", "tiens", "merci", "bienvenue", "bonjour", "bravo", "tell", "welcome", "thanks",
}
_ASKS = {"raconte", "racontez", "explique", "expliquez", "dis", "dites", "parle", "parlez", "tell"}
_SAYING = {
    "dit", "dis", "disait", "disent", "disais", "disaient", "dire", "demande", "demandent",
    "demandait", "demandaient", "repond", "reponds", "repondu", "repondait", "ecrit", "ecrivait",
    "envoie", "crie", "criait", "genre", "fait", "said", "says", "say", "told", "tells", "asked",
    "asks", "like", "goes",
}
_TOLD_TO = {"me", "m", "nous", "lui", "leur", "se", "s", "il", "elle", "on", "ils", "elles", "j",
            "je", "ont", "avait", "a", "he", "she", "they", "i", "was", "were", "people", "gens",
            "qui"}
_AROUND = 12  # pieces looked at on each side for a "tu"
# Said to somebody who is not there: "Paul, si tu nous regardes".
_TO_THE_CAMERA = re.compile(
    r"\b(si|j espere que) (tu|vous) (nous |m |me )?(regardes?|regardez|ecoutes?|ecoutez|entends"
    r"|entendez|passes|passez)|\b(repose en paix|ou que (tu sois|vous soyez))"
    r"|\bif you( re| are)? (watching|listening|hear|see)")

_PRESENTING = re.compile(
    r"(\b(je|j|on|nous) (recois|recoit|recevons|accueille|accueillons)\b( \w+){0,4}"
    r"|\bvous (le |la )?(presente|presenter)( \w+){0,3}"
    r"|\b(on|nous) (est|sommes|se retrouve|nous retrouvons|va \w+|allons \w+)( \w+){0,3} avec"
    r"( \w+){0,2}"
    r"|\bje suis( \w+){0,2} avec( \w+){0,2}"
    r"|\b(mon|notre|l|my|our|today s) (\w+ )?(invitee?|guest)\b( \w+){0,5}"
    r"|\b(accueillir|recevoir|accueille|recu|interviewer)( \w+){0,3}"
    r"|\bbienvenue a( \w+){0,2}"
    r"|\b(joined by|here with|sitting down with|please welcome|introduce)( \w+){0,3})$")
_THIS_IS = re.compile(r"\b((lui|elle|et la|ici) c est|voici|this is)$")
_IS_HERE = re.compile(
    r"^(est|sera|is|joins) ((avec|with) )?(moi|nous|me|us|mon invitee?|notre invitee?|l invitee?"
    r"|my guest|our guest)\b")


@dataclass(frozen=True)
class Call:
    """A name said in a way that puts its owner in the room."""

    kind: str  # CALLED: the one who listens; PRESENTED: somebody else than the one who speaks
    start: float
    end: float
    sure: float  # from 0 to 1
    text: str
    asks: bool = False  # something is asked of them: the next one to speak is the one called


def _calls_out(sentence: Sentence, found: Found) -> bool:
    """Is the name set apart from what comes before it?"""
    if found.first == 0:
        return True
    before = sentence[found.first - 1]
    if before.mark:
        return True
    # "Et donc toi, Paul": from the start of the clause, only words that open it.
    first = found.first
    while first > 0 and not sentence[first - 1].mark:
        first -= 1
        if sentence[first].plain not in _OPENERS or found.first - first > 5:
            return False
    return True


def _greeted(sentence: Sentence, found: Found) -> str:
    """The word that greets this name, if any."""
    index = found.first - 1
    while index >= 0 and found.first - index <= 6 and sentence[index].plain in _BETWEEN:
        index -= 1
    if index < 0 or sentence[index].plain not in _GREETINGS:
        return ""
    return sentence[index].plain


def _speaks_to(pieces: Sequence[Piece]) -> bool:
    """Is somebody spoken to with these words?"""
    for index, piece in enumerate(pieces):
        if piece.plain == "t" and not (index + 1 < len(pieces) and pieces[index + 1].joined == "'"):
            continue  # "y a-t-il" speaks to nobody
        if piece.plain in _YOU or piece.plain == "t":
            following = pieces[index + 1].plain if index + 1 < len(pieces) else ""
            if following not in _FILLERS:
                return True
    return False


def _reported(sentence: Sentence, found: Found, before: Sentence) -> bool:
    """Is the name inside words that somebody repeats?"""
    if sentence[found.first].quoted:
        return True
    pieces = list(sentence[max(0, found.first - 8):found.first])
    if found.first <= 3 and before and (before[-1].mark.startswith(":") or len(pieces) <= 3):
        pieces = [*before[-3:], *pieces]
    for index, piece in enumerate(pieces):
        if piece.plain not in _SAYING:
            continue
        earlier = [other.plain for other in pieces[max(0, index - 4):index]]
        if {"veux", "veut", "tu", "you"} & set(earlier[-1:]) or (
                {"te", "t", "vous"} & set(earlier) and {"je", "j"} & set(earlier)):
            continue  # "ça veut dire", "je te l'ai dit, Paul"
        if piece.plain in ("genre", "like") or _TOLD_TO & set(earlier[-3:]) or (
                {"te", "t", "vous"} & set(earlier[-1:])):
            return True
    return False


def calls(
    sentence: Sentence, name: Name, *, before: Sentence = (), after: Sentence = (),
    opening: bool = True,
) -> Iterator[Call]:
    """The times this name is called, or its owner presented, in a sentence.

    ``before`` and ``after`` are the sentences around it; ``opening`` says that the talk has
    just begun, the only moment when somebody is presented."""
    for found in find_name(sentence, name):
        last = sentence[found.after - 1]
        ahead, behind = sentence[found.after:], sentence[:found.first]
        previous = behind[-1] if behind and not behind[-1].mark else None
        if _reported(sentence, found, before) or _TO_THE_CAMERA.search(
                " ".join(piece.plain for piece in (*sentence, *after[:_AROUND]))):
            continue

        def call(kind: str, sure: float, found: Found = found) -> Call:
            first, end = sentence[found.first], sentence[found.after - 1]
            asks = "?" in sentence[-1].mark or any(
                piece.plain in _ASKS for piece in sentence[found.after:])
            return Call(kind, first.start, end.end, sure if found.exact else 0.5 * sure,
                        text_of(sentence, found.first, found.after), kind == CALLED and asks)

        said_before = " ".join(piece.plain for piece in behind[-9:])
        said_after = " ".join(piece.plain for piece in ahead[:5])
        if opening and (_PRESENTING.search(said_before) or _IS_HERE.search(said_after)):
            yield call(PRESENTED, 1.0)
            continue
        if opening and found.whole and _THIS_IS.search(said_before):
            yield call(PRESENTED, 0.6)
            continue
        if ahead and ahead[0].plain in _ABOUT_THEM:
            continue  # "Paul, il est parti"
        greeting = _greeted(sentence, found)
        if greeting and not (previous is not None and previous.said == "à"):
            if last.mark or not ahead or _speaks_to(ahead[:_AROUND]) or greeting != "merci":
                yield call(CALLED, 1.0)
            continue
        if not (last.mark or not ahead) or not _calls_out(sentence, found):
            continue
        if previous is not None and previous.said in _COMPLEMENTS and not _opens(behind):
            continue
        if ahead and ahead[0].said in _THEIR_VERBS and not (
                len(ahead) > 1 and ahead[1].joined == "-"):
            continue  # "Paul, est venu", not "Paul, est-ce que…"
        if _listed(sentence, found) or len(sentence) == found.after - found.first:
            continue  # a list of names, or a name alone: "Paul ?"
        near = [*behind[-_AROUND:], *ahead[:_AROUND]]
        if len(near) < _AROUND:
            near += after[:_AROUND - len(near)]
        if _speaks_to(near) or (ahead and ahead[0].plain in _ASKED_TO):
            yield call(CALLED, 0.8)


def _opens(behind: Sequence[Piece]) -> bool:
    """Only opening words since the last mark."""
    clause = []
    for piece in reversed(behind):
        if piece.mark:
            break
        clause.append(piece.plain)
    return all(word in _OPENERS for word in clause)


def _listed(sentence: Sentence, found: Found) -> bool:
    """Is the name one of a list of names: "Paul, Nora, Karim et les autres"?"""
    def alone(pieces: Sequence[Piece]) -> bool:
        return 0 < len(pieces) <= 2 and all(piece.capital for piece in pieces)

    ahead: list[Piece] = []
    for piece in sentence[found.after:found.after + 4]:
        ahead.append(piece)
        if piece.mark:
            break
    behind: list[Piece] = []
    for piece in reversed(sentence[:max(0, found.first - 1)]):
        if piece.mark:
            break
        behind.append(piece)
    if found.first and sentence[found.first - 1].mark:
        behind.insert(0, sentence[found.first - 1])
    else:
        behind = []
    begins = len(behind) == found.first  # a capital that only starts the sentence
    return alone(ahead) or (alone(behind) and not begins)
