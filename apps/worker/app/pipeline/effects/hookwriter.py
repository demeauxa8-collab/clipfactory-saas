# ruff: noqa: E501
# French prompt templates keep their natural line length.
"""Hook writer: five candidates, code-checked constraints, pairwise LLM tournament.

The model writes words; the code decides what is acceptable. A hook is rejected,
never repaired by truncation, when it breaks a rule: more than two lines of 38
characters, an ellipsis or a cut sentence, a greeting, an emoji or a hashtag, an
unsupported claim, or words that give away the payoff.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

MAX_LINES = 2
MAX_LINE_CHARS = 38
FORMULAS = (
    "erreur",
    "contre_intuitif",
    "transformation",
    "avertissement",
    "secret",
    "histoire",
)

_GREETING = re.compile(
    r"^\s*(salut|bonjour|bonsoir|coucou|hello|hey|yo\b|bienvenue|aujourd.hui,? (je|on) |"
    r"dans cette vid[ée]o|je m.appelle|moi c.est|je suis \w+ et)",
    re.IGNORECASE,
)
_ELLIPSIS = re.compile(r"\.\.|\u2026")
_EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f\u200d]")
_DANGLING = frozenset(
    """de du des d le la les l un une et ou à au aux pour par avec sans que qu qui dont
    mais donc car en sur dans son sa ses mon ma mes ton ta tes ce cet cette ces il elle on
    je tu nous vous ils elles se ne n plus très trop si comme quand lorsque parce""".split()
)
_STOP = frozenset(
    """a à au aux avec ce ces cet cette c ça ca d dans de des du elle elles en et est été être
    il ils j je l la le les leur lui m ma mais me mes mon même n ne ni nos notre nous on ou où
    par pas pour qu que qui s sa se ses si son sur t ta te tes ton tu un une vos votre vous y
    ai as avait avoir fait faire tout tous toute toutes très plus moins bien comme quand alors
    donc parce car aussi encore déjà jamais toujours rien chose choses vraiment juste
    quelqu quelque peu beaucoup trop c'est j'ai qu'il qu'on n'est""".split()
)


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("\u2019", "'")
    return text


def content_words(text: str) -> set[str]:
    """Lower-cased content words (4+ letters, not function words), elisions split."""
    words = set()
    for token in re.findall(r"[\w']+", _fold(text)):
        for atom in re.split(r"'", token):
            if len(atom) >= 4 and atom not in _STOP and not atom.isdigit():
                words.add(atom)
    return words


def numbers(text: str) -> set[str]:
    return {n.replace(" ", "") for n in re.findall(r"\d[\d  .,]*\d|\d", _fold(text))}


def normalized_tokens(text: str) -> list[str]:
    return [a for t in re.findall(r"[\w']+", _fold(text)) for a in t.split("'") if a]


def layout_lines(
    text: str, max_chars: int = MAX_LINE_CHARS, max_lines: int = MAX_LINES
) -> tuple[str, ...] | None:
    """Balanced line break at a word boundary, or None when the rule cannot hold."""
    words = " ".join(text.split()).split(" ")
    if not words or not words[0]:
        return None
    one = " ".join(words)
    if len(one) <= max_chars:
        return (one,)
    if max_lines < 2:
        return None
    best = None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        if len(a) > max_chars or len(b) > max_chars:
            continue
        # Prefer breaking after punctuation, never after a function word ("dans les /
        # murs"), then the most balanced pair.
        punct = 0 if re.search(r"[,:;?!]$", a) else 1
        dangling = 1 if normalized_tokens(a)[-1:] and normalized_tokens(a)[-1] in _DANGLING else 0
        key = (dangling, punct, max(len(a), len(b)), abs(len(a) - len(b)))
        if best is None or key < best[0]:
            best = (key, (a, b))
    return best[1] if best else None


def reveal_words(payoff_text: str, setup_text: str) -> tuple[set[str], set[str]]:
    """Content words and numbers that only the payoff says: they carry the reveal."""
    return (
        content_words(payoff_text) - content_words(setup_text),
        numbers(payoff_text) - numbers(setup_text),
    )


