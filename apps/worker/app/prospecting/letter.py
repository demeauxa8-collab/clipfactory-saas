"""Writing to somebody who has never heard of us, with a clip of their own video as only reason.

Three steps, the ones that already work for the text at the top of a clip (`v4/headline.py`): a
model writes several messages, each through another door; code throws away what is false or worn
(`flaws.py`) and the writer gets one chance to correct what came back; a reader who takes the place
of the person puts the rest in order. The sender always has two to choose from, and sends them by
hand: nothing here goes out by itself.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .case import EMAIL, NOTE, Case, Road, brings_the_other, minute, road_of, the_other, told
from .flaws import Letter, declines, flaws, said_before, twins
from .instructions import READER, system_prompt

OFFERED = 2  # messages the sender chooses from
READ = 5  # messages handed to the reader
MAX_CHARS = 1600
ASK = "\n\nÉcris les messages."

Ask = Callable[[str, str], Awaitable[Any]]  # instructions, question, and the JSON that comes back

@dataclass(frozen=True)
class Written:
    """What the sender receives: the messages to choose from, the best one first."""

    offered: tuple[Letter, ...]
    spare: tuple[Letter, ...] = ()  # good too, for whoever asks for another one
    refused: tuple[tuple[Letter, tuple[str, ...]], ...] = field(default=(), repr=False)


def request(case: Case, wish: str = "") -> str:
    """The question. ``wish``: what the sender asks to change, in their own words."""
    end = f"\n\nCE QUE CELUI QUI ÉCRIT DEMANDE CETTE FOIS\n{wish.strip()}" if wish.strip() else ""
    return told(case) + end + ASK


def again(case: Case, returned: Sequence[tuple[Letter, Sequence[str]]], wish: str = "") -> str:
    """The same question, with what came back and why."""
    lines = []
    for letter, why in returned:
        subject = f"Objet : {letter.subject}\n" if letter.subject else ""
        lines.append(f"{letter.door}. {subject}{letter.text}\nÀ corriger : {' ; '.join(why)}.")
    return (
        request(case, wish).removesuffix(ASK)
        + "\n\nCES MESSAGES SONT REVENUS\n"
        + "\n\n".join(lines)
        + "\n\nRéécris-les en entier : corrige ce qui est dit, garde ce qui sonnait juste. "
        "Un défaut corrigé par une formule toute faite reste un défaut."
    )


def parse(payload: Any, road: Road) -> list[Letter]:
    """The messages of an answer, whatever small liberties it takes with its shape."""
    rows = payload.get("messages") if isinstance(payload, Mapping) else payload
    letters = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, str):
            row = {"texte": row}
        if not isinstance(row, Mapping):
            continue
        text, subject = _clean(row.get("texte")), _line(row.get("objet"))
        if road is EMAIL and not subject:
            head = re.match(r"\s*(?:objet|subject)\s*:\s*(.+)\n+", text, re.I)
            if head:
                subject, text = head.group(1).strip(), text[head.end() :].strip()
        if text:
            letters.append(
                Letter(text, subject if road is EMAIL else "", str(row.get("porte", ""))[:1])
            )
    return letters


# No letter of any language: the base refuses a null, and half of an emoji cannot be written.
_UNWRITABLE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]")


def _clean(value: Any) -> str:
    text = _UNWRITABLE.sub("", str(value or ""))[:MAX_CHARS]
    text = re.sub(r"[ \t]+\n", "\n", re.sub(r"\n{3,}", "\n\n", text))
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    if text[:1] == text[-1:] == '"' and text.count('"') == 2:  # the whole message in quotes
        text = text[1:-1].strip()
    return text  # an English message may open on their words: that quote is part of it


def _line(value: Any) -> str:
    return " ".join(_UNWRITABLE.sub(" ", str(value or "")).split())[:120]


def reader_request(case: Case, letters: Sequence[Letter]) -> str:
    who = case.to.name or "la personne qui a publié la vidéo"
    shown = {}
    for name, letter in zip("ABCDEFGH", letters, strict=False):
        shown[name] = f"{letter.subject}\n\n{letter.text}" if letter.subject else letter.text
    return (
        f"TU ES {who}\n" + "\n".join(case.to.known) + f"\n\nTA VIDÉO : « {case.title} »\n"
        "CE QU'ON ENTEND DANS LE PASSAGE\n"
        + case.cuts[0].heard[:900]
        + (f"\n\nCE QUE TU VIENS DE LUI ÉCRIRE\n{case.answer}" if case.answer else "")
        + "\n\nLES MESSAGES\n"
        + json.dumps(shown, ensure_ascii=False, indent=1)
    )


def ranked(payload: Any, letters: Sequence[Letter]) -> list[Letter]:
    """In the reader's order: the ones they would answer, then the others, and last of all what
    would make them wince. A message the reader forgot keeps its place among the others."""
    said = payload if isinstance(payload, Mapping) else {}
    names = dict(zip("ABCDEFGH", letters, strict=False))
    order = [n for n in dict.fromkeys((*_names(said.get("ordre")), *names)) if n in names]
    answered, winced = set(_names(said.get("repond"))), set(_names(said.get("agace")))
    return [names[n] for n in sorted(order, key=lambda n: (n in winced, n not in answered))]


def _names(value: Any) -> list[str]:
    return [str(one) for one in value] if isinstance(value, list) else []


def apart(letters: Sequence[Letter], many: int = OFFERED, case: Case | None = None) -> list[Letter]:
    """The best ones that do not say the same thing in the same words. With the case, the ones
    that do not bring the clip with the same sentence either come first: whoever writes to two
    people today sends them two different messages."""
    kept: list[Letter] = []
    for own in (True, False) if case else (False,):
        for letter in letters:
            if len(kept) >= many or letter in kept or any(twins(letter, one) for one in kept):
                continue
            if not (own and case and said_before(letter.text, case, [x.text for x in kept])):
                kept.append(letter)
    return [letter for letter in letters if letter in kept]


async def write(
    case: Case, network: str, ask: Ask, *, kind: str = "first", wish: str = ""
) -> Written:
    """Two messages to choose from. Raises whatever ``ask`` raises when nobody answers."""
    road, about = road_of(network, kind), kind
    if brings_the_other(network, kind, len(case.cuts)):
        case, about = the_other(case), "second" if kind == "clip" else kind
    system = system_prompt(case, network, about)
    answer = await ask(system, request(case, wish))
    no = kind == "reply" and (declines(case.answer) or _says_no(answer))
    good, refused = _sorted_out(parse(answer, road), case, road, kind, no)
    if len(apart(good)) < OFFERED and refused:
        more, still = _sorted_out(
            parse(await ask(system, again(case, refused, wish)), road), case, road, kind, no
        )
        good, refused = good + more, still
    if len(good) > 2:  # with two, the sender reads both anyway
        read = good[:READ]
        good = ranked(await ask(READER, reader_request(case, read)), read) + good[READ:]
    offered = apart(good, case=case) or [plain(case, road, kind, declined=no)]
    return Written(
        tuple(offered),
        tuple(letter for letter in good if letter not in offered),
        tuple((letter, tuple(why)) for letter, why in refused),
    )


def _says_no(payload: Any) -> bool:
    """The writer read their answer as a no."""
    return isinstance(payload, Mapping) and payload.get("non") is True


def _sorted_out(
    letters: Sequence[Letter], case: Case, road: Road, kind: str, declined: bool = False
) -> tuple[list[Letter], list[tuple[Letter, list[str]]]]:
    good: list[Letter] = []
    refused: list[tuple[Letter, list[str]]] = []
    for letter in letters:
        why = flaws(letter, case, road, kind=kind, declined=declined)
        if why:
            refused.append((letter, why))
        else:
            good.append(letter)
    return good, refused


def _plain_reply(case: Case, kind: str, declined: bool = False) -> str:
    opens, close = _short(case.cuts[0].passages[0].words), case.to.close
    if declined:
        if not case.language.startswith("fr"):
            return "Understood, thanks for getting back to me. The clip is still yours."
        yours, you = ("ta", "toi") if close else ("votre", "vous")
        return f"C'est noté, merci de {yours} réponse. Le clip reste à {you}."
    if not case.language.startswith("fr"):
        if kind == "reply":
            return "Thanks for getting back to me. I'll check and tell you here, is that okay?"
        if kind == "clip" and not case.seen:
            return f'Here it is, right below. First you hear "{opens}". Want the other version?'
        return (
            f'Here\'s the other version, right below. First you hear "{opens}". Which one '
            "would you keep?"
        )
    want, keep = ("Tu veux", "tu garderais") if close else ("Voulez-vous", "vous garderiez")
    if kind == "reply":
        yours, to_you = ("ta", "te") if close else ("votre", "vous")
        okay = "ça te va" if close else "cela vous convient"
        return f"Merci de {yours} réponse. Je regarde et je {to_you} redis ici, {okay} ?"
    if kind == "clip" and not case.seen:
        return (
            f"Le voilà, juste en dessous. On y entend d'abord « {opens} ». {want} voir l'autre "
            "version ?"
        )
    return (
        f"Voilà l'autre version, juste en dessous. On y entend d'abord « {opens} ». Laquelle "
        f"{keep} ?"
    )


def _short(heard: str, most: int = 12) -> str:
    """The first sentence heard, or its first words when it is long."""
    first = re.split(r"(?<=[.!?…])\s", heard.strip(), maxsplit=1)[0].rstrip(".,;: ")
    parts = first.split()
    if len(parts) <= most:
        return first
    cut = " ".join(parts[:most]).rstrip(".,;: ")
    whole = cut.rpartition(",")[0]  # rather than in the middle of what they were saying
    return whole if len(whole.split()) > 3 else cut


def plain(case: Case, road: Road, kind: str = "first", *, declined: bool = False) -> Letter:
    """When no message holds: the facts, one after the other. True, short, and to be edited."""
    if kind != "first":
        return Letter(_plain_reply(case, kind, declined))
    cut, close, english = case.cuts[0], case.to.close, not case.language.startswith("fr")
    at, long, me = minute(cut.passages[0].at), cut.shown, case.sender.name
    quote = _short(cut.passages[0].words, 12 if road.chars > NOTE.chars else 8)
    if english:
        hello, scene = f"Hi {case.to.name}".strip(), f'at {at} in your video we hear "{quote}".'
        clip = f"The clip is {long} seconds long and it's yours."
        end = "Can I send it here?"
        if road.carries:
            end = "It's right below. Want to see the other version?"
        leave = "If you'd rather not hear from me, just say no and I won't write again."
    else:
        want, to_you = ("Tu veux", "t'") if close else ("Voulez-vous", "vous ")
        hello = f"{'Salut' if close else 'Bonjour'} {case.to.name}".strip()
        scene = f"à {at} de {'ta' if close else 'votre'} vidéo, on entend « {quote} »."
        clip = f"Le clip dure {long} secondes et il est à {'toi' if close else 'vous'}."
        end = f"Je {'te' if close else 'vous'} l'envoie ici ?"
        if road.carries:
            end = f"Il est juste en dessous. {want} voir l'autre version ?"
        leave = f"Si c'est non, un mot suffit et je ne {to_you}écris plus."
    if road is EMAIL:
        text = f"{hello},\n\n{scene[0].upper()}{scene[1:]} {clip}\n\n{end}\n\n{leave}\n\n{me}"
        return Letter(text, f"« {' '.join(quote.split()[:4])} », {at}")
    return Letter(f"{hello}, {scene} {clip} {end}".strip())  # the network shows who writes
