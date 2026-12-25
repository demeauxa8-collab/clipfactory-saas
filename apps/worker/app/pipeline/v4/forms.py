"""What a clip can be for the person who watches it.

A form is an experience, not an order of sentences: playing, counting, watching somebody's face,
seeing a belief break. The batch never uses one twice, so two clips of one episode never feel alike.
A model may bring a form of its own; code only checks that it is not the neighbour's.
"""

from __future__ import annotations

import re
import unicodedata

FORMS: dict[str, str] = {
    "test": "celui qui regarde joue : on lui pose une question ou on lui laisse finir une phrase, "
    "un temps d'attente, puis la réponse tombe",
    "scene": "il se passe vraiment quelque chose entre les personnes : une démonstration, un "
    "malaise, un silence, un rire. On laisse vivre et on montre les visages",
    "compte": "une liste où chacun se compte, marquée à l'écran, de plus en plus forte",
    "retournement": "on laisse croire une chose que tout le monde croit, et une phrase la casse",
    "verdict": "la phrase la plus dure d'abord, toute seule. Puis on comprend pourquoi elle est "
    "vraie",
    "histoire": "ce qui arrive à quelqu'un de précis, avec une fin qu'on cache jusqu'au bout",
    "decodeur": "ce qu'il dit, puis ce que ça veut dire vraiment : phrase, traduction, phrase, "
    "traduction",
    "visage": "on entend l'une et on regarde l'autre : tout passe par la tête de celle qui écoute",
    "ping_pong": "question, réponse, question, réponse, sans respirer",
    "aveu": "une seule personne, presque sans coupe, qui dit une chose difficile",
    "a_envoyer": "un message adressé à quelqu'un de précis, que l'on partage à sa place",
}


def form_key(name: object) -> str:
    """ "À envoyer" and "a_envoyer" are the same form."""
    text = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")[:40]


def forms_text() -> str:
    return "\n".join(f"- {name} : {what}." for name, what in FORMS.items())
