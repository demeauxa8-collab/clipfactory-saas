"""Three ways to play a clip. Each one is written the way a musician would write it: a tune of a
few notes, a bass, a pulse, and what they do when something happens on the screen."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

import numpy as np

from .desk import CLOCK, PIANO, STREET, Desk, Strip
from .events import Event
from .grid import BAR
from .sheet import LADDER, Bar, Sheet
from .sounds import (
    SR,
    backwards,
    bell,
    boom,
    bowed,
    clap,
    crash,
    deep,
    glass,
    hat,
    highpass,
    kick,
    lowpass,
    piano,
    pluck,
    semitones,
    shaker,
    spiccato,
    swell,
    thump,
    tick,
)

# How hot the clip has to be for the second, then the third layer to come in.
CALM, FULL = 0.30, 0.62
_BLOWS = ("start", "word", "card", "back")
_MINOR = (0, 2, 3, 5, 7, 8, 10)


@dataclass(frozen=True)
class Style:
    name: str
    tempo: tuple[float, float]
    from_voice: float                 # the key, in semitones under the usual pitch of the voice
    strips: Callable[[], dict[str, Strip]]
    play: Callable[[Sheet, Desk], None]
    room: tuple[float, float]
    colour: tuple[float, ...]


# --- what every style does ---------------------------------------------------------------------


def _seen(sheet: Sheet) -> list[tuple[float, int | None, Event]]:
    """When each thing on the screen is seen, its sixteenth, and what it is."""
    found = [(hit.at, hit.index, hit.event) for hit in sheet.grid.hits]
    found += [(event.at / 1000, None, event) for event in sheet.grid.beside]
    return sorted((item for item in found if item[2].kind not in ("end", "stop", "black")
                   and not (item[1] is not None and sheet.silent(item[1]))),
                  key=lambda item: item[0])


def _stair(root: int, steps: int) -> int:
    """So many steps up or down the minor scale from a note of it: never a wrong one."""
    octave, place = divmod(root, 12)
    place = _MINOR.index(place) + steps
    return 12 * (octave + place // 7) + _MINOR[place % 7]


def _shape(seconds: float, rise: float, fall: float,
           curve: Callable[[np.ndarray], np.ndarray] | None = None) -> np.ndarray:
    """How a held note swells and dies, one value per sample."""
    n = max(2, int(seconds * SR))
    t = np.arange(n) / SR
    level = np.clip(np.minimum(t / rise, (n / SR - t) / fall), 0, 1)
    level = 0.5 - 0.5 * np.cos(np.pi * level)
    return (level * (curve(t / (n / SR)) if curve else 1)).astype(np.float32)


def _until(sheet: Sheet, first: int, last: int) -> int:
    """The first silence after a sixteenth, or ``last``."""
    return next((k for k in range(first, last) if sheet.silent(k)), last)


def _chord(sheet: Sheet, desk: Desk, bar: Bar, strip: str, notes: Sequence[float], dark: float,
           gain_db: float = 0.0) -> None:
    """A chord of strings held for one bar. It breathes in, and melts into the next."""
    last = _until(sheet, bar.first, bar.first + bar.length)
    a, b = sheet.at(bar.first), min(sheet.at(last) + .16, sheet.seconds)
    if b - a < .25:
        return
    level = _shape(b - a, .18, .20) * (.55 + .45 * bar.heat)
    for n, freq in enumerate(notes):
        x = bowed(sheet.rng, freq, level, 4, dark=dark * (.7 + .8 * bar.heat))
        desk.play(strip, a, x, gain_db, (-.3, .3, 0)[n % 3])


def _climb(sheet: Sheet, desk: Desk, strip: str, at: float, high: float, step: int) -> None:
    """One more on the counter: one step up a ladder with no wrong note, struck like a bell. It
    rings above the voice, which is saying the number at that very moment."""
    note = 2 * high * semitones(sheet.rung(step))
    desk.play(strip, at, glass(round(note, 2), 1.0, 1.8, 1.4), 3)
    desk.play(strip, at, glass(round(2 * note, 2), .9, 1.2), -7)
    desk.play(strip, at, pluck(round(note / 2, 2), .9, open_=1.6), -5)


def _rises(sheet: Sheet, desk: Desk, strip: str, gain_db: float) -> None:
    """Air drawn in before a silence and before what matters most: the blow is waited for. Over
    somebody who speaks it is only a breath."""
    beat, stops = sheet.grid.beat_s, sheet.grid.stops
    waited = [(sheet.at(stop), 4 * beat, 1.0, gain_db) for stop, _ in stops]
    waited += [(at, 1.5 * beat, .8, gain_db - 4) for at, k, event in _seen(sheet)
               if event.weight >= 3 and at > 1.5 and k is not None
               and all(k != back for _, back in stops)]  # out of a silence, no warning
    for at, seconds, force, gain in waited:
        seconds = min(seconds, at - .3, 2.0)
        if seconds > .3:
            talk = float(sheet.voice.speaks[int((at - .6 * seconds) * 100):int(at * 100)].mean())
            desk.play(strip, at - seconds, swell(sheet.rng, seconds, force, 400, 9000),
                      gain - 12 * talk)


def _tune(sheet: Sheet, bar: Bar, notes: Sequence[tuple[int, int, float]],
          ) -> Iterator[tuple[int, float, float, float]]:
    """A tune, one note at a time: its sixteenth, semitones, force, and when the next one takes
    its place."""
    notes = [n for n in notes if n[0] < bar.length and not sheet.silent(bar.first + n[0])]
    for n, (step, note, force) in enumerate(notes):
        after = notes[n + 1][0] if n + 1 < len(notes) else bar.length
        yield bar.first + step, note, force, sheet.at(bar.first + after)


def _bar_of(sheet: Sheet, k: int | None) -> Bar:
    return next((b for b in reversed(sheet.bars) if k is not None and b.first <= k),
                sheet.bars[0])


LAST_WORDS_S, LAST_WORDS = 1.4, .6


def _words(sheet: Sheet, desk: Desk) -> None:
    """The words that hit are heard before anything else, and the sentence that a silence answers
    is too, although the music is at its hottest."""
    for at, _, event in _seen(sheet):
        desk.blow(at)
        if event.kind in _BLOWS or event.step is not None:
            desk.word(at)
    for stop, _ in sheet.grid.stops:
        desk.word(sheet.at(stop) - LAST_WORDS_S, sheet.at(stop) + .25, LAST_WORDS)


def _runs(sheet: Sheet, k: int) -> float:
    """0, then from 0 to 1 over the last eight sixteenths before a silence: everything runs to
    it."""
    left = min((stop - k for stop, _ in sheet.grid.stops if stop > k), default=BAR)
    return (9 - left) / 8 if left <= 8 and sheet.heat(k) > .5 else 0.0


def _free(sheet: Sheet, k: int) -> bool:
    """A regular beat may be played there: nothing on the screen is about to do it better."""
    return not sheet.silent(k) and (not sheet.busy(k, 1) or sheet.hit(k) is not None)


# --- the clock ---------------------------------------------------------------------------------
# One voice goes down a semitone at a time over a note that does not move: something is wrong and
# nobody says what. The clock never stops, except when the music does.

_LINE = (12, 11, 10, 8)
_STACKS = ((0, 7, 12, 15), (-1, 7, 11, 15), (-2, 7, 10, 15), (-4, 3, 8, 15))
_LEAN = (1.0, .55, .78, .55, .92, .55, .78, .62)
_ASKS = (
    ((0, 7, .90), (6, 8, .70), (8, 7, .75), (12, 3, .75)),
    ((0, 3, .85), (8, -1, .80)),
    ((0, 3, .85), (6, 5, .70), (8, 7, .80), (12, 10, .85)),
    ((0, 12, .90), (8, 7, .80)),
)


def _clock_strips() -> dict[str, Strip]:
    return {
        "clock": Strip(5, room=0.12),
        "tops": Strip(-9, room=0.06),
        "drum": Strip(-2, room=0.05, filters=(highpass(32),)),
        "low": Strip(-4, pumped_db=6, filters=(highpass(34), lowpass(1800))),
        "line": Strip(0, room=0.20, pumped_db=2.5, gives_way_db=1, filters=(highpass(110),)),
        "bed": Strip(-4, room=0.35, pumped_db=4, filters=(highpass(170),)),
        "tune": Strip(-1, room=0.45, echo=0.45, gives_way_db=1.5, filters=(highpass(200),)),
        "blow": Strip(-3, room=0.25),
    }


def _clock(sheet: Sheet, desk: Desk) -> None:
    low = sheet.tonic
    middle, high = 4 * low, 8 * low
    counts = sheet.count(0) is not None

    for bar in sheet.bars:
        down = _LINE[bar.turn % 4]
        root = 0 if counts else (0, -1, -2, -4)[bar.turn % 4]
        light = round(.7 + 1.1 * bar.heat, 1)
        for step in bar.steps:
            k = bar.first + step
            if sheet.silent(k):
                continue
            at, eighth = sheet.at(k), step // 2
            if step % 2 == 0:         # the clock says two words
                desk.play("clock", at, tick(eighth % 2, (.95, .70)[eighth % 2]))
                top = LADDER[3 + min(7, sheet.count(k) or 0)] if counts else down
                note = (root, 7, top, 7, 15, 7, top, 7)[eighth % 8]
                force = round(_LEAN[eighth % 8] * (.72 + .30 * bar.heat), 1)
                freq = middle * semitones(note)
                desk.play("line", at, pluck(round(freq, 2), force, open_=light),
                          side=.25 * (-1) ** eighth)
                if bar.heat > CALM / 2:
                    x = spiccato(round(freq / 2, 2), force, seed=eighth % 3, dark=3600)
                    desk.play("line", at, x, -5 + 5 * bar.heat, -.35)
            elif bar.heat > FULL:     # and four when time runs out
                desk.play("clock", at, tick(1, .40), side=.35)
            if run := _runs(sheet, k):  # the bows run up to the silence
                f = middle * semitones(LADDER[min(len(LADDER) - 1, 3 + int(7 * run))])
                desk.play("line", at, spiccato(round(f, 2), round(.5 + .5 * run, 1), seed=k % 3,
                                               dark=4200), -3 + 5 * run, .3 * (-1) ** step)
                if step % 2 == 0:
                    desk.play("drum", at, thump(round(low, 1), round(.4 + .4 * run, 1), .13, .8))
            if bar.heat > CALM:
                force = (.55, .25, .75, .30)[step % 4] * (.6 + .5 * bar.heat)
                desk.play("tops", at, shaker(round(force, 1), k % 3), side=-.2)
            if bar.heat > FULL and step % 4 == 2:
                desk.play("tops", at, hat(.05, .7, k % 4), -2, .2)
            # A heart: two blows a bar, then four, then one on every beat.
            beats = {0: .95, 2: .55} if bar.heat < CALM else (
                {0: 1, 2: .5, 8: .9, 10: .5} if bar.heat < FULL else
                {0: 1, 4: .75, 8: .95, 12: .75, 14: .45})
            if step in beats and _free(sheet, k):
                desk.play("drum", at, thump(round(low, 1), beats[step], .15, .8))
                desk.drum(at, .8 * beats[step])
        last = _until(sheet, bar.first, bar.first + bar.length)
        if last > bar.first:
            seconds = sheet.lasts(bar.first, last - bar.first)
            for times, gain in ((1, -1.5), (2, -4)):
                f = times * low * semitones(root)
                desk.play("low", sheet.at(bar.first),
                          deep(f, seconds, .8, from_=f, grit=1.8 + 2 * bar.heat), gain)
        # What does not move while the line goes down: the fifth and the third.
        _chord(sheet, desk, bar, "bed", [middle * semitones(7) / 2, middle * semitones(3),
                                         middle * semitones(7)], 2600)
        if bar.heat > CALM / 2 or sheet.alone(bar.first, 6):
            for k, note, force, over in _tune(sheet, bar, _ASKS[bar.turn % 4]):
                f, at = high * semitones(note), sheet.at(k)
                desk.play("tune", at, piano(round(f, 2), round(force, 2), 2.6, .85), 0, .18, over)
                if bar.heat > FULL:
                    desk.play("tune", at, piano(round(2 * f, 2), round(force * .8, 2), 2.2, .9),
                              -3, -.2, over)
    _needle(sheet, desk, high * semitones(13))

    for at, k, event in _seen(sheet):
        bar = _bar_of(sheet, k)
        stack = _STACKS[0 if counts else bar.turn % 4]
        if event.step is not None:
            _climb(sheet, desk, "tune", at, high, event.step)
        if event.kind == "count":
            if k is not None:
                desk.play("drum", at, thump(round(low, 1), 1.0, .17, .8), 1)
        elif event.kind in _BLOWS:
            desk.play("blow", at, boom(round(low * .75, 1), 1.0), 1)
            desk.play("blow", at, crash(.8, 2.0, 1), -9)
            for n, note in enumerate(stack):
                desk.play("tune", at + .003 * n, piano(round(2 * low * semitones(note), 2), .95,
                                                       3.0, .75), 2, (-.3, -.1, .1, .3)[n],
                          sheet.at(bar.first + bar.length))
            desk.play("drum", at, thump(round(low, 1), 1.0, .2, 1.0), 2)
        elif k is not None:           # a cut: the strings throw their bow, all together
            desk.play("drum", at, thump(round(low, 1), 1.0, .19, 1.0), 1.5)
            for note in stack:
                desk.play("line", at, spiccato(round(2 * low * semitones(note), 2), 1.0,
                                               seed=1, dark=4200), -1 + 2 * bar.heat)
        desk.drum(at, 1.0 if k is not None else 0)
    _rises(sheet, desk, "blow", -10)
    _words(sheet, desk)


def _needle(sheet: Sheet, desk: Desk, freq: float) -> None:
    """A high note that rubs, louder and louder, until the music stops."""
    for stop, _ in sheet.grid.stops:
        first = max(0, stop - 2 * BAR, *(b for _, b in sheet.grid.stops if b < stop))
        a, b = sheet.at(first), sheet.at(stop)
        if b - a > 1.5:
            level = _shape(b - a, (b - a) * .98, .01, lambda u: u ** 1.6)
            desk.play("bed", a, bowed(sheet.rng, freq, level, 2, dark=6500, vibrato=5, wide=.4), 2)


# --- the street --------------------------------------------------------------------------------
# Half time: the drum hits where it wants, the hands clap once a bar, the hats never sit still. The
# bass is the drum's own tail, and it slides.

_ROOTS = ((0, 0, -4, -5), (0, -4, 3, -2), (0, -2, -4, -5))
_RIFFS = (
    ((0, 12, 1.0), (3, 15, .85), (6, 14, .80), (8, 12, .90), (11, 7, .75), (14, 8, .75)),
    ((0, 7, .95), (3, 8, .75), (6, 7, .85), (10, 3, .80), (12, 2, .75)),
    ((0, 12, 1.0), (3, 15, .85), (6, 14, .80), (8, 12, .90), (11, 7, .75), (14, 10, .75)),
    ((0, 8, .95), (4, 7, .85), (8, 3, .85), (11, 2, .75), (14, 0, .75)),
)
_LOWS = (                             # sixteenth, steps of the scale from the root, length, from
    ((0, 0, 6, None), (6, 0, 4, None), (10, 0, 6, None)),
    ((0, 0, 7, None), (7, 0, 3, None), (10, 2, 3, 0), (13, -1, 3, 2)),
    ((0, 0, 6, None), (6, 0, 5, None), (11, 0, 5, None)),
    ((0, 0, 5, None), (5, 0, 5, None), (10, 0, 3, None), (13, 3, 3, 0)),
)


def _street_strips() -> dict[str, Strip]:
    return {
        "kick": Strip(0, filters=(highpass(32),)),
        "low": Strip(-2, pumped_db=5, filters=(highpass(30),)),
        "clap": Strip(5, room=0.16),
        "tops": Strip(-1, room=0.04),
        "tune": Strip(-3, room=0.32, echo=0.35, pumped_db=1.5, gives_way_db=1.5,
                      filters=(highpass(220),)),
        "bed": Strip(-5, room=0.35, pumped_db=5, filters=(highpass(160),)),
        "blow": Strip(-1, room=0.2),
    }


def _street(sheet: Sheet, desk: Desk) -> None:
    low, rng = sheet.tonic, sheet.rng
    middle, high = 4 * low, 8 * low
    roots = _ROOTS[int(rng.integers(len(_ROOTS)))]
    lows: list[tuple[float, int, float, float | None]] = []

    def root_at(k: int | None) -> int:
        return roots[_bar_of(sheet, k).turn % 4]

    for bar in sheet.bars:
        root = roots[bar.turn % 4]
        light = round(.8 + .8 * bar.heat, 1)
        for step, stairs, length, slides in _LOWS[bar.turn % 4]:
            k = bar.first + step
            if step < bar.length and not sheet.silent(k) and not sheet.busy(k, 2):
                lows.append((sheet.at(k), k + length, low * semitones(_stair(root, stairs)),
                             None if slides is None else low * semitones(_stair(root, slides))))
        for step in bar.steps:
            k = bar.first + step
            if sheet.silent(k):
                continue
            at = sheet.at(k)
            if step == 8 and _free(sheet, k):
                desk.play("clap", at, clap(1.0, bar.number % 3))
            if step in (7, 13) and bar.heat > FULL and bar.turn % 2:
                desk.play("clap", at, clap(.35, 2), -4, .2)
            if run := _runs(sheet, k):  # the snare runs to the silence
                desk.play("clap", at, clap(round(.35 + .5 * run, 1), step % 3), -4 + 3 * run)
            if step % 2 == 0:
                force = {0: 1, 4: .85, 8: 1, 12: .85}.get(step, .62) * rng.uniform(.92, 1.04)
                desk.play("tops", at, hat(.036, round(force, 1), k % 4), side=.12)
            elif step in (3, 11) and bar.heat > CALM:
                desk.play("tops", at, hat(.024, .5, k % 4), side=-.25)
            if bar.length == BAR and bar.turn % 2 == 1 and step >= 12:
                parts = 3 if bar.turn % 4 == 1 else 2       # the wrist: three where there were two
                for n in range(1, parts):
                    desk.play("tops", sheet.at(k + n / parts),
                              hat(.020, round(.45 + .1 * (step - 12), 1), n), side=.12)
            if step == 14 and bar.turn % 4 == 3:
                desk.play("tops", at, hat(.20, .9), -1, -.1)
        for k, note, force, over in _tune(sheet, bar, _RIFFS[bar.turn % 4]):
            f, at = high * semitones(note), sheet.at(k)
            desk.play("tune", at, glass(round(f, 2), round(force, 2), 1.5, 1.3), 0, .15, over)
            desk.play("tune", at, pluck(round(f, 2), round(force * .9, 1), open_=light), -4, -.2,
                      over)
            if bar.heat > FULL or sheet.alone(k, 3):
                desk.play("tune", at, glass(round(2 * f, 2), .7, 1.0, 1.2), -5, .3, over)
        if bar.heat > CALM:           # a second hand, quick and quiet, between the notes
            riff, third = _RIFFS[bar.turn % 4], 3 if root in (0, -5) else 4
            for step in bar.steps:
                k = bar.first + step
                sung = [note for at, note, _ in riff if at <= step][-1:]
                own = [n for n in ((root, root + third, root + 7)[(step * 2 + at) % 3]
                                   for at in range(3))
                       if all((n - note) % 12 not in (1, 11) for note in sung)]
                if step % 4 != 0 and own and not sheet.silent(k):
                    f = high * semitones(own[0])
                    desk.play("tune", sheet.at(k), pluck(round(f, 2), .5, .5, light, .10), -8,
                              .45 * (-1) ** step)
        third = 15 if root in (0, -5) else 16
        _chord(sheet, desk, bar, "bed", [middle * semitones(root), middle * semitones(root - 5),
                                         middle * semitones(root + third - 12)], 3200)

    for at, k, event in _seen(sheet):
        blow = event.kind in _BLOWS
        if k is not None:
            root = root_at(k)
            lows.append((at, k + 12, low * semitones(root), None))
            for note in (0, 7, 12):   # a stab, and the shine of a cymbal: the clap keeps its beat
                desk.play("tune", at, pluck(round(middle * semitones(root + note), 2), 1.0, .8,
                                            1.8, .16), 1)
            if not blow:
                desk.play("blow", at, crash(.8, 1.2, 1), -9 if event.weight > 2 else -13)
        if event.step is not None:
            _climb(sheet, desk, "tune", at, high, event.step)
        if blow:
            desk.play("blow", at, crash(1.0, 2.6), 0)
            desk.play("blow", at, boom(round(low * .9, 1), .8), 0)
            desk.play("clap", at, clap(1.0, 1))
    # One bass: where a note starts, the one before is over.
    lows.sort(key=lambda note: note[0])
    ends_at = [note[0] for note in lows[1:]] + [sheet.seconds]
    for (at, last, freq, slides), then in zip(lows, ends_at, strict=True):
        first = int(np.searchsorted(sheet.grid.times, at - .001))
        seconds = min(sheet.at(_until(sheet, first, last)), then) - at
        if seconds < .05:
            continue
        if slides is None:
            desk.play("kick", at, kick(1.0))
            desk.drum(at)
        desk.play("low", at, deep(freq, seconds, 1.0, from_=slides))
    _rises(sheet, desk, "blow", -6)
    _words(sheet, desk)


# --- the piano ---------------------------------------------------------------------------------
# A left hand that walks, a tune one could sing, and strings that come in when it is too late.

_CHORDS = (                           # the bass, then three notes, in semitones from the tonic
    ((0, (0, 3, 7)), (-4, (-4, 0, 3)), (3, (-2, 3, 7)), (-2, (-2, 2, 5))),
    ((0, (0, 3, 7)), (-2, (-5, -2, 2)), (-4, (-4, 0, 3)), (-5, (-5, -1, 2))),
)
_SONGS = (
    (((0, 19, 1.0), (6, 15, .80), (8, 17, .90), (12, 15, .82)),
     ((0, 15, .95), (8, 12, .85), (12, 17, .84)),
     ((0, 15, .92), (6, 19, .87), (8, 22, 1.0), (12, 19, .87)),
     ((0, 17, .95), (8, 14, .87), (14, 15, .74))),
    (((0, 19, 1.0), (4, 20, .82), (6, 19, .87), (12, 15, .82)),
     ((0, 17, .95), (8, 14, .87), (12, 10, .82)),
     ((0, 12, .90), (4, 15, .87), (8, 20, 1.0), (12, 19, .87)),
     ((0, 14, .95), (8, 11, .90))),
)


def _piano_strips() -> dict[str, Strip]:
    return {
        "keys": Strip(-1, room=0.26, pumped_db=1.5, gives_way_db=1.5, filters=(
            highpass(45), bell(300, -2.5, .8))),
        "song": Strip(3, room=0.40, echo=0.22, gives_way_db=1, filters=(highpass(150),)),
        "drum": Strip(2, room=0.08, filters=(highpass(32),)),
        "tops": Strip(-3, room=0.10),
        "bed": Strip(-3, room=0.45, pumped_db=2.5, filters=(highpass(100),)),
        "blow": Strip(-3, room=0.30),
    }


def _piano(sheet: Sheet, desk: Desk) -> None:
    low, rng = 2 * sheet.tonic, sheet.rng
    which = int(rng.integers(len(_CHORDS)))
    chords, songs = _CHORDS[which], _SONGS[which]

    for bar in sheet.bars:
        bass, notes = chords[bar.turn % 4]
        soft = .55 + .33 * bar.heat
        third, fifth, over = (2 * low * semitones(n) for n in (notes[1], notes[2],
                                                               notes[0] + 12))
        wave = (0, fifth / 2, third, fifth, over, fifth, 2 * third, over)
        pedal = sheet.at(bar.first + bar.length)
        for step in range(0, bar.length, 2):
            k = bar.first + step
            if sheet.silent(k):
                continue
            at = sheet.at(k) + (0 if sheet.hit(k) else rng.uniform(0, .006))
            force = soft * (1, .74, .82, .74, .94, .74, .82, .74)[step // 2]
            if step == 0:
                f = low * semitones(bass)
                desk.play("keys", at, piano(round(f, 2), round(soft + .15, 2), 4.0, .9), 1, -.25,
                          pedal)
                desk.play("keys", at, piano(round(f / 2, 2), round(soft + .1, 2), 4.0), -2, -.25,
                          pedal)
            else:
                f = wave[step // 2]
                desk.play("keys", at, piano(round(f, 2), round(force, 2), 2.8, .9), -1,
                          float(np.clip(np.log2(f / 300) * .35, -.4, .4)), pedal)
            if step == 8 and bar.heat > CALM:
                desk.play("keys", at, piano(round(low * semitones(bass), 2), round(soft, 2), 3.0),
                          -2, -.2, pedal)
            if run := _runs(sheet, k):  # the right hand climbs, and the drum with it
                f = 4 * low * semitones(notes[step // 2 % 3])
                desk.play("song", at, piano(round(f, 2), round(.6 + .35 * run, 2), 2.0, .85),
                          -5 + 4 * run, .25, pedal)
                desk.play("drum", at, thump(round(sheet.tonic, 1), round(.4 + .4 * run, 1), .13,
                                            .5), -2)
            beats = {0: .8, 8: .6} if bar.heat < CALM else {0: .95, 4: .6, 8: .9, 12: .6}
            if step in beats and _free(sheet, k):
                desk.play("drum", sheet.at(k), thump(round(sheet.tonic, 1), beats[step], .15, .5),
                          -2)
                desk.drum(sheet.at(k), .7 * beats[step])
        if bar.heat > CALM / 2:       # sand that walks
            for step in bar.steps:
                k = bar.first + step
                if not sheet.silent(k) and (step % 2 == 0 or bar.heat > FULL):
                    force = (.9, .3, .6, .3)[step % 4] * (.55 + .45 * bar.heat)
                    desk.play("tops", sheet.at(k), shaker(round(force, 1), k % 3, .034))
        for k, note, force, over in _tune(sheet, bar, songs[bar.turn % 4]):
            f, strong = 2 * low * semitones(note), round(force * (.72 + .26 * bar.heat), 2)
            at = sheet.at(k) + (0 if sheet.hit(k) else rng.uniform(0, .006))
            desk.play("song", at, piano(round(f, 2), strong, 3.0, .85), 0, .2, over)
            if bar.heat > FULL:       # the same tune an octave higher, when it matters
                desk.play("song", at, piano(round(2 * f, 2), round(.75 * strong, 2), 2.6, .9),
                          -2, .3, over)
        if bar.heat > CALM / 2:
            _chord(sheet, desk, bar, "bed", [low * semitones(bass),
                                             2 * low * semitones(notes[2] - 12),
                                             2 * low * semitones(notes[1])], 2800)
        if bar.heat > FULL:
            _chord(sheet, desk, bar, "bed", [4 * low * semitones(notes[2])], 4200, -2)

    for at, k, event in _seen(sheet):
        bar = _bar_of(sheet, k)
        bass, notes = chords[bar.turn % 4]
        pedal = sheet.at(bar.first + bar.length)
        if event.step is not None:
            _climb(sheet, desk, "song", at, 4 * low, event.step)
        if event.kind in _BLOWS:
            desk.play("blow", at, boom(round(sheet.tonic * .8, 1), 1.0), 0)
            for n, f in enumerate([low / 2 * semitones(bass), low * semitones(bass),
                                   *(2 * low * semitones(v) for v in notes),
                                   4 * low * semitones(notes[1])]):
                desk.play("keys", at + .003 * n, piano(round(f, 2), 1.0, 4.0, .75), 3, 0, pedal)
        elif k is not None:           # the hand falls: the chord, whole
            for n, f in enumerate([low * semitones(bass), *(2 * low * semitones(v)
                                                            for v in notes[1:])]):
                desk.play("keys", at + .002 * n, piano(round(f, 2), .88, 3.0, .8), 1, 0, pedal)
            top = 4 * low * semitones(notes[(k // 2) % 3])  # a note that was not ringing yet
            desk.play("song", at, piano(round(top, 2), .85, 2.4, .95), -2, .15, pedal)
            desk.play("tops", at, shaker(1.0, k % 3, .05), 4)
            desk.play("drum", at, thump(round(sheet.tonic, 1), 1.0, .18, .6),
                      1 if event.weight > 2 else -1)
        if k is not None:
            desk.drum(at, .8)
    backs = {b for _, b in sheet.grid.stops}
    for at, k, event in _seen(sheet):
        if event.weight >= 3 and at > 2 and k is not None and k not in backs:
            x = backwards(piano(round(4 * low, 2), .95, 3.0, .8), 1.1)
            desk.play("song", at - x.shape[1] / SR, x, -3)
    _rises(sheet, desk, "blow", -13)
    _words(sheet, desk)


STYLES = {
    "clock": Style("clock", (96, 126), 7, _clock_strips, _clock, (2.6, 0.9), CLOCK),
    "street": Style("street", (126, 154), 0, _street_strips, _street, (1.5, 0.6), STREET),
    "piano": Style("piano", (66, 98), 7, _piano_strips, _piano, (3.0, 1.1), PIANO),
}
