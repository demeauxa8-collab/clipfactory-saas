# ruff: noqa: E501
# French prompt templates keep their natural line length.
"""Hook-first opening: start choice, teaser ("payoff tease first") and the rule.

Everything is a word ID. The model scores sentences and proposes a teaser by word
IDs; the code validates boundaries, durations and the payoff guard, then a fixed
rule decides: keep the start, move it to a standalone hook sentence, prepend a
teaser cut before the reveal, or declare that the moment has no possible opening.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ...models import Transcript
from .hookwriter import JsonChat, content_words, normalized_tokens, numbers
from .phrases import Phrase

# Openings that need a previous sentence to make sense: connectors and replies. Pronouns
# are left to the model's judgement ("Il y a des soirs..." stands alone; "Il m'a dit" may not).
_DEPENDENT = re.compile(
    r"^\s*(et|mais|donc|du coup|alors|parce que|parce qu|puisque|car|en fait|enfin|ensuite|"
    r"après|voilà|bon|bref|euh|oui|non|ouais|aussi|sinon|d'ailleurs|par contre|"
    r"c'est pour ça|c'est ça)\b",
    re.IGNORECASE,
)


def dependent_opening(text: str) -> bool:
    return bool(_DEPENDENT.search(text.replace("\u2019", "'")))


@dataclass(frozen=True)
class StartOption:
    phrase_id: int
    first_word: int
    text: str
    remaining_s: float
    standalone: bool = False
    hook_score: int = 0


@dataclass(frozen=True)
class Teaser:
    first_word: int
    last_word: int
    duration_s: float
    text: str


@dataclass(frozen=True)
class OpeningPlan:
    start_word: int
    start_reason: str
    teaser: Teaser | None
    rule: str  # "first_sentence_is_hook" | "teaser" | "no_opening"
    first_sentence: str
    first_sentence_score: int
    options: tuple[StartOption, ...]
    teaser_rejections: tuple[str, ...] = ()


def start_options(
    phrases: list[Phrase],
    transcript: Transcript,
    first_word: int,
    last_word: int,
    payoff_first: int,
    *,
    min_remaining_s: float,
    limit: int = 6,
) -> list[StartOption]:
    """Sentence starts inside the moment that still leave a full clip before the payoff."""
    end = transcript.words[last_word].end
    options = []
    for phrase in phrases:
        if phrase.first_word < first_word or phrase.first_word >= payoff_first:
            continue
        if phrase.first_word != first_word and not _starts_sentence(phrases, phrase):
            continue
        remaining = end - transcript.words[phrase.first_word].start
        if remaining < min_remaining_s:
            break
        options.append(StartOption(phrase.id, phrase.first_word, phrase.text, remaining))
        if len(options) == limit:
            break
    return options


def _starts_sentence(phrases: list[Phrase], phrase: Phrase) -> bool:
    previous = next((p for p in phrases if p.last_word == phrase.first_word - 1), None)
    return previous is None or previous.terminal


def _boundary_after(transcript: Transcript, marks: dict[int, str], index: int) -> bool:
    words = transcript.words
    gap = words[index + 1].start - words[index].end if index + 1 < len(words) else 1.0
    return bool(marks.get(index)) or gap >= 0.06


def snap_teaser(
    transcript: Transcript,
    first: int,
    last: int,
    *,
    marks: dict[int, str],
    payoff_first: int,
    min_s: float,
    max_s: float,
    max_back: int = 4,
) -> tuple[int, int]:
    """Move a proposed teaser onto real boundaries: a start after a clause end or a pause,
    an end on a clause end or a measured pause, within the duration limits and before
    the payoff. Returns the proposal unchanged when nothing better exists."""
    words = transcript.words
    if not 0 <= first <= last < len(words):
        return first, last
    start = first
    for k in range(first, max(-1, first - max_back - 1), -1):
        if k == 0 or _boundary_after(transcript, marks, k - 1):
            start = k
            break
    ends = [
        j
        for j in range(start, min(payoff_first, len(words) - 1))
        if min_s <= words[j].end - words[start].start <= max_s
        and _boundary_after(transcript, marks, j)
    ]
    if not ends:
        return first, last
    return start, min(ends, key=lambda j: (abs(j - last), j))


def validate_teaser(
    transcript: Transcript,
    first: int,
    last: int,
    *,
    clip_first: int,
    clip_last: int,
    payoff_first: int,
    payoff_text: str,
    setup_text: str,
    marks: dict[int, str],
    min_s: float,
    max_s: float,
) -> tuple[Teaser | None, list[str]]:
    issues = []
    words = transcript.words
    if not clip_first <= first <= last <= clip_last:
        return None, ["outside_clip"]
    if first == clip_first:
        issues.append("is_the_opening")
    if last >= payoff_first:
        issues.append("inside_payoff")
    duration = words[last].end - words[first].start
    if not min_s <= duration <= max_s:
        issues.append(f"duration_{duration:.2f}")
    if any(words[i].end - words[i].start < 0.001 for i in range(first, last + 1)):
        issues.append("zero_duration_word")
    text = " ".join(words[i].word.strip() for i in range(first, last + 1))
    reveal_words = content_words(payoff_text) - content_words(setup_text)
    reveal_numbers = numbers(payoff_text) - numbers(setup_text)
    if len(content_words(text) & reveal_words) >= 2 or numbers(text) & reveal_numbers:
        issues.append("reveals_payoff")
    # A teaser ends on a clause boundary or a real pause, never glued to the next word.
    if not _boundary_after(transcript, marks, last):
        issues.append("no_boundary_after")
    tokens = normalized_tokens(text)
    if tokens and tokens[-1] in {"de", "du", "des", "le", "la", "les", "un", "une", "et", "à"}:
        issues.append("dangling_end")
    if issues:
        return None, issues
    return Teaser(first, last, duration, text), []


OPENING_SYSTEM = """Tu es monteur en chef d'un compte de clips verticaux à millions de vues. On te donne un
extrait de podcast, phrase par phrase, avec les identifiants de mots. Tu notes les ouvertures possibles
et tu proposes un « extrait d'abord » (teaser).
- hook_score de 0 à 4 : 4 = la phrase seule arrête le scroll (tension, enjeu, mystère, affirmation forte) ;
  0 = phrase plate ou de transition.
