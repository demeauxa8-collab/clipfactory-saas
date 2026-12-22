"""Recover the edit of a Short by aligning its words on the words of its episode.

Both transcripts are automatic captions of (mostly) the same audio, so they agree on long
runs of words but not on every word. Exact runs of four words or more are found first;
the best chain of runs, in clip order, is then chosen. The source order is free: a run
may point later or earlier in the episode, at the price of a jump penalty, which stops
common phrases from inventing cuts. No model is involved and no time is guessed: every
bound is the caption time of a matched word.
"""

from __future__ import annotations

import itertools
import statistics
from collections import defaultdict
from dataclasses import dataclass

from .subtitles import TimedToken, normalize


@dataclass(frozen=True)
class Atom:
    text: str
    start_s: float
    end_s: float


@dataclass(frozen=True)
class Run:
    clip: int
    source: int
    length: int


@dataclass(frozen=True)
class Segment:
    source_start: float
    source_end: float
    clip_start: float
    clip_end: float
    text: str
    words: int
    first_atom: int
    last_atom: int
    repeated: bool = False  # this source range was already used earlier in the clip


@dataclass(frozen=True)
class Boundary:
    kind: str  # "forward", "backward" or "tightened"
    clip_s: float
    skipped_s: float  # source seconds passed over (negative when going back)
    skipped_words: int


@dataclass(frozen=True)
class Alignment:
    clip_words: int
    matched_words: int
    speed: float
    segments: tuple[Segment, ...]
    boundaries: tuple[Boundary, ...]

    @property
    def coverage(self) -> float:
        return self.matched_words / self.clip_words if self.clip_words else 0.0


@dataclass(frozen=True)
class AlignmentRules:
    min_run: int = 4
    # A run reached by a jump must bring more words than this to be worth it.
    jump_penalty: float = 5.0
    skip_penalty: float = 2.0  # forward, within skip_words: an ordinary inside cut
    skip_words: int = 120
    near_penalty: float = 0.5  # a word heard differently in the two transcripts
    near_words: int = 12
    min_isolated_words: int = 6
    merge_gap_s: float = 0.8
    # Captions repeat or drop a word at a join: this much disorder is not a cut.
    slack_words: int = 3
    # Passing over a hesitation is tightening; a jump leaves out more than this.
    jump_words: int = 3
    jump_s: float = 1.5
    max_word_s: float = 0.6


def atoms(tokens: list[TimedToken], max_word_s: float = 0.6) -> list[Atom]:
    """Normalized words with a start and an estimated end (next start, capped)."""
    flat: list[tuple[str, float]] = []
    for token in tokens:
        if token.text.startswith(("[", ">>")):
            continue  # [Musique], speaker marks
        flat += [(a, token.start_s) for a in normalize(token.text)]
    result = []
    for i, (text, start) in enumerate(flat):
        following = next((s for _, s in flat[i + 1 : i + 6] if s > start), start + max_word_s)
        result.append(Atom(text, start, min(following, start + max_word_s)))
    return result


def exact_runs(clip: list[Atom], source: list[Atom], min_run: int) -> list[Run]:
    """Every maximal exact run of at least ``min_run`` words."""
    index: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for j in range(len(source) - min_run + 1):
        index[tuple(a.text for a in source[j : j + min_run])].append(j)
    runs = []
    for i in range(len(clip) - min_run + 1):
        for j in index.get(tuple(a.text for a in clip[i : i + min_run]), ()):
            if i and j and clip[i - 1].text == source[j - 1].text:
                continue  # inside a longer run already found
            n = min_run
            while (
                i + n < len(clip) and j + n < len(source) and clip[i + n].text == source[j + n].text
            ):
                n += 1
            runs.append(Run(i, j, n))
    return runs


