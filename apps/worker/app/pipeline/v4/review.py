"""Step 6: a stranger watches the rendered clip, then the editor sees it too and corrects.

The stranger is told nothing: not the idea, not the campaign. It says at which second it leaves and
what was on screen. The editor then gets its own clip picture by picture, with that departure, and
changes what caused it. Two rounds at most, and the best version wins, not the last one. A clip that
still loses its viewer is not patched again: the same scene is told by its next best script.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from .ideas import Idea, alike

ROUNDS = 2
VOICE_PRICES = ("couper", "deplacer", "moment")  # the words are at fault, not what is shown


@dataclass(frozen=True)
class Watched:
    leaves_at: float | None  # None: stayed until the end
    because: str
    fix: str
    price: str
    duration: float

    @property
    def share(self) -> float:
        """How much of the clip was watched."""
        return 1.0 if self.leaves_at is None else min(1.0, self.leaves_at / max(0.1, self.duration))

    @property
    def part(self) -> str:
        """Which track has to change."""
        if self.leaves_at is None:
            return ""
        return "voice" if self.price in VOICE_PRICES else "dress"

    def told(self) -> str:
        if self.leaves_at is None:
            return ""
        return (
            f"Il est parti à {self.leaves_at:.1f} s sur {self.duration:.1f} s. Ce qu'il a vu : "
            f"{self.because} Ce qu'il propose : {self.fix} Il ne connaît pas ton idée : corrige "
            "la cause, pas forcément comme il le dit."
        )


SAME_SCENE = 0.5  # of the shorter script


def relief(
    lost: str, ideas: dict[str, Idea], strength: dict[str, float], *, taken: Collection[str] = ()
) -> str | None:
    """The strongest other script of the same scene, never one that repeats a clip already kept."""
    scene, kept = ideas[lost], [ideas[n] for n in taken if n != lost and n in ideas]
    same = [
        name
        for name, idea in ideas.items()
        if name != lost
        and name in strength
        and alike(idea, scene) >= SAME_SCENE
        and all(alike(idea, other) < SAME_SCENE for other in kept)
    ]
    return max(same, key=lambda name: strength[name], default=None)


def read(payload: Any, duration: float) -> Watched | None:
    if not isinstance(payload, dict):
        return None
    leaves = payload.get("leaves_at_s")
    return Watched(
        leaves_at=float(leaves)
        if isinstance(leaves, int | float) and leaves < duration - 0.3
        else None,
        because=str(payload.get("because") or "")[:400],
        fix=str(payload.get("fix") or "")[:400],
        price=str(payload.get("price") or ""),
        duration=duration,
    )


SEE_YOURSELF = """

LES IMAGES JOINTES sont ton clip tel qu'il est sorti, deux images par seconde, avec l'instant écrit sur chacune. C'est la première fois que tu le vois : ton plan disait autre chose que ce qui est à l'écran. Regarde-les comme un inconnu qui fait défiler.
- La première image arrête-t-elle le pouce ? Le visage est-il assez près, l'expression lisible ?
- Un visage est-il coupé, caché par un texte, ou la personne n'est-elle pas celle que tu voulais ?
- Où est-ce que rien ne change pendant trop longtemps ? Où est-ce que ça change sans raison ?
- La dernière image reste-t-elle en tête ?
Garde ce qui marche. Change ce qui ne marche pas, puis rends le montage complet, dans le même format."""  # noqa: E501
