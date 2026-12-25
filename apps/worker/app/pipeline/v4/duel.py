"""Which of two clips breaks through? A blind judge, and the tournament built on it.

The judge reads the spoken words of two clips and nothing else: no title, no promise, no author. It
was tried on real French Shorts of the same channel, one that broke through against one that did
not: it found the right one 41 times out of 51, and 16 out of 17 when it was sure of itself (22
December 2026). On the first four seconds alone it did little better than a coin. So whole clips are
compared, never openings.

Every duel is a noisy measure. Strength is fitted on all of them together, each one weighing what
the judge's confidence was worth on real clips. A clip meets others of its own strength, round after
round, and never the same one twice.
"""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .asking import together

PER_CALL = 8  # duels judged in one reading, as when it was measured
ROUNDS = 5
FULL_ROUNDS = 3  # played by everybody; after them only the best half goes on, then the best quarter
SURE_LOSS = 3  # a judge this sure, twice, the order swapped, is believed

Judge = Callable[[str, str], Awaitable[Any]]  # (system prompt, text) -> the JSON of its answer
# How often the judge was right on real clips, by its own confidence.
TRUST = {1: 0.55, 2: 0.62, 3: 0.75, 4: 0.90, 5: 0.93}
_PRIOR = 0.15  # pulls a clip that fought little towards the middle

JUDGE = """Tu connais par coeur ce qui perce en Shorts, Reels et TikTok français. On te donne des paires de clips. Dans chaque paire, les deux clips viennent de la MÊME chaîne, à quelques semaines d'écart. L'un a percé (au moins trois fois plus de vues que l'autre), l'autre non. Tu ne lis que les paroles. Dis lequel a percé.
Réponds avec un seul objet JSON : {"pairs":[{"n":1,"won":"A","sure":3,"why":"dix mots au plus"}]}. "sure" va de 1 (pile ou face) à 5 (certain)."""  # noqa: E501


LEARN = """Voici d'abord des paires d'autres chaînes, avec le résultat. Apprends ce qui a vraiment séparé les deux clips, surtout quand ce n'est pas ce que tu aurais dit.

{seen}


À toi, sans le résultat cette fois :

"""  # noqa: E501


@dataclass(frozen=True)
class Duel:
    a: str  # the two clips, in the order they were read
    b: str
    won: str  # one of the two
    sure: int
    why: str

    @property
    def lost(self) -> str:
        return self.b if self.won == self.a else self.a


@dataclass
class Board:
    """What the duels say so far."""

    names: list[str]
    duels: list[Duel] = field(default_factory=list)

    def strengths(self) -> dict[str, float]:
        """0 is the average clip of the board; +1 beats it about three times out of four."""
        value = dict.fromkeys(self.names, 0.0)
        met = {name: [d for d in self.duels if name in (d.a, d.b)] for name in self.names}
        for _ in range(60):
            for name in self.names:
                slope, bend = -_PRIOR * value[name], _PRIOR
                for duel in met[name]:
                    other = duel.b if duel.a == name else duel.a
                    p = 1 / (1 + math.exp(value[other] - value[name]))
                    trust = TRUST.get(duel.sure, TRUST[3])
                    slope += (trust if duel.won == name else 1 - trust) - p
                    bend += p * (1 - p)
                value[name] += max(-1.0, min(1.0, slope / bend))
            middle = sum(value.values()) / max(1, len(value))
            value = {name: v - middle for name, v in value.items()}
        return value

    def ranked(self) -> list[tuple[str, float]]:
        return sorted(self.strengths().items(), key=lambda x: -x[1])

    def said_of(self, name: str, *, most: int = 6) -> dict[str, list[str]]:
        """Why it won and why it lost: what its next version is written with."""
        won = [d for d in self.duels if d.won == name]
        lost = [d for d in self.duels if d.lost == name]
        return {
            "a_gagne_parce_que": [d.why for d in sorted(won, key=lambda d: -d.sure)[:most]],
            "a_perdu_contre_un_clip_dont_on_dit": [
                d.why for d in sorted(lost, key=lambda d: -d.sure)[:most]
            ],
        }


