"""How loud the episode is, every 10 ms: where a voice really starts and stops.

The clock of a transcription is off by up to a few tenths of a second, and it glues a pause to the
word that follows ("dans" lasting 1.7 s is 1.3 s of silence, then "dans"). A cut made on that clock
eats a syllable or keeps a breath. The sound does not lie.
"""

from __future__ import annotations

from collections.abc import Sequence

from ...models import TranscriptWord

STEP = 0.01  # seconds between two values
SHORTEST_PAUSE = 0.06  # under this, a hole in the voice is a consonant
SOLID_PAUSE = 0.12  # from this on, the speaker has stopped
EDGE_BEFORE, EDGE_AFTER = (
    0.07,
    0.11,
)  # air kept around a voice: a word needs its attack and its tail
_BYTE = 2  # one byte holds (dB + 100) * 2
_BELOW_VOICE = 28 * _BYTE
_ABOVE_ROOM = 10 * _BYTE


class Loudness:
    def __init__(self, data: bytes) -> None:
        self.data = data
        ordered = sorted(data)
        room = ordered[len(ordered) // 20] if ordered else 0
        voice = ordered[len(ordered) * 19 // 20] if ordered else 0
        self.threshold = max(voice - _BELOW_VOICE, room + _ABOVE_ROOM)

    def _index(self, t: float) -> int:
        return max(0, min(len(self.data), round(t / STEP)))

    def silences(self, start: float, end: float) -> list[tuple[float, float]]:
        """Stretches under the voice, in seconds, longest consonants left out."""
        runs, first = [], None
        a, b = self._index(start), self._index(end)
        for i in range(a, b + 1):
            quiet = i < b and self.data[i] < self.threshold
            if quiet and first is None:
                first = i
            elif not quiet and first is not None:
                if (i - first) * STEP >= SHORTEST_PAUSE - 1e-9:
                    runs.append((first * STEP, i * STEP))
                first = None
        return runs

    def quietest(self, start: float, end: float) -> float:
        a, b = self._index(start), self._index(end)
        if b - a < 3:
            return (start + end) / 2
        return min(range(a + 1, b - 1), key=lambda i: sum(self.data[i - 1 : i + 2])) * STEP

    def level(self, start: float, end: float) -> float:
        """Mean level in dB."""
        part = self.data[self._index(start) : self._index(end)]
        return sum(part) / len(part) / _BYTE - 100 if part else -100.0


class Gaps:
    """The hole between a word and the next one, as heard.

    It runs from the first real silence after the word to the last one before the next word. What
    sounds in between is not a word: a laugh, a breath, a false start the transcription skipped.
    """

    def __init__(self, words: Sequence[TranscriptWord], loud: Loudness) -> None:
        self.words, self.loud = words, loud
        self._known: dict[int, tuple[float, float]] = {}

    def after(self, i: int) -> tuple[float, float]:
        """(start, end) of the hole after word i; two equal times when the voice does not stop."""
        if i not in self._known:
            before = self._measure(i - 1, self.words[i - 1].start) if i > 0 else (0.0, 0.0)
            # a pause glued to the front of this word is over: it cannot be counted twice
            begins = before[1] if before[1] > before[0] else self.words[i].start if i >= 0 else 0.0
            self._known[i] = self._measure(i, begins)
        return self._known[i]

    def noise(self, i: int) -> float:
        """Seconds of sound inside the hole after word i: something is heard that is not a word."""
        start, end = self.after(i)
        return max(0.0, end - start - sum(b - a for a, b in self.loud.silences(start, end)))

    def seconds(self, i: int) -> float:
        start, end = self.after(i)
        return end - start

    def _measure(self, i: int, begins: float) -> tuple[float, float]:
        words = self.words
        if i < 0:
            return max(0.0, words[0].start - 0.3), words[0].start
        if i + 1 >= len(words):
            return words[i].end, words[i].end + 0.5
        a, b = words[i], words[i + 1]
        # half of a word is surely spoken; a stretched word hides its pause on the side it touches
        begins = min(max(a.start, begins), a.end)
        low = begins + min(a.end - begins, spoken_seconds(a.word)) / 2
        high = max(low, b.end - min(b.end - b.start, spoken_seconds(b.word)) / 2)
        runs = self.loud.silences(low, high)
        solid = [r for r in runs if r[1] - r[0] >= SOLID_PAUSE - 1e-9]
        if solid:
            return solid[0][0], solid[-1][1]
        if runs:
            return max(runs, key=lambda r: r[1] - r[0])
        middle = min(max((a.end + b.start) / 2, low), high)
        cut = self.loud.quietest(max(low, middle - 0.08), min(high, middle + 0.08))
        return cut, cut

    def begin(self, i: int) -> float:
        """Where to cut so that word i is heard whole and nothing of the word before."""
        start, end = self.after(i - 1)
        return max(start + (end - start) / 2, end - EDGE_BEFORE)

    def finish(self, i: int, *, stay: float = 0.0) -> float:
        """Where to cut after word i; ``stay`` keeps the real silence of the room, if any."""
        start, end = self.after(i)
        return (
            min(
                start + (end - start) / 2 if stay <= 0 else end - EDGE_BEFORE,
                start + max(EDGE_AFTER, stay),
            )
            if end > start
            else start
        )


def spoken_seconds(word: str) -> float:
    """How long a word normally lasts."""
    return 0.12 + 0.06 * sum(4 if c.isdigit() else c.isalpha() for c in word)