def hook_violations(
    text: str,
    *,
    payoff_text: str,
    setup_text: str,
    transcript_text: str,
    support: str = "",
) -> list[str]:
    issues = []
    clean = " ".join(text.split())
    if not clean:
        return ["empty"]
    if layout_lines(clean) is None:
        issues.append("too_long")
    if _ELLIPSIS.search(clean):
        issues.append("ellipsis")
    if _EMOJI.search(clean):
        issues.append("emoji")
    if "#" in clean or "@" in clean:
        issues.append("hashtag")
    if _GREETING.search(clean):
        issues.append("greeting")
    last = normalized_tokens(clean)[-1:] or [""]
    if re.search(r"[,;:\-]$", clean) or last[0] in _DANGLING:
        issues.append("truncated")
    if clean.count("\u00ab") != clean.count("\u00bb") or clean.count('"') % 2:
        issues.append("truncated")
    if clean.count("(") != clean.count(")"):
        issues.append("truncated")
    letters = [c for c in clean if c.isalpha()]
    if len(letters) > 8 and sum(c.isupper() for c in letters) / len(letters) > 0.5:
        issues.append("shouting")
    words, nums = reveal_words(payoff_text, setup_text)
    hits = content_words(clean) & words
    if len(hits) >= 2 or numbers(clean) & nums:
        issues.append("reveals_payoff")
    # A number nobody says in the clip is an invention (same rule as the montage planner).
    if numbers(clean) - numbers(transcript_text):
        issues.append("invented_number")
    if support:
        quote = " ".join(normalized_tokens(support))
        if len(quote.split()) < 3 or quote not in " ".join(normalized_tokens(transcript_text)):
            issues.append("unsupported")
    else:
        issues.append("unsupported")
    return sorted(set(issues))


@dataclass(frozen=True)
class HookContext:
    clip_id: str
    speaker: str
    transcript_text: str
    setup_text: str
    payoff_text: str
    first_sentence: str
    duration_s: float


@dataclass
class HookCandidate:
    text: str
    formula: str
    promise: str
    support: str
    violations: list[str] = field(default_factory=list)
    wins: int = 0

    @property
    def lines(self) -> tuple[str, ...] | None:
        return layout_lines(self.text)


JsonChat = Callable[..., dict[str, Any]]

WRITER_SYSTEM = """Tu es le rédacteur en chef d'un compte de clips verticaux qui fait des millions de vues
(business, entrepreneuriat, développement personnel). Tu écris le TEXTE D'ACCROCHE affiché en haut de
l'écran dès la première image d'un extrait de podcast ou d'interview.

Règles, toutes obligatoires :
1. L'accroche PROMET sans RÉVÉLER. Elle ouvre une question que seul l'extrait referme. Jamais la
   conclusion, la leçon finale ni le chiffre de la chute.
2. Une formule par accroche, cinq accroches différentes : erreur (« L'erreur qui... »), contre_intuitif
   (« Pourquoi... »), transformation (avant/après, « De ... à ... »), avertissement (« Ne fais jamais... »),
   secret (« Ce que personne ne dit sur... »), ou histoire (le début d'une scène racontée comme à un ami,
   ex. « Il a dit à ses parents qu'il quitterait son CDI, ils ont ri »).
3. Des enjeux et du concret : un chiffre, un lieu, une situation, une conséquence, mais SEULEMENT s'ils
   sont dans les paroles. N'invente rien. Chaque accroche cite dans "support" un passage EXACT du
   transcript (au moins 4 mots consécutifs, copiés tels quels) qui la justifie.
4. Jamais de salutation ni de présentation (« Salut », « Dans cette vidéo », « Je suis... »), jamais
   d'emoji, de hashtag, de points de suspension, de majuscules partout.
5. Pas de prénom inconnu du public : écris « sa compagne », « un ami », « son associé ».
6. Français naturel et parlé, phrase complète, au présent ou au passé composé, comme un humain l'écrirait.
7. Format : 2 lignes au plus, 38 caractères par ligne au plus, espaces compris (6 à 12 mots).
   Vise 40 à 70 caractères au total.
8. Aucune exagération : pas d'adjectif, de chiffre ou de fait plus fort que ce qui est dit
   (pas de « destructrice », « des millions », « tout perdu » si les paroles ne le disent pas).
Réponds uniquement avec l'objet JSON demandé."""

WRITER_SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "formula": {"type": "string", "enum": list(FORMULAS)},
                    "promise": {"type": "string"},
                    "support": {"type": "string"},
                },
                "required": ["text", "formula", "promise", "support"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["candidates"],
    "additionalProperties": False,
}