def _best_chain(runs: list[Run], rules: AlignmentRules) -> list[Run]:
    runs = sorted(runs, key=lambda r: (r.clip, r.source))
    # best[k] = (score, previous index, words trimmed from the start of run k)
    best: list[tuple[float, int, int]] = []
    for k, run in enumerate(runs):
        choice = (float(run.length), -1, 0)
        for p in range(k):
            left = runs[p]
            trim = max(0, left.clip + left.length - run.clip)
            left_source_end = left.source + left.length
            if run.clip <= left.clip or run.length - trim < 2:
                continue
            lag = (run.source + trim) - left_source_end
            clip_lag = run.clip + trim - (left.clip + left.length)
            if 0 <= lag and abs(lag - clip_lag) <= rules.near_words:
                penalty = rules.near_penalty if lag != clip_lag else 0.0
            elif 0 <= lag <= rules.skip_words:
                penalty = rules.skip_penalty
            else:
                penalty = rules.jump_penalty
            score = best[p][0] + run.length - trim - penalty
            if score > choice[0]:
                choice = (score, p, trim)
        best.append(choice)
    if not best:
        return []
    k = max(range(len(best)), key=lambda x: best[x][0])
    chain = []
    while k >= 0:
        _, previous, trim = best[k]
        run = runs[k]
        chain.append(Run(run.clip + trim, run.source + trim, run.length - trim))
        k = previous
    return chain[::-1]


