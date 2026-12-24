"""Words that mean nothing on their own: articles, prepositions, pronouns.

Three places need them: a cut right after one breaks the sentence, a caption or
a written line that ends on one makes the eye wait for the next, and a zoom on
one points at nothing. By language: "car", "on" and "son" are not the same words
in French and in English.
"""

from __future__ import annotations

import re

WEAK_WORDS: dict[str, frozenset[str]] = {
    "fr": frozenset(
        "le la les l un une des du de d à au aux en dans sur pour par avec sans chez vers entre "
        "sous ce cet cette ces mon ma mes ton ta tes son sa ses notre nos votre vos leur leurs "
        "je j tu t il elle on nous vous ils elles m s n ne se me te y qui que qu c dont où quand "
        "si comme et ou mais donc ni car très trop plus".split()
    ),
    "en": frozenset(
        "the a an of to in on at for with from by into my your his her its our their this these "
        "that which who when if as very i you he she it we they is and or but so".split()
    ),
}
ANY_LANGUAGE = WEAK_WORDS["fr"] | WEAK_WORDS["en"]


def bare(word: str) -> str:
    return word.strip(" ,.;:!?…«»\"'\u2019()-").casefold()


def is_weak_word(word: str, language: str | None) -> bool:
    """An elided word carries its noun ("l'argent") and is judged on it. Nothing
    is weak in a language we have no list for."""
    weak = WEAK_WORDS.get((language or "")[:2].casefold(), frozenset())
    text = bare(word)
    return (re.split(r"['\u2019]", text)[-1] or text) in weak


def dangles(line: str) -> bool:
    """A written line that ends on one of them, whatever its language: "la fin
    de l'" waits for its noun as much as "la fin de"."""
    last = line.replace("\u2019", "'").split(" ")[-1].casefold()
    return last.rstrip("'") in ANY_LANGUAGE