JUDGE_SYSTEM = """Tu es éditeur en chef d'un compte de clips à millions de vues. Deux textes d'accroche
sont candidats pour le même extrait. Choisis celui qui donnera le plus envie de regarder la suite, lu en
moins de deux secondes au-dessus de la première image.
Critères, dans l'ordre : curiosité sans révéler la chute ; enjeux concrets et spécifiques ; fidélité
stricte aux paroles (aucune invention) ; français naturel, pas robotique ni traduit ; clarté immédiate.
Une accroche qui révèle la chute, invente ou exagère (un mot plus fort que les paroles) perd
toujours. Réponds uniquement avec l'objet JSON demandé."""

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "winner": {"type": "string", "enum": ["A", "B"]},
        "margin": {"type": "integer", "description": "1 = close, 3 = clear"},
        "reason": {"type": "string"},
    },
    "required": ["winner", "margin", "reason"],
    "additionalProperties": False,
}


def _clip_brief(context: HookContext) -> str:
    return (
        f"Contexte : {context.speaker}. Durée de l'extrait : {context.duration_s:.0f} s.\n"
        f"Transcript de l'extrait :\n{context.transcript_text}\n\n"
        f"CHUTE (à ne jamais révéler) : {context.payoff_text}\n"
        f"Première phrase entendue : {context.first_sentence}"
    )


def generate_candidates(
    chat: JsonChat, context: HookContext, *, feedback: str = "", count: int = 5
) -> list[HookCandidate]:
    user = _clip_brief(context) + f"\n\nÉcris {count} accroches, une par formule différente."
    if feedback:
        user += "\n\nTes propositions précédentes ont été refusées pour ces raisons : " + feedback
    data = chat(
        system=WRITER_SYSTEM,
        user=user,
        schema=WRITER_SCHEMA,
        item=context.clip_id,
        stage="hook_writer",
    )
    result = []
    for row in data.get("candidates") or []:
        candidate = HookCandidate(
            text=" ".join(str(row.get("text", "")).split()),
            formula=str(row.get("formula", "")),
            promise=str(row.get("promise", "")),
            support=str(row.get("support", "")),
        )
        candidate.violations = hook_violations(
            candidate.text,
            payoff_text=context.payoff_text,
            setup_text=context.setup_text,
            transcript_text=context.transcript_text,
            support=candidate.support,
        )
        result.append(candidate)
    return result


@dataclass
class Match:
    a: str
    b: str
    votes: list[dict[str, Any]]
    winner: str


def judge(chat: JsonChat, context: HookContext, a: HookCandidate, b: HookCandidate) -> Match:
    """Two readings with the order swapped; the summed signed margins decide."""
    votes = []
    score = 0
    for first, second, label in ((a, b, "ab"), (b, a, "ba")):
        data = chat(
            system=JUDGE_SYSTEM,
            user=_clip_brief(context)
            + f"\n\nAccroche A : « {first.text} »\nAccroche B : « {second.text} »",
            schema=JUDGE_SCHEMA,
            item=f"{context.clip_id}:{label}",
            stage="hook_judge",
        )
        margin = max(1, min(3, int(data.get("margin") or 1)))
        picked_first = data.get("winner") == "A"
        # Positive score favours candidate a whatever its displayed position.
        score += margin if (picked_first == (first is a)) else -margin
        votes.append({"order": label, **data})
    if score == 0:  # split decision: the shorter, then the one with a number
        winner = min((a, b), key=lambda c: (len(c.text), not numbers(c.text)))
    else:
        winner = a if score > 0 else b
    return Match(a.text, b.text, votes, winner.text)


def tournament(
    chat: JsonChat, context: HookContext, candidates: list[HookCandidate]
) -> tuple[HookCandidate, list[Match]]:
    """Single elimination over the valid candidates, in the writer's order."""
    pool = [c for c in candidates if not c.violations]
    if not pool:
        raise ValueError("no_valid_hook")
    matches: list[Match] = []
    while len(pool) > 1:
        survivors = []
        if len(pool) % 2:
            survivors.append(pool[0])  # bye for the writer's first choice
            pool = pool[1:]
        for left, right in zip(pool[::2], pool[1::2], strict=True):
            match = judge(chat, context, left, right)
            matches.append(match)
            winner = left if match.winner == left.text else right
            winner.wins += 1
            survivors.append(winner)
        pool = survivors
    return pool[0], matches