- standalone : vrai si la phrase se comprend sans ce qui précède (pas de « ça », « il », « et donc »
  sans référent, pas de contexte manquant).
- teaser : 1,2 à 2,5 secondes prises AILLEURS dans l'extrait (pas la première phrase), la phrase la plus
  intrigante, COUPÉE AVANT la révélation : elle pose la question, la suite y répond. Donne le premier et
  le dernier identifiant de mot. Jamais dans la chute. Si rien ne convient, mets les deux à -1.
Réponds uniquement avec l'objet JSON demandé."""

OPENING_SCHEMA = {
    "type": "object",
    "properties": {
        "starts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "phrase_id": {"type": "integer"},
                    "standalone": {"type": "boolean"},
                    "hook_score": {"type": "integer"},
                    "why": {"type": "string"},
                },
                "required": ["phrase_id", "standalone", "hook_score", "why"],
                "additionalProperties": False,
            },
        },
        "teaser_first_word": {"type": "integer"},
        "teaser_last_word": {"type": "integer"},
        "teaser_why": {"type": "string"},
    },
    "required": ["starts", "teaser_first_word", "teaser_last_word", "teaser_why"],
    "additionalProperties": False,
}


def opening_prompt(
    transcript: Transcript,
    phrases: list[Phrase],
    options: list[StartOption],
    clip_first: int,
    clip_last: int,
    payoff_first: int,
) -> str:
    lines = []
    for phrase in phrases:
        if phrase.last_word < clip_first or phrase.first_word > clip_last:
            continue
        ids = " ".join(
            f"{i}:{transcript.words[i].word.strip()}"
            for i in range(max(phrase.first_word, clip_first), min(phrase.last_word, clip_last) + 1)
        )
        tag = " [CHUTE]" if phrase.last_word >= payoff_first else ""
        lines.append(f"P{phrase.id}{tag} {ids}")
    ask = ", ".join(f"P{o.phrase_id}" for o in options)
    return (
        "Extrait (P = phrase, chaque mot précédé de son identifiant) :\n"
        + "\n".join(lines)
        + f"\n\nNote les ouvertures candidates : {ask}. Puis propose le teaser."
    )