def next_round(
    board: Board, rng: random.Random, among: Collection[str] | None = None
) -> list[tuple[str, str]]:
    """Neighbours in strength meet, never twice. The order in which a pair is read is drawn.
    `among`: the clips that still play, when the place of the others is known well enough."""
    met = {frozenset((d.a, d.b)) for d in board.duels}
    value = board.strengths()
    names = [n for n in board.names if among is None or n in among]
    waiting = sorted(names, key=lambda n: (-value[n], rng.random()))
    pairs = []
    while len(waiting) > 1:
        first = waiting.pop(0)
        other = next((n for n in waiting if frozenset((first, n)) not in met), None)
        if other is None:
            continue
        waiting.remove(other)
        pairs.append((first, other) if rng.random() < 0.5 else (other, first))
    rng.shuffle(pairs)
    return pairs


def request(pairs: Sequence[tuple[str, str]], words: Mapping[str, str], seen: str = "") -> str:
    text = "\n\n".join(
        f"### Paire {n}\nA : {words[a]}\n\nB : {words[b]}" for n, (a, b) in enumerate(pairs, 1)
    )
    return (LEARN.replace("{seen}", seen) if seen else "") + text


def parse(payload: Any, pairs: Sequence[tuple[str, str]]) -> list[Duel]:
    """The duels that were really answered; an unreadable line is a duel that did not take place."""
    rows = payload.get("pairs") if isinstance(payload, dict) else None
    duels, seen = [], set()
    for raw in rows if isinstance(rows, list) else []:
        if not isinstance(raw, dict) or type(raw.get("n")) is not int:
            continue
        n, won = raw["n"], str(raw.get("won") or "").strip().upper()
        if not 1 <= n <= len(pairs) or n in seen or won not in ("A", "B"):
            continue
        seen.add(n)
        a, b = pairs[n - 1]
        sure = raw.get("sure")
        duels.append(
            Duel(
                a,
                b,
                a if won == "A" else b,
                sure=max(1, min(5, sure)) if type(sure) is int else 3,
                why=" ".join(str(raw.get("why") or "").split())[:140],
            )
        )
    return duels


async def play(
    words: Mapping[str, str],
    ask: Judge,
    *,
    rounds: int = ROUNDS,
    seed: int = 0,
    board: Board | None = None,
    seen: str = "",
    among: Collection[str] | None = None,
    halve: bool = False,
) -> Board:
    """A tournament. A board already played goes on with new clips.

    `seen` holds real pairs with their result: the judge reads them every other round. `halve`: only
    the top matters, so past the first rounds the weaker half stops playing, then half of the rest.
    """
    rng = random.Random(seed)
    board = board or Board([])
    board.names = list(dict.fromkeys([*[n for n in board.names if n in words], *words]))
    board.duels = [d for d in board.duels if d.a in words and d.b in words]
    playing = among
    for n in range(rounds):
        if halve and n >= FULL_ROUNDS:
            ranked = [name for name, _ in board.ranked() if among is None or name in among]
            playing = ranked[: max(2, len(ranked) >> (n - FULL_ROUNDS + 1))]
        pairs = next_round(board, rng, playing)
        if not pairs:
            break
        batches = [pairs[i : i + PER_CALL] for i in range(0, len(pairs), PER_CALL)]
        learned = seen if n % 2 else ""
        answers = await together(
            *(ask(JUDGE, request(batch, words, learned)) for batch in batches)
        )
        for batch, answer in zip(batches, answers, strict=True):
            board.duels.extend(parse(answer, batch))
    return board


async def compare(words: Mapping[str, str], ask: Judge) -> Board:
    """Every clip against every other one, once. For a handful of versions of one story."""
    pairs = [
        pair if n % 2 else pair[::-1]
        for n, pair in enumerate(itertools.combinations(words, 2))
    ]
    board = Board(list(words))
    batches = [pairs[i : i + PER_CALL] for i in range(0, len(pairs), PER_CALL)]
    answers = await together(*(ask(JUDGE, request(batch, words)) for batch in batches))
    for batch, answer in zip(batches, answers, strict=True):
        board.duels.extend(parse(answer, batch))
    return board


async def lost_by(after: str, before: str, ask: Judge) -> str:
    """Why a clip was better before it was changed, or nothing. Read twice, the order swapped."""
    words = {"avant": before, "apres": after}
    pairs = [("avant", "apres"), ("apres", "avant")]
    answers = await together(*(ask(JUDGE, request([pair], words)) for pair in pairs))
    against = [
        duel.why
        for pair, answer in zip(pairs, answers, strict=True)
        for duel in parse(answer, [pair])
        if duel.won == "avant" and duel.sure >= SURE_LOSS
    ]
    return (against[0] or "il ne dit pas pourquoi") if len(against) == len(pairs) else ""
