# ruff: noqa: E501
# French prompt templates keep their natural line length.
"""Replacement moment by the editorial method, hook first, validated by code.

Used only when a moment has no possible opening (no standalone hook sentence and
no valid teaser). The model picks phrase IDs; the code enforces a terminal ending,
22-58 s, a standalone first sentence and no overlap with the other clips.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...models import Transcript
from .hookwriter import JsonChat
from .opening import dependent_opening
from .phrases import Phrase

EDITORIAL_SYSTEM = """Tu sélectionnes des extraits courts pour un compte de clips verticaux à millions de
vues. L'ACCROCHE D'ABORD : la première phrase de l'extrait doit tenir seule et donner envie de rester
(tension, enjeu, chiffre, conflit, mystère), sans contexte manquant (« ça », « il », « et donc » sans
référent sont interdits en ouverture). La fin doit être une phrase terminée qui referme la question.
Durée réelle 22 à 58 secondes. Sélectionne des identifiants de phrases P donnés : l'extrait contient
toutes les phrases de from_phrase à to_phrase incluses ; to_phrase doit être terminal=true. N'invente
rien et ne propose pas les zones marquées DÉJÀ PRIS. Propose 3 candidats classés.
Réponds uniquement avec l'objet JSON demandé."""

EDITORIAL_SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "from_phrase": {"type": "integer"},
                    "to_phrase": {"type": "integer"},
                    "title": {"type": "string"},
                    "why_first_sentence_hooks": {"type": "string"},
                },
                "required": ["from_phrase", "to_phrase", "title", "why_first_sentence_hooks"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["candidates"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Moment:
    first_word: int
    last_word: int
    payoff_first: int
    duration_s: float
    title: str


def editorial_prompt(
    phrases: list[Phrase], taken: list[tuple[int, int]], max_phrase_s: float = 60
) -> str:
    lines = []
    for p in phrases:
        busy = any(p.last_word >= a and p.first_word <= b for a, b in taken)
        duration = p.end_s - p.start_s
        if duration > max_phrase_s:
            continue
        tag = " DÉJÀ PRIS" if busy else ""
        lines.append(f"P{p.id} [{duration:.1f}s; terminal={str(p.terminal).lower()}]{tag} {p.text}")
    return "Transcript par phrases :\n" + "\n".join(lines)


def validate_moment(
    transcript: Transcript,
    phrases: list[Phrase],
    row: dict[str, Any],
    taken: list[tuple[int, int]],
    *,
    min_s: float,
    max_s: float,
) -> tuple[Moment | None, str]:
    try:
        a, b = int(row["from_phrase"]), int(row["to_phrase"])
    except (KeyError, TypeError, ValueError):
        return None, "bad_ids"
    if not 0 <= a <= b < len(phrases):
        return None, "out_of_range"
    first, last = phrases[a], phrases[b]
    if not last.terminal:
        return None, "nonterminal_end"
    if dependent_opening(first.text):
        return None, "dependent_opening"
    duration = transcript.words[last.last_word].end - transcript.words[first.first_word].start
    if not min_s <= duration <= max_s:
        return None, f"duration_{duration:.1f}"
    if any(last.last_word >= x and first.first_word <= y for x, y in taken):
        return None, "overlaps_taken"
    words = transcript.words[first.first_word : last.last_word + 1]
    if any(w.end - w.start < 0.001 for w in words):
        return None, "zero_duration_word"
    return (
        Moment(first.first_word, last.last_word, last.first_word, duration, str(row.get("title"))),
        "ok",
    )


def alternative_moment(
    chat: JsonChat,
    clip_id: str,
    transcript: Transcript,
    phrases: list[Phrase],
    taken: list[tuple[int, int]],
    *,
    min_s: float = 22,
    max_s: float = 58,
) -> tuple[Moment | None, list[dict[str, Any]]]:
    data = chat(
        system=EDITORIAL_SYSTEM,
        user=editorial_prompt(phrases, taken),
        schema=EDITORIAL_SCHEMA,
        item=clip_id,
        stage="moment_replacement",
    )
    audit = []
    for row in data.get("candidates") or []:
        moment, verdict = validate_moment(transcript, phrases, row, taken, min_s=min_s, max_s=max_s)
        audit.append({**row, "verdict": verdict})
        if moment:
            return moment, audit
    return None, audit