def plan_opening(
    chat: JsonChat,
    clip_id: str,
    transcript: Transcript,
    phrases: list[Phrase],
    marks: dict[int, str],
    *,
    clip_first: int,
    clip_last: int,
    payoff_first: int,
    min_remaining_s: float = 25,
    teaser_min_s: float = 1.2,
    teaser_max_s: float = 2.5,
    hook_threshold: int = 3,
) -> tuple[OpeningPlan, dict[str, Any]]:
    options = start_options(
        phrases,
        transcript,
        clip_first,
        clip_last,
        payoff_first,
        min_remaining_s=min_remaining_s,
    )
    if not options:
        raise ValueError("no_start_option")
    data = chat(
        system=OPENING_SYSTEM,
        user=opening_prompt(transcript, phrases, options, clip_first, clip_last, payoff_first),
        schema=OPENING_SCHEMA,
        item=clip_id,
        stage="opening",
    )
    scored = {int(s["phrase_id"]): s for s in data.get("starts") or []}
    rated = []
    for option in options:
        row = scored.get(option.phrase_id, {})
        text = option.text
        standalone = bool(row.get("standalone")) and not dependent_opening(text)
        rated.append(
            StartOption(
                option.phrase_id,
                option.first_word,
                text,
                option.remaining_s,
                standalone,
                max(0, min(4, int(row.get("hook_score") or 0))),
            )
        )
    original = rated[0]
    payoff_text = " ".join(transcript.words[i].word for i in range(payoff_first, clip_last + 1))
    setup_text = " ".join(transcript.words[i].word for i in range(clip_first, payoff_first))
    proposed = (int(data.get("teaser_first_word", -1)), int(data.get("teaser_last_word", -1)))
    snapped = snap_teaser(
        transcript,
        *proposed,
        marks=marks,
        payoff_first=payoff_first,
        min_s=teaser_min_s,
        max_s=teaser_max_s,
    )
    teaser, rejections = validate_teaser(
        transcript,
        *snapped,
        clip_first=clip_first,
        clip_last=clip_last,
        payoff_first=payoff_first,
        payoff_text=payoff_text,
        setup_text=setup_text,
        marks=marks,
        min_s=teaser_min_s,
        max_s=teaser_max_s,
    )
    hooks = [o for o in rated if o.standalone and o.hook_score >= hook_threshold]
    if original in hooks:
        start, reason, rule = original, "original_first_sentence_is_hook", "first_sentence_is_hook"
    elif hooks:
        start = max(hooks, key=lambda o: (o.hook_score, o.remaining_s))
        reason, rule = "moved_to_standalone_hook_sentence", "first_sentence_is_hook"
    else:
        standalone = [o for o in rated if o.standalone]
        start = (
            max(standalone, key=lambda o: (o.hook_score, o.remaining_s)) if standalone else original
        )
        reason = "best_standalone_start" if standalone else "original_start"
        rule = "teaser" if teaser and teaser.first_word > start.first_word else "no_opening"
    if rule != "teaser":
        teaser_kept = None
    else:
        teaser_kept = teaser
    plan = OpeningPlan(
        start_word=start.first_word,
        start_reason=reason,
        teaser=teaser_kept,
        rule=rule,
        first_sentence=start.text,
        first_sentence_score=start.hook_score,
        options=tuple(rated),
        teaser_rejections=tuple(rejections),
    )
    return plan, data
