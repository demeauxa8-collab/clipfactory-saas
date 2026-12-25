"""Whose voice is heard, all along a source, from the lips and the sound.

The lips of somebody alone in the picture tell when they speak. Those moments teach the
sound of every voice, and the voice then answers where no lips can be read: from the back,
from far, or when the camera shows the one who listens. The answer is the best way through
the episode, where a change of speaker has a price: high in the middle of a phrase, low
after a silence.

A moment is never judged by what it taught: the voices of a minute are learnt on the other
minutes. Everything runs in plain Python, a few seconds for an hour. Times are in ms.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from itertools import accumulate, pairwise
from statistics import fmean, median

from .face_map import Face

STEP_MS = 100.0
Turn = tuple[float, float, int]  # from, to (ms), who; -1 for a voice nobody owns
Cue = tuple[float, float, float]  # how much the lips, the mouth and the forehead change

# --- the lips -------------------------------------------------------------------
# How much the opening changes between two pictures, in heights of the face, on average over
# this much time on each side. Measured on two talks: 0.025 for somebody who speaks and
# 0.003 for somebody who listens, more when the face is small.
_AROUND_MS, _GAP_MS, _MOST = 600, 250, 0.1
_SPEAKING, _SILENT = 0.012, 0.004
_LIPS_NOISE = 0.6  # pixels
_CLEAR = 110  # pixels of face from which the lips are read without a doubt
# --- the sound ------------------------------------------------------------------
_SPEECH_FROM, _SPEECH_TO, _SPEECH = 0.02, 0.90, 0.35
_SMOOTH = 7  # steps the shape of a voice is averaged over
_BLOCK_STEPS, _FOLDS = 600, 4  # one minute; a quarter of the minutes is judged at a time
_LEAST_TAUGHT = 60  # steps: under six seconds a voice is not known
_RIDGE = 0.05
_CLIP = 4.0
# --- the turns ------------------------------------------------------------------
# Everything is counted in log-odds. A voice sounds the same for a second or more: ten steps
# are one proof, not ten. Measured: a laugh over somebody's words won their turn when every
# step counted.
_VOICE_WEIGHT, _LIPS_WEIGHT = 0.08, 0.25
_NO_VOICE = -2.5  # somebody whose voice was never learnt
_CHANGE, _CHANGE_PAUSE, _CHANGE_SILENCE, _CHANGE_CUT = 5.0, 3.2, 1.7, 2.6
_SILENCE_STEPS = 3.5
_BRIDGE_MS, _SHORTEST_MS = 1200, 300
_PASSING = 0.02  # somebody seen for a smaller share than this is not one of the two who talk
# What the lips and the voice say over 1.7 seconds, in log-odds, under which the answer is a
# doubt. Measured on two talks checked by eye: six of the seven places where the wrong person was
# named, or where nobody could tell, are under it, with 2 to 5 % of the speech.
_DOUBT, _DOUBT_STEPS, _DOUBT_GAP_MS = 4.0, 8, 500
# How well the voice of somebody who is never seen has to be told from each of the others.
_ANOTHER_VOICE = 0.75
_SURE = 1.5  # how much a voice leads, in log-odds, on a step that may teach
_CUE_LEAST, _CUE_MOST = 40, 3.0  # steps that teach small lips; the most one proof is worth


class Heard:
    """The sound of the source: at every step whether somebody speaks, and how it sounds."""

    def __init__(self, windows: Iterable[tuple[float, Sequence[Sequence[float]]]]) -> None:
        rows_of = [(start, rows) for start, rows in windows if len(rows)]
        levels = sorted(row[0] for _, rows in rows_of for row in rows)
        low, high = (levels[int((len(levels) - 1) * share)] if levels else 0.0
                     for share in (_SPEECH_FROM, _SPEECH_TO))
        least = low + _SPEECH * (high - low)
        self.times: list[float] = []
        self.speech: list[bool] = []
        self.shapes: list[tuple[float, ...]] = []
        self._first: list[tuple[float, int, int]] = []  # start, index, count of each window
        for start, rows in rows_of:
            self._first.append((start, len(self.times), len(rows)))
            columns = [self._smooth([float(row[c]) for row in rows])
                       for c in range(1, len(rows[0]))]
            self.shapes += list(zip(*columns, strict=True)) if columns else [()] * len(rows)
            self.times += [start + (index + 0.5) * STEP_MS for index in range(len(rows))]
            loud = [row[0] >= least for row in rows]
            # A consonant is not a silence: one quiet step between two loud ones is speech.
            self.speech += [
                loud[i] or (0 < i < len(loud) - 1 and loud[i - 1] and loud[i + 1])
                for i in range(len(loud))
            ]

    @staticmethod
    def _smooth(values: list[float]) -> list[float]:
        half = _SMOOTH // 2
        sums = [0.0, *accumulate(values)]
        size = len(values)
        return [
            (sums[min(size, i + half + 1)] - sums[max(0, i - half)])
            / (min(size, i + half + 1) - max(0, i - half))
            for i in range(size)
        ]

    def __len__(self) -> int:
        return len(self.times)

    def step(self, ms: float) -> int | None:
        for start, index, count in self._first:
            if start <= ms < start + count * STEP_MS:
                return index + int((ms - start) // STEP_MS)
        return None


def lips(faces: Sequence[tuple[float, Face]], pixels: float) -> list[tuple[float, float]]:
    """How much the mouth moves around each picture, without the noise of a small face."""
    moves = [
        ((before[0] + after[0]) / 2, min(_MOST, abs(after[1].mouth - before[1].mouth)))
        for before, after in pairwise(faces)
        if before[1].mouth is not None and after[1].mouth is not None
        and after[0] - before[0] <= _GAP_MS
    ]
    times, sums = [ms for ms, _ in moves], [0.0, *accumulate(move for _, move in moves)]
    out = []
    for ms, face in faces:
        first, last = bisect_left(times, ms - _AROUND_MS), bisect_right(times, ms + _AROUND_MS)
        if last - first >= 3:
            noise = _LIPS_NOISE / max(1.0, face.height * pixels)
            # Pictures closer than usual change less: brought back to six a second.
            pace = (times[last - 1] - times[first]) / max(1, last - first - 1)
            scale = min(3.0, max(1.0, (1000 / 6) / max(20.0, pace)) ** 0.5)
            out.append((ms, max(0.0, scale * (sums[last] - sums[first]) / (last - first) - noise)))
    return out


class Mouths:
    """What the lips of every person say at every step: 1 speaks, -1 is silent."""

    def __init__(self, heard: Heard) -> None:
        self._heard = heard
        self.seen: dict[int, dict[int, float]] = defaultdict(dict)  # step -> who -> evidence
        # Of a small face: from where it is seen, and what moved.
        self._small: dict[int, dict[int, tuple[int, Cue]]] = defaultdict(dict)

    def add(
        self, who: int, faces: Sequence[tuple[float, Face]], pixels: float, place: int = 0
    ) -> None:
        """The lips of ``who`` during a shot of the camera ``place``."""
        points = lips(faces, pixels)
        tall = pixels * median(face.height for _, face in faces)
        shown = dict(faces)
        for (ms, moves), (after, _) in zip(
            points, [*points[1:], (points[-1][0] + STEP_MS, 0.0)] if points else [], strict=True
        ):
            step = self._heard.step(ms)
            if step is None:
                continue
            said = _evidence(moves) * min(1.0, tall / _CLEAR)
            stir = shown[ms].stir or (0.0, 0.0)
            cue = (math.log(moves + 0.002), math.log(stir[0] + 0.3), math.log(stir[1] + 0.3))
            # A face looked at six times a second also speaks for the step in between.
            for index in range(step, step + max(1, min(3, round((after - ms) / STEP_MS)))):
                if index < len(self._heard):
                    self.seen[index][who] = said
                    if tall < _CLEAR:
                        self._small[index][who] = (place, cue)

    def proofs(self, sure: Mapping[int, int]) -> dict[int, dict[int, float]]:
        """The same lips in log-odds. A small face smiles, turns and trembles: what it is
        worth is learnt in each camera, on the steps whose voice is ``sure``."""
        rows: dict[tuple[int, int], tuple[list[Cue], list[Cue]]] = defaultdict(lambda: ([], []))
        for step, speaker in sure.items():
            for who, (place, cue) in self._small.get(step, {}).items():
                rows[place, who][who == speaker].append(cue)
        learnt = {key: _tell(*found) for key, found in rows.items()
                  if min(map(len, found)) >= _CUE_LEAST}
        out = {step: {who: said * _CUE_MOST for who, said in row.items()}
               for step, row in self.seen.items()}
        for step, row in self._small.items():
            for who, (place, cue) in row.items():
                if model := learnt.get((place, who)):
                    weight, bias = model
                    value = sum(map(float.__mul__, weight, cue)) + bias
                    out[step][who] = max(-_CUE_MOST, min(_CUE_MOST, value))
        return out

    def alone(self, step: int) -> int | None:
        """Who clearly speaks here, when everybody else in the picture is clearly silent."""
        row = self.seen.get(step)
        if not row or not self._heard.speech[step]:
            return None
        speaking = [who for who, said in row.items() if said >= 0.99]
        if len(speaking) != 1 or any(
            said > -0.5 for who, said in row.items() if who != speaking[0]
        ):
            return None
        return speaking[0]

    def silent(self, step: int) -> list[int]:
        """Who is in the picture, all of them clearly silent, while somebody speaks."""
        row = self.seen.get(step)
        if not row or not self._heard.speech[step] or max(row.values()) > -0.99:
            return []
        return list(row)


def _tell(silent: Sequence[Cue], speaking: Sequence[Cue]) -> tuple[list[float], float]:
    """The straight line between two clouds: positive for the second one, in log-odds."""
    size = len(silent[0])
    middles = [[fmean(cue[i] for cue in cloud) for i in range(size)]
               for cloud in (silent, speaking)]
    spread = [[
        sum(fmean((cue[i] - middle[i]) * (cue[j] - middle[j]) for cue in cloud)
            for cloud, middle in zip((silent, speaking), middles, strict=True)) / 2
        for j in range(size)] for i in range(size)]
    for i in range(size):
        spread[i][i] += 0.02
    weight = _solve(spread, [[b - a for a, b in zip(*middles, strict=True)]])[0]
    return weight, -sum(w * (a + b) / 2 for w, a, b in zip(weight, *middles, strict=True))


def _evidence(moves: float) -> float:
    if moves >= _SPEAKING:
        return 1.0
    if moves <= _SILENT:
        return -1.0
    return 2 * math.log(moves / _SILENT) / math.log(_SPEAKING / _SILENT) - 1


# --- the voices -----------------------------------------------------------------


class _Taught:
    """The sums that a Gaussian needs."""

    def __init__(self, size: int) -> None:
        self.count = 0
        self.sums = [0.0] * size
        self.squares = [[0.0] * size for _ in range(size)]

    def add(self, shape: Sequence[float]) -> None:
        self.count += 1
        for i, value in enumerate(shape):
            self.sums[i] += value
            row = self.squares[i]
            for j in range(i + 1):
                row[j] += value * shape[j]

    def without(self, other: _Taught | None) -> _Taught:
        if other is None:
            return self
        left = _Taught(len(self.sums))
        left.count = self.count - other.count
        left.sums = [a - b for a, b in zip(self.sums, other.sums, strict=True)]
        left.squares = [[a - b for a, b in zip(row, more, strict=True)]
                        for row, more in zip(self.squares, other.squares, strict=True)]
        return left


def _solve(matrix: list[list[float]], rights: list[list[float]]) -> list[list[float]]:
    """Cholesky: the matrix is symmetric and its diagonal was raised."""
    size = len(matrix)
    low = [[0.0] * size for _ in range(size)]
    for i in range(size):
        for j in range(i + 1):
            rest = matrix[i][j] - sum(low[i][k] * low[j][k] for k in range(j))
            low[i][j] = math.sqrt(max(rest, 1e-9)) if i == j else rest / low[j][j]
    out = []
    for right in rights:
        half: list[float] = []
        for i in range(size):
            half.append((right[i] - sum(low[i][k] * half[k] for k in range(i))) / low[i][i])
        found = [0.0] * size
        for i in reversed(range(size)):
            found[i] = (half[i] - sum(low[k][i] * found[k] for k in range(i + 1, size))) / low[i][i]
        out.append(found)
    return out


def _fold(step: int) -> int:
    return (step // _BLOCK_STEPS) % _FOLDS


class Voices:
    """The voices of some people (or of some seats), each learnt on its own steps."""

    def __init__(self, heard: Heard, taught: Mapping[int, Sequence[int]]) -> None:
        self._heard = heard
        size = len(heard.shapes[0]) if len(heard) else 0
        self.folds = _FOLDS if len(heard) >= 2 * _FOLDS * _BLOCK_STEPS else 1
        self.known = [who for who, steps in taught.items() if len(steps) >= _LEAST_TAUGHT]
        self._models: list[dict[int, tuple[list[float], float]]] = []
        parts = {
            who: [_Taught(size) for _ in range(self.folds)] for who in self.known
        }
        for who in self.known:
            for step in taught[who]:
                parts[who][_fold(step) % self.folds].add(heard.shapes[step])
        whole = {who: self._sum(parts[who], size) for who in self.known}
        for fold in range(self.folds):
            left = {
                who: whole[who].without(parts[who][fold]) if self.folds > 1 else whole[who]
                for who in self.known
            }
            # Somebody who spoke in these minutes only is known by them.
            left = {who: t if t.count >= _LEAST_TAUGHT else whole[who] for who, t in left.items()}
            self._models.append(self._learn(left, size) if size else {})

    @staticmethod
    def _sum(parts: Sequence[_Taught], size: int) -> _Taught:
        total = _Taught(size)
        for part in parts:
            total.count += part.count
            total.sums = [a + b for a, b in zip(total.sums, part.sums, strict=True)]
            total.squares = [[a + b for a, b in zip(row, more, strict=True)]
                             for row, more in zip(total.squares, part.squares, strict=True)]
        return total

    @staticmethod
    def _learn(taught: Mapping[int, _Taught], size: int) -> dict[int, tuple[list[float], float]]:
        if not taught:
            return {}
        means = {who: [value / t.count for value in t.sums] for who, t in taught.items()}
        # Every voice counts the same in the common spread, however long it was heard: the
        # rare one is told as well as the other.
        spread = [[0.0] * size for _ in range(size)]
        for who, t in taught.items():
            for i in range(size):
                for j in range(i + 1):
                    spread[i][j] += (
                        t.squares[i][j] / t.count - means[who][i] * means[who][j]) / len(taught)
        for i in range(size):
            for j in range(i):
                spread[j][i] = spread[i][j]
        ridge = _RIDGE * sum(spread[i][i] for i in range(size)) / size + 1e-6
        for i in range(size):
            spread[i][i] += ridge
        weights = _solve(spread, list(means.values()))
        return {
            who: (weight, -0.5 * sum(map(float.__mul__, weight, mean)))
            for (who, mean), weight in zip(means.items(), weights, strict=True)
        }

    def says(self, step: int) -> dict[int, float]:
        """How much this step sounds like each of them, against the average of all."""
        shape = self._heard.shapes[step]
        found = {
            who: sum(map(float.__mul__, weight, shape)) + bias
            for who, (weight, bias) in self._models[_fold(step) % self.folds].items()
        }
        middle = fmean(found.values()) if found else 0.0
        return {who: max(-_CLIP, min(_CLIP, value - middle)) for who, value in found.items()}


def told_apart(heard: Heard, one: Sequence[int], other: Sequence[int]) -> float | None:
    """How often a model tells two series of steps apart on minutes it was not taught:
    0.5 for the same voice, near 1 for two. None when too little was heard."""
    if min(len(one), len(other)) < 2 * _LEAST_TAUGHT:
        return None
    if min(len({_fold(s) for s in steps}) for steps in (one, other)) < 2:
        return None
    most = 1500  # steps: two minutes and a half of a voice are plenty
    one, other = (list(steps)[::max(1, len(steps) // most)] for steps in (one, other))
    voices = Voices(heard, {0: one, 1: other})
    right = []
    for who, steps in ((0, one), (1, other)):
        said = [voices.says(step) for step in steps]
        right.append(fmean(row[who] > row[1 - who] for row in said))
    return fmean(right)


# --- the turns ------------------------------------------------------------------


def _changes(heard: Heard, cuts: Iterable[float]) -> list[float]:
    """What it costs to turn to somebody else at each step."""
    size = len(heard)
    costs = [_CHANGE] * size
    index = 0
    while index < size:
        if heard.speech[index]:
            index += 1
            continue
        first = index
        while index < size and not heard.speech[index]:
            index += 1
        cost = _CHANGE_SILENCE if index - first >= _SILENCE_STEPS else _CHANGE_PAUSE
        for step in range(first, min(size, index + 1)):
            costs[step] = cost
    for cut in cuts:
        step = heard.step(cut)
        if step is not None:
            for near in range(max(0, step - 2), min(size, step + 3)):
                costs[near] = min(costs[near], _CHANGE_CUT)
    return costs


def _path(rows: Sequence[Sequence[float]], costs: Sequence[float]) -> list[int]:
    if not rows:
        return []
    best, origins = list(rows[0]), []
    for row, cost in zip(rows[1:], costs[1:], strict=True):
        top = max(range(len(best)), key=best.__getitem__)
        reached = best[top] - cost
        origins.append([who if value >= reached else top for who, value in enumerate(best)])
        best = [max(value, reached) + more for value, more in zip(best, row, strict=True)]
    path = [max(range(len(best)), key=best.__getitem__)]
    for origin in reversed(origins):
        path.append(origin[path[-1]])
    return path[::-1]


def who_speaks(
    heard: Heard, mouths: Mouths, people: int, cuts: Sequence[float] = ()
) -> tuple[list[Turn], list[tuple[float, float]]]:
    """The turns of ``people`` persons, numbered from 0; -1 for a voice of nobody seen. Then
    the moments of these turns when neither the lips nor the voice were clear."""
    if not len(heard) or not people:
        return [], []
    nobody = people  # one more: somebody who is never in the picture
    shown = Counter(who for row in mouths.seen.values() for who in row)
    talk = [who for who, steps in shown.items() if steps >= _PASSING * max(shown.values())]
    taught: dict[int, list[int]] = defaultdict(list)
    for step in list(mouths.seen):
        if (who := mouths.alone(step)) is not None:
            taught[who].append(step)
        elif quiet := mouths.silent(step):
            if len(talk) == 2 and len(quiet) == 1 and quiet[0] in talk:
                taught[talk[1 - talk.index(quiet[0])]].append(step)
            elif set(talk) <= set(quiet):
                taught[nobody].append(step)
    if nobody in taught:
        # Lips that were not well seen look silent too: it has to be a voice none of them has.
        others = [told_apart(heard, taught[nobody], taught[who]) or 0.0
                  for who in range(people) if taught[who]]
        if min(others, default=0.0) < _ANOTHER_VOICE:
            del taught[nobody]
    states = [*range(people), *([nobody] if nobody in taught else [])]
    costs = _changes(heard, cuts)
    path: list[int] = []
    rows: list[list[float]] = []
    for _ in range(2):
        voices = Voices(heard, taught)
        said = [voices.says(step) if heard.speech[step] and len(voices.known) > 1 else {}
                for step in range(len(heard))]
        proofs = mouths.proofs({
            step: max(row, key=row.__getitem__) for step, row in enumerate(said)
            if row and _lead(row.values()) >= _SURE
        })
        rows = []
        for step in range(len(heard)):
            if not heard.speech[step]:
                rows.append([0.0] * len(states))
                continue
            voice, seen = said[step], proofs.get(step, {})
            unknown = _NO_VOICE if voice else 0.0
            row = [_VOICE_WEIGHT * unknown] * len(states)
            for who in voice.keys() | seen.keys():  # a film has hundreds of faces, two in a shot
                row[who] = (_VOICE_WEIGHT * voice.get(who, unknown)
                            + _LIPS_WEIGHT / _CUE_MOST * seen.get(who, 0.0))
            rows.append(row)
        path = _path(rows, costs)
        # The second round is taught by all that the first one is sure of.
        again: dict[int, list[int]] = defaultdict(list)
        for step, row in enumerate(said):
            who = states[path[step]]
            if heard.speech[step] and mouths.seen.get(step, {}).get(who, 0.0) > -0.5 and (
                row and max(row, key=row.__getitem__) == who and _lead(row.values()) >= _SURE
            ):
                again[who].append(step)
        if any(len(again[who]) < _LEAST_TAUGHT for who in taught
               if len(taught[who]) >= _LEAST_TAUGHT):
            break
        taught = again
    if people > 1 and not any(map(any, rows)):
        # No lips could be read: no voice has a face, and the first of them is not the speaker.
        return _turns(heard, [-1] * len(path)), _doubts(heard, rows, path)
    turns = _turns(heard, [states[who] if states[who] != nobody else -1 for who in path])
    return turns, _doubts(heard, rows, path)


def _lead(values: Iterable[float]) -> float:
    """How far the best of them is ahead of the next one."""
    first, second = sorted(values, reverse=True)[:2]
    return first - second


def _doubts(
    heard: Heard, rows: Sequence[Sequence[float]], path: Sequence[int]
) -> list[tuple[float, float]]:
    """When the one who was chosen is hardly ahead of the others."""
    if not rows or len(rows[0]) < 2:
        return []
    sums = [0.0, *accumulate(
        row[who] - max(value for other, value in enumerate(row) if other != who)
        for row, who in zip(rows, path, strict=True))]
    out: list[list[float]] = []
    for step, ms in enumerate(heard.times):
        first, last = max(0, step - _DOUBT_STEPS), min(len(rows), step + _DOUBT_STEPS + 1)
        if not heard.speech[step] or sums[last] - sums[first] >= _DOUBT:
            continue
        if out and ms - STEP_MS / 2 - out[-1][1] <= _DOUBT_GAP_MS:
            out[-1][1] = ms + STEP_MS / 2
        else:
            out.append([ms - STEP_MS / 2, ms + STEP_MS / 2])
    return [(start, end) for start, end in out if end - start >= _SHORTEST_MS]


def _turns(heard: Heard, path: Sequence[int]) -> list[Turn]:
    turns: list[list[float]] = []
    for step, who in enumerate(path):
        if not heard.speech[step]:
            continue
        start = heard.times[step] - STEP_MS / 2
        if turns and turns[-1][2] == who and start - turns[-1][1] <= _BRIDGE_MS:
            turns[-1][1] = start + STEP_MS
        else:
            turns.append([start, start + STEP_MS, who])
    return [(a, b, int(who)) for a, b, who in turns if b - a >= _SHORTEST_MS]


def owners(
    turns: Sequence[tuple[float, float, str]], heard: Heard, mouths: Mouths, people: int
) -> dict[str, int]:
    """Whose voice each label of a diarization is, by the lips; -1 when nobody's."""
    score: dict[str, list[float]] = {label: [0.0] * people for _, _, label in turns}
    for start, end, label in turns:
        step = heard.step(start)
        while step is not None and step < len(heard) and heard.times[step] < end:
            for who, said in mouths.seen.get(step, {}).items():
                if heard.speech[step]:
                    score[label][who] += said
            step += 1
    out: dict[str, int] = {}
    options = sorted(((value, label, who) for label, row in score.items()
                      for who, value in enumerate(row)), reverse=True)
    for value, label, who in options:
        if value > 0 and label not in out and who not in out.values():
            out[label] = who
    left = [label for label in score if label not in out]
    free = [who for who in range(people) if who not in out.values()]
    if len(left) == 1 and len(free) == 1:
        out[left[0]] = free[0]  # the only one left, whose lips were never seen
    return {label: out.get(label, -1) for label in score}
