"""The hook written on screen: what makes one displayable, and honest.

Code never repairs a hook by cutting its words. It refuses one that does not
fit the frame, shouts, greets, or states a number the clip never says; whether
the rest is faithful is for the editorial check (montage_editor.call_check).
"""

from __future__ import annotations

import re
from typing import Any

from .opening import hook_lines

_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]")
# "10 000", "10.000" and "10,000" are the same number; "2024 300" is two.
_THOUSANDS_RE = re.compile(r"(?<!\d)[1-9]\d{0,2}(?:[\u202f\u00a0 .,]\d{3})+(?!\d)")
_NUMBER_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*((?:[kK]|M|mille|millions?|milliards?|thousand|billions?)\b)?"
)
_SCALE_WORDS = {
    "mille": 1e3, "thousand": 1e3, "million": 1e6, "millions": 1e6,
    "milliard": 1e9, "milliards": 1e9, "billion": 1e9, "billions": 1e9,
}
_SCALE = {"k": 1e3, "K": 1e3, "M": 1e6, **_SCALE_WORDS}
_HUNDREDS = frozenset({"cent", "cents", "hundred"})
_NUMBER_WORDS = {
    "zéro": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6,
    "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13,
    "quatorze": 14, "quinze": 15, "seize": 16, "vingt": 20, "vingts": 20, "trente": 30,
    "quarante": 40, "cinquante": 50, "soixante": 60, "cent": 100, "cents": 100,
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90, "hundred": 100,
}
_LINKING_WORDS = frozenset({"et", "and"})
_FIRST_RE = re.compile(r"\b(?:premi(?:er|ère)s?|first)\b", re.IGNORECASE)
_TOKEN_RE = re.compile(r"\d+|[^\W\d_]+|[^\s\w-]")  # a hyphen never closes a run
# "Partir de zéro", "un client": idioms and articles, not figures.
_NOT_A_FIGURE = frozenset({0.0, 1.0})


def numbers(text: str) -> set[float]:
    """Numbers written in digits, with their thousands, k, M or million."""
    text = _THOUSANDS_RE.sub(lambda match: re.sub(r"\D", "", match.group()), text)
    return {
        round(float(digits.replace(",", ".")) * _SCALE.get(scale, 1), 6)
        for digits, scale in _NUMBER_RE.findall(text)
    }


def _number_runs(text: str) -> list[list[str]]:
    """Consecutive number words. A scale right after digits ("10 mille")
    belongs to those digits, and "pour cent" is a percent sign."""
    runs: list[list[str]] = []
    run: list[str] = []
    previous = ""
    for token in [*_TOKEN_RE.findall(text.casefold()), "."]:
        counts = (token in _NUMBER_WORDS and not (token == "cent" and previous == "pour")) or (
            token in _SCALE_WORDS and not previous.isdigit()
        )
        if counts or (run and token in _LINKING_WORDS):
            run.append(token)
        elif run:
            runs.append(run)
            run = []
        previous = token
    return runs


def _run_value(run: list[str]) -> float:
    """Value of a run of number words: "deux cents", "cent quatre-vingt-dix"."""
    total = current = 0.0
    previous = ""
    for word in run:
        if word in _LINKING_WORDS:
            continue
        if word in _SCALE_WORDS:
            total += max(current, 1) * _SCALE_WORDS[word]
            current = 0
        elif word in _HUNDREDS:
            current = max(current, 1) * 100
        elif previous == "quatre" and word in {"vingt", "vingts"}:
            current += 76  # quatre-vingt(s): 4 already counted
        else:
            current += _NUMBER_WORDS[word]
        previous = word
    return total + current


def spoken_numbers(text: str) -> set[float]:
    """Every number the words can stand for: digits, runs, and each word of a
    run on its own ("deux, trois clients")."""
    runs = _number_runs(text)
    values = numbers(text) | {_run_value(run) for run in runs}
    values |= {float(_NUMBER_WORDS[word]) for run in runs for word in run if word in _NUMBER_WORDS}
    return values | ({1.0} if _FIRST_RE.search(text) else set())


def unspoken_numbers(hook: str, spoken: str) -> set[float]:
    """Numbers the written hook states, in digits or in words, that the clip
    never says."""
    in_words = {_run_value(run) for run in _number_runs(hook)} - _NOT_A_FIGURE
    return (numbers(hook) | in_words) - spoken_numbers(spoken)


_GREETING_RE = re.compile(
    r"(?:salut|bonjour|bonsoir|coucou|hello|hey|bienvenue|welcome|je m.appelle|my name is|"
    r"dans cette vid[ée]o|in this video|aujourd.hui,? (?:je|on))\b",
    re.IGNORECASE,
)


def clean_hook(value: Any, spoken: str) -> str | None:
    """A displayable written hook (at most three lines), or None: never repaired
    by cutting words, never a number the clip does not say."""
    lines = hook_lines(str(value or ""))
    if lines is None:
        return None
    text = "\n".join(lines)
    letters = [char for char in text if char.isalpha()]
    if (
        "…" in text or "..." in text or "#" in text or "@" in text
        or _EMOJI_RE.search(text) or _GREETING_RE.match(" ".join(lines))
        or (len(letters) > 8 and sum(char.isupper() for char in letters) > len(letters) / 2)
        or unspoken_numbers(text, spoken)
    ):
        return None
    return text