def later_copy(
    segment: Segment,
    source: list[Atom],
    *,
    min_gap_s: float = 60,
    share: float = 0.6,
    min_words: int = 7,
) -> tuple[float, float] | None:
    """Where else, later in the episode, the same line is spoken.

    Episodes often open with a trailer made of their own best lines. A Short that takes
    its first line there really takes it from the later, original place.
    """
    words = [a.text for a in source[segment.first_atom : segment.last_atom + 1]]
    line = [Atom(w, float(k), k + 1.0) for k, w in enumerate(words)]
    rest = [a for a in source if a.start_s >= segment.source_end + min_gap_s]
    diagonals: dict[int, list[Run]] = defaultdict(list)
    for run in exact_runs(line, rest, min(4, max(3, len(line) - 1))):
        diagonals[(run.source - run.clip) // 4].append(run)
    best: list[Run] = []
    for key, runs in diagonals.items():
        group = runs + diagonals.get(key + 1, [])
        if sum(r.length for r in group) > sum(r.length for r in best):
            best = group
    matched = sum(r.length for r in best)
    if matched < max(min_words, share * len(words)):
        return None
    first = min(r.source for r in best)
    last = max(r.source + r.length - 1 for r in best)
    return rest[first].start_s, rest[last].end_s


def _speed(chain: list[Run], clip: list[Atom], source: list[Atom]) -> float:
    """Source seconds per clip second inside runs (1.1 = the clip is sped up)."""
    ratios = []
    step = 6  # short windows: removed pauses only touch a minority of them
    for run in chain:
        for k in range(run.length - step):
            clip_s = clip[run.clip + k + step].start_s - clip[run.clip + k].start_s
            source_s = source[run.source + k + step].start_s - source[run.source + k].start_s
            if clip_s > 0.5:
                ratios.append(source_s / clip_s)
    if not ratios:
        return 1.0
    value = statistics.median(ratios)
    return value if 0.9 <= value <= 1.6 else 1.0


def _absorb(
    piece: list[tuple[int, int]],
    clip: list[Atom],
    source: list[Atom],
    speed: float,
    limit: int,
    step: int,
) -> list[tuple[int, int]]:
    """Extend a piece over neighbouring words the two transcripts heard differently.

    Words between two pieces belong to the side whose source continues with them. From
    the edge outwards, equal words at the same time lag are taken (within 0.7 s), as long
    as one word in three agrees; ``limit`` is the first clip word owned by the neighbour.
    """
    i0, j0 = piece[-1] if step > 0 else piece[0]
    found: list[tuple[int, int]] = []
    seen = 0
    i = i0 + step
    while i != limit and 0 <= i < len(clip) and seen < 25:
        seen += 1
        target = source[j0].start_s + (clip[i].start_s - clip[i0].start_s) * speed
        for j in range(j0 + step, j0 + step * (seen + 8), step):
            if not 0 <= j < len(source):
                break
            if found and (j - found[-1][1]) * step <= 0:
                continue
            if source[j].text == clip[i].text and abs(source[j].start_s - target) < 0.7:
                found.append((i, j))
                i0, j0 = i, j
                break
        if seen - 3 * len(found) > 2:
            break
        i += step
    return piece + found if step > 0 else found[::-1] + piece


def align(
    clip_tokens: list[TimedToken],
    source_tokens: list[TimedToken],
    rules: AlignmentRules | None = None,
) -> Alignment:
    rules = rules or AlignmentRules()
    clip, source = atoms(clip_tokens, rules.max_word_s), atoms(source_tokens, rules.max_word_s)
    chain = _best_chain(exact_runs(clip, source, rules.min_run), rules)
    speed = _speed(chain, clip, source)

    # Word pairs in clip order; consecutive pairs with the same time lag share a segment.
    pairs = [(r.clip + k, r.source + k) for r in chain for k in range(r.length)]
    pieces: list[list[tuple[int, int]]] = []
    for pair in pairs:
        if pieces:
            i0, j0 = pieces[-1][-1]
            source_step = source[pair[1]].start_s - source[j0].start_s
            clip_step = (clip[pair[0]].start_s - clip[i0].start_s) * speed
            if (
                pair[1] > j0 - rules.slack_words
                and abs(source_step - clip_step) < rules.merge_gap_s
            ):
                pieces[-1].append(pair)
                continue
        pieces.append([pair])
    # A short piece standing alone between two others is a coincidence, not a cut.
    pieces = [p for p in pieces if len(p) >= rules.min_run]
    kept = []
    for n, piece in enumerate(pieces):
        near = any(
            abs(source[piece[0][1]].start_s - source[other[-1][1]].start_s) < 30
            or abs(source[other[0][1]].start_s - source[piece[-1][1]].start_s) < 30
            for other in pieces[max(0, n - 1) : n] + pieces[n + 1 : n + 2]
        )
        if near or len(piece) >= rules.min_isolated_words:
            kept.append(piece)
    # Dropping a piece can reunite its neighbours.
    merged: list[list[tuple[int, int]]] = []
    for piece in kept:
        if merged:
            i0, j0 = merged[-1][-1]
            i1, j1 = piece[0]
            lag = source[j1].start_s - source[j0].start_s
            lag -= (clip[i1].start_s - clip[i0].start_s) * speed
            if j1 > j0 - rules.slack_words and abs(lag) < rules.merge_gap_s:
                merged[-1].extend(piece)
                continue
        merged.append(list(piece))

    for n in range(len(merged)):
        after = merged[n + 1][0][0] if n + 1 < len(merged) else len(clip)
        merged[n] = _absorb(merged[n], clip, source, speed, after, 1)
        before = merged[n - 1][-1][0] if n else -1
        merged[n] = _absorb(merged[n], clip, source, speed, before, -1)

    segments: list[Segment] = []
    for piece in merged:
        (i0, j0), (i1, j1) = piece[0], piece[-1]
        start, end = source[j0].start_s, source[j1].end_s
        overlap = sum(
            max(0.0, min(end, s.source_end) - max(start, s.source_start)) for s in segments
        )
        segments.append(
            Segment(
                source_start=round(start, 2),
                source_end=round(end, 2),
                clip_start=round(clip[i0].start_s, 2),
                clip_end=round(clip[i1].end_s, 2),
                text=" ".join(a.text for a in clip[i0 : i1 + 1]),
                words=len(piece),
                first_atom=j0,
                last_atom=j1,
                repeated=overlap >= 0.6 * (end - start),
            )
        )
    boundaries = []
    for left, right in itertools.pairwise(segments):
        words = right.first_atom - left.last_atom - 1
        gap = right.source_start - left.source_end
        if words < 0 and gap <= -rules.jump_s:
            kind = "backward"
        elif words < rules.jump_words and gap < rules.jump_s:
            kind = "tightened"  # a pause or a hesitation was removed
        elif words <= 0:
            kind = "tightened"  # same words, a long pause was removed
        else:
            kind = "forward"
        boundaries.append(Boundary(kind, right.clip_start, round(gap, 2), words))
    matched = sum(len(p) for p in kept)
    return Alignment(len(clip), matched, round(speed, 3), tuple(segments), tuple(boundaries))
