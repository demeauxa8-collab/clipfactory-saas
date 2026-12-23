"""Instruments made from nothing but arithmetic: no sample, no download, no licence to pay.

Two ways to make a sound. A struck thing (a piano, a bell, a clock) is a sum of sines that die:
``modes`` computes hundreds of them at the price of one matrix product. A bowed or a blown thing,
a drum skin that loosens, is drawn sample by sample.

Every sound is a pair of rows, left and right, in 32-bit floats at 48 kHz, and starts on its first
sample: the instant it is placed is the instant it is heard.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

import numpy as np

SR = 48_000
TAU = 2 * np.pi
Sound = np.ndarray
_BLOCK = 512


def semitones(steps: float) -> float:
    return 2.0 ** (steps / 12)


def db(value: float) -> float:
    """A gain, from decibels."""
    return 10.0 ** (value / 20)


# --- filters: complex responses, so that nothing is heard before it happens -------------------


def lowpass(cut: float, q: float = 0.707) -> Callable[[np.ndarray], np.ndarray]:
    return lambda f: 1 / (1 - (f / cut) ** 2 + 1j * f / cut / q)


def highpass(cut: float, q: float = 0.707) -> Callable[[np.ndarray], np.ndarray]:
    return lambda f: -((f / cut) ** 2) / (1 - (f / cut) ** 2 + 1j * f / cut / q)


def bandpass(centre: float, q: float = 1.0) -> Callable[[np.ndarray], np.ndarray]:
    return lambda f: (1j * f / centre / q) / (1 - (f / centre) ** 2 + 1j * f / centre / q)


def bell(centre: float, gain_db: float, q: float = 1.0) -> Callable[[np.ndarray], np.ndarray]:
    """A bump, or a dip, around one frequency."""
    a = 10 ** (gain_db / 40)
    return lambda f: (1 - (f / centre) ** 2 + 1j * f / centre * a / q) / (
        1 - (f / centre) ** 2 + 1j * f / centre / (a * q))


def through(sound: np.ndarray, *filters: Callable[[np.ndarray], np.ndarray],
            tail: float = 0.05) -> np.ndarray:
    """A sound through filters, one after the other. ``tail`` is room for them to ring, seconds."""
    n = sound.shape[-1]
    size = _fast(n + int(tail * SR))
    f = np.fft.rfftfreq(size, 1 / SR)
    shape = np.ones(len(f), complex)
    for each in filters:
        shape = shape * each(f)
    return np.fft.irfft(np.fft.rfft(sound, size) * shape, size)[..., :n].astype(np.float32)


def _fast(n: int) -> int:
    """The next length an FFT likes."""
    best = 2 ** int(np.ceil(np.log2(max(1, n))))
    for odd in (3, 5, 9, 15, 25, 27, 45, 75, 81, 125):
        size = odd * 2 ** int(np.ceil(np.log2(max(1, n / odd))))
        best = min(best, size) if size >= n else best
    return int(best)


# --- the two ways ------------------------------------------------------------------------------


def modes(freq, gain, fall, seconds: float, phase=0.0, rise: float = 0.001) -> np.ndarray:
    """Sines that die, one row: hertz, gains, and the seconds each takes to fall to a third."""
    freq, gain, fall, phase = np.broadcast_arrays(
        *(np.atleast_1d(np.asarray(v, float)) for v in (freq, gain, fall, phase)))
    keep = freq < 0.45 * SR
    turn = (-1 / fall + 1j * TAU * freq)[keep]
    n = int(seconds * SR)
    start = np.arange(0, n, _BLOCK) / SR
    long = np.exp(np.outer(start, turn)) * (gain * np.exp(1j * phase))[keep]
    short = np.exp(np.outer(turn, np.arange(_BLOCK) / SR))
    out = (long.astype(np.complex64) @ short.astype(np.complex64)).imag.ravel()[:n]
    m = min(n, max(2, int(rise * SR)))
    out[:m] *= 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
    return out.astype(np.float32)


def held(freq, levels: np.ndarray, seconds: float, phase=0.0) -> np.ndarray:
    """Steady sines whose levels move: ``levels`` has one row per sine, points evenly spread."""
    freq, phase = np.broadcast_arrays(np.asarray(freq, float), np.asarray(phase, float))
    keep = freq < 0.45 * SR
    freq, phase, levels = freq[keep], phase[keep], np.asarray(levels)[keep]
    n = int(seconds * SR)
    size = 256
    count = int(np.ceil(n / size))
    points = np.linspace(0, levels.shape[1] - 1, count + 1)
    low = np.minimum(points.astype(int), levels.shape[1] - 2)
    share = points - low
    curve = levels[:, low] * (1 - share) + levels[:, low + 1] * share
    turn = np.exp(1j * (TAU * np.outer(freq, np.arange(count) * size / SR) + phase[:, None]))
    ramp = np.arange(size) / size
    short = np.exp(1j * TAU * np.outer(freq, np.arange(size) / SR))
    flat = (curve[:, :-1] * turn).T.astype(np.complex64)
    slope = (np.diff(curve, axis=1) * turn).T.astype(np.complex64)
    out = flat @ short.astype(np.complex64) + slope @ (short * ramp).astype(np.complex64)
    return out.imag.ravel()[:n].astype(np.float32)


def noise(rng: np.random.Generator, seconds: float, *filters) -> np.ndarray:
    """Noise through filters, brought to one."""
    x = rng.standard_normal(int(seconds * SR)).astype(np.float32)
    x = through(x, *filters) if filters else x
    return x / (np.sqrt(np.mean(x * x)) + 1e-9)


def dies(seconds: float, fall: float, power: float = 1.0) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return np.exp(-((t / fall) ** power)).astype(np.float32)


def edges(x: np.ndarray, rise: float = 0.001, close: float = 0.01) -> np.ndarray:
    """No click at either end."""
    a, b = max(1, int(rise * SR)), max(1, int(close * SR))
    x = x.copy()
    n = x.shape[-1]
    a, b = min(a, n), min(b, n)
    x[..., :a] *= 0.5 - 0.5 * np.cos(np.pi * (np.arange(a) + 0.5) / a)
    x[..., n - b:] *= 0.5 + 0.5 * np.cos(np.pi * (np.arange(b) + 0.5) / b)
    return x


def drive(x: np.ndarray, amount: float, lean: float = 0.0) -> np.ndarray:
    """A warm curve. ``lean`` makes it uneven: that adds the octave a small speaker can play."""
    y = np.tanh(amount * x + lean) - np.tanh(lean)
    return (y / np.tanh(amount)).astype(np.float32)


def pan(x: np.ndarray, side: float = 0.0) -> Sound:
    """One row to two, equal power. ``side`` from -1, left, to 1."""
    if x.ndim == 2:
        return x
    angle = (np.clip(side, -1, 1) + 1) * np.pi / 4
    return np.stack([x * np.cos(angle), x * np.sin(angle)]).astype(np.float32) * 2 ** 0.5


def stack(*sounds: np.ndarray) -> np.ndarray:
    """Several sounds that start together."""
    n = max(s.shape[-1] for s in sounds)
    two = any(s.ndim == 2 for s in sounds)
    out = np.zeros((2, n) if two else n, np.float32)
    for s in sounds:
        out[..., :s.shape[-1]] += pan(s) if two and s.ndim == 1 else s
    return out


def _wood(scale: float, seed: int, low: float) -> Callable[[np.ndarray], np.ndarray]:
    """What a wooden box answers to each frequency: a few resonances everybody knows, then a crowd.
    Always the same for one box."""
    rng = np.random.default_rng(seed)
    f = list(np.array([low, 118, 176, 197, 226, 303, 347, 421, 508]) * scale)
    g = [1.0, .5, 1.15, 1.3, .7, .75, .6, .45, .4]
    while f[-1] < 5200:
        f.append(f[-1] * rng.uniform(1.06, 1.14))
        near = np.exp(-.5 * (np.log2(f[-1] / 2100) / .45) ** 2)
        g.append(.33 * rng.uniform(.5, 1.5) * (1 + 1.3 * near))
    centre, gain = np.array(f), np.array(g) * rng.choice([-1, 1], len(f))
    width = centre / rng.uniform(23, 54, len(f))

    def shape(x):
        x = np.maximum(np.asarray(x, float), 1e-3)[..., None]
        w = 1j * x * width
        return 0.06 + (gain * w / (centre * centre - x * x + w)).sum(-1)
    return shape


SOUNDBOARD, CELLO = _wood(2.1, 9, 48.0), _wood(1.0, 7, 97.0)


# --- keys --------------------------------------------------------------------------------------


@lru_cache(maxsize=512)
def piano(freq: float, strength: float, seconds: float = 3.2, felt: float = 1.0) -> Sound:
    """One key of an upright piano: three strings a hair out of tune, partials that are not quite
    in tune either, a quick fall then a long one, a dull knock, and the soundboard that answers.
    Played harder it is brighter and quicker; ``felt`` above 1 is a softer hammer."""
    rng = np.random.default_rng(int(freq * 100))
    k = np.arange(1, 48)
    f = freq * k * np.sqrt(1 + 1e-4 * (freq / 220) ** 1.2 * k * k)
    k, f = k[f < 7500], f[f < 7500]
    bright = 1600 / felt * (.50 + 1.0 * strength) * max(1.0, (freq / 440) ** .5)
    gain = np.abs(np.sin(np.pi * k / 8.3)) / k ** 1.3 * np.exp(-((f / bright) ** 1.15))
    gain = gain / np.sqrt(1 + (110 / f) ** 4)
    fall = 3.2 * (220 / freq) ** .6 / (1 + (f / (420 + .35 * freq)) ** 1.1)
    rise = (.0022 + .009 * (1 - strength)) * felt
    rows = []
    for ear in range(2):              # the same strings, heard from another place
        tones, gains, falls, turns = [], [], [], []
        for n, cents in enumerate((-1.6, .2, 1.8)):
            pitch = f * semitones(cents * rng.uniform(.6, 1.3) / 100)
            board = 0.5 + SOUNDBOARD(pitch * (1 + .004 * ear))
            for share, longer in ((.7, 1.0), (.3, 3.2 + .6 * n)):
                tones.append(pitch)
                gains.append(gain * share * np.abs(board))
                falls.append(fall * longer)
                turns.append(rng.uniform(0, .8, len(k)) + np.angle(board))
        rows.append(modes(*map(np.concatenate, (tones, gains, falls)), seconds,
                          np.concatenate(turns), rise))
    x = np.stack(rows)
    m = int(.30 * SR)                 # the wood of the key, under the note
    thud = modes([83, 121, 176, 247, 331], [1, .9, .6, .45, .25], [.06, .05, .045, .035, .028],
                 .30, rng.uniform(0, TAU, 5), .003)
    brush = noise(rng, .30, highpass(120), lowpass(1400 + 900 * strength)) * dies(.30, .018)
    x[:, :m] += (.055 * thud + .032 * brush) * (freq / 220) ** .4
    return edges((x * strength ** 1.4).astype(np.float32), .0004, .35)


@lru_cache(maxsize=256)
def glass(freq: float, strength: float, seconds: float = 1.6, shine: float = 1.0) -> Sound:
    """A small bell with a clear note: the counter, and the tune of the street style."""
    ratio = np.array([1, 2.0, 2.76, 4.07, 5.40, 8.93])
    gain = np.array([1, .28, .30, .13, .10, .05]) * np.array([1, 1, *(4 * [shine])])
    fall = np.array([.62, .40, .26, .15, .09, .045]) * (520 / freq) ** 0.35
    rows = [modes(freq * ratio * semitones(c / 100), gain * (0.6 + 0.4 * strength * shine) ** (
        ratio - 1), fall, seconds, p) for c, p in ((-1.6, 0.2), (1.6, 0.9))]
    return edges(np.stack(rows) * 0.62 * strength, 0.001, 0.2)


@lru_cache(maxsize=256)
def pluck(freq: float, strength: float, seconds: float = 0.9, open_: float = 1.0,
          fall: float = 0.22) -> Sound:
    """A synthesizer string: a saw whose light closes at once. ``open_`` is how bright it starts."""
    rng = np.random.default_rng(int(freq * 10) + 1)
    count = max(4, min(60, int(9000 / freq)))
    k = np.arange(1, count + 1)
    t = np.linspace(0, seconds, 220)
    light = 260 + (2600 * open_ * (0.45 + 0.75 * strength)) * np.exp(-t / (fall * 0.45))
    curve = np.exp(-t / fall) * 0.85 + 0.15 * np.exp(-t / (fall * 3))
    levels = curve / np.sqrt(1 + (freq * k[:, None] / light) ** 4) / k[:, None] ** 0.92
    rows = []
    for side in (-1, 1):
        low = held(freq * k * semitones(-0.06 * side), levels, seconds, rng.uniform(0, 6, count))
        high = held(freq * k * semitones(0.05 * side), levels, seconds, rng.uniform(0, 6, count))
        rows.append(low + 0.8 * high)
    x = np.stack(rows)
    return edges(x / (np.abs(x).max() + 1e-9) * strength ** 1.1, 0.0016, 0.06)


# --- strings -----------------------------------------------------------------------------------


def _saw(turns: np.ndarray, step: np.ndarray) -> np.ndarray:
    """A string that sticks to the bow and slips once a turn, without the noise of a stair."""
    u = turns % 1.0
    x = 2 * u - 1
    a = u < step
    v = u[a] / step[a]
    x[a] -= 2 * v - v * v - 1
    a = u > 1 - step
    v = (u[a] - 1) / step[a]
    x[a] -= v * v + 2 * v + 1
    return x


def bowed(rng: np.random.Generator, freq: float, level: np.ndarray, players: int = 5, *,
          dark: float = 1500.0, spread: float = 9.0, vibrato: float = 13.0, slide: float = 0.0,
          wide: float = 0.8, late: float = 0.035) -> Sound:
    """A few strings on one note, as long as ``level``, which has one value per sample.

    Nobody plays like anybody else: each one starts when they are ready, reaches for the pitch,
    has a hand that trembles and a bow that breathes. That is what makes strings of a saw.
    ``slide`` is where the note comes from, in semitones."""
    n = len(level)
    t = np.arange(n) / SR
    out = np.zeros((2, n), np.float32)
    points = max(4, int(n / SR * 6) + 2)
    where, all_ = np.linspace(0, n - 1, points), np.arange(n)
    for p in range(players):
        wander = np.interp(all_, where, rng.normal(0, 3.5, points))
        rate = rng.uniform(4.7, 6.1)
        shake = np.sin(TAU * rate * t + rng.uniform(0, 6)) * np.clip((t - 0.2) / 0.5, 0, 1)
        cents = (p - (players - 1) / 2) * spread * 2 / max(1, players - 1) + wander
        cents = cents + vibrato * rng.uniform(.6, 1.2) * shake + 100 * slide * np.exp(-t / 0.05)
        cents -= rng.uniform(5, 25) * np.exp(-t / 0.06) * (slide == 0)
        step = freq * 2.0 ** (cents / 1200) / SR
        x = _saw(np.cumsum(step) + rng.random(), step)
        breath = np.interp(all_, where, rng.uniform(0.62, 1.0, points))
        wait = int(rng.uniform(0, late) * SR) if n > 6 * late * SR else 0
        own = np.concatenate([np.zeros(wait), level[:n - wait]]) if wait else level
        side = 0.0 if players == 1 else wide * (2 * ((p * 2) % players) / (players - 1) - 1)
        out += pan((x * breath * own).astype(np.float32), side)
    air = noise(rng, n / SR + 0.001, bandpass(2600, 0.5))[:n] * 0.06 * level
    out = out / players ** 0.75 + air
    return through(out, lowpass(dark, 0.6), highpass(max(40, freq * 0.6), 0.6),
                   lambda f: 0.35 + 0.95 * np.abs(CELLO(f)))


@lru_cache(maxsize=256)
def spiccato(freq: float, strength: float, seconds: float = 0.42, seed: int = 0,
             dark: float = 2300.0) -> Sound:
    """A short stroke of a few low strings, the bow thrown at them."""
    rng = np.random.default_rng(int(freq * 10) + 977 * seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    level = np.minimum(1, t / 0.011) * (0.75 * np.exp(-t / 0.085) + 0.25 * np.exp(-t / 0.24))
    x = bowed(rng, freq, level.astype(np.float32), 4, dark=dark * (0.6 + 0.6 * strength),
              spread=8, vibrato=0, wide=0.6, slide=0.25, late=0)
    bite = noise(rng, seconds, bandpass(2600, 0.8), highpass(700)) * dies(seconds, 0.012)
    x = x / (np.abs(x).max() + 1e-9) + 0.045 * strength * bite
    return edges(x * strength, 0.002, 0.05)


# --- drums and basses --------------------------------------------------------------------------


@lru_cache(maxsize=64)
def thump(freq: float = 50.0, strength: float = 1.0, fall: float = 0.16, knock: float = 0.5,
          from_: float = 3.6) -> Sound:
    """A large soft drum. ``knock`` is its wood: the part a telephone lets through."""
    seconds = 6 * fall
    t = np.arange(int(seconds * SR)) / SR
    pitch = freq * (1 + (from_ - 1) * np.exp(-t / 0.021) + 0.35 * np.exp(-t / 0.09))
    skin = np.sin(TAU * np.cumsum(pitch) / SR) * np.exp(-((t / fall) ** 1.15))
    skin = drive(skin.astype(np.float32), 1.7, 0.25)
    wood = modes([196, 311, 468, 730], [1, .75, .45, .22], [.030, .024, .017, .010], seconds)
    click = noise(np.random.default_rng(3), seconds, bandpass(2700, 0.7)) * dies(seconds, 0.0028)
    x = skin + knock * (0.42 * wood + 0.10 * click)
    return edges(pan(x / np.abs(x).max() * strength), 0.0004, 0.05)


@lru_cache(maxsize=16)
def kick(strength: float = 1.0) -> Sound:
    """The drum of the street: hard, short, a click on top."""
    seconds = 0.42
    t = np.arange(int(seconds * SR)) / SR
    pitch = 47 + 175 * np.exp(-t / 0.017) + 40 * np.exp(-t / 0.075)
    body = np.sin(TAU * np.cumsum(pitch) / SR + 0.3) * np.exp(-((t / 0.17) ** 1.4))
    body = drive(body.astype(np.float32), 2.6, 0.2)
    click = noise(np.random.default_rng(4), seconds, bandpass(3400, 0.6)) * dies(seconds, 0.0022)
    beater = modes([870, 1480], [1, .6], [.0065, .0045], seconds)
    x = body + 0.085 * click + 0.16 * beater
    return edges(pan(x / np.abs(x).max() * strength), 0.0003, 0.04)


def deep(freq: float, seconds: float, strength: float = 1.0, *, from_: float | None = None,
         glide: float = 0.055, grit: float = 2.4) -> Sound:
    """The long bass of the street, a sine that a drum starts. It may slide from another note, and
    it is bent enough for a telephone to play its octaves."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    start = from_ if from_ else freq * 2.6
    pitch = freq * (start / freq) ** np.exp(-t / (glide if from_ else 0.024))
    x = np.sin(TAU * np.cumsum(pitch) / SR)
    level = (0.80 * np.exp(-t / 0.95) + 0.20) * np.minimum(1, t / 0.003)
    y = drive((x * level).astype(np.float32), grit, 0.42)
    # Its overtones, once more, for the speakers that have nothing under two hundred hertz.
    top = through(drive((x * level).astype(np.float32), 5.0, 0.6), highpass(170), lowpass(1500))
    x = y * 0.86 + top * 0.30
    return edges(pan(x / (np.abs(x).max() + 1e-9) * strength), 0.001, 0.035)


@lru_cache(maxsize=32)
def clap(strength: float = 1.0, seed: int = 0) -> Sound:
    """Several hands, never quite together, in a small room; a snare's skin underneath."""
    rng = np.random.default_rng(40 + seed)
    seconds = 0.42
    n = int(seconds * SR)
    rows = []
    for _ in range(2):
        x = noise(rng, seconds, bandpass(1250, 1.1), highpass(500)) * 0.55
        x += noise(rng, seconds, bandpass(3300, 0.7), highpass(1500)) * 0.35
        level = np.zeros(n, np.float32)
        for at, much in ((0, .75), (.0105, .6), (.0215, .85), (.031, 1.0)):
            i = int((at + rng.uniform(-.001, .001) * (at > 0)) * SR)
            fall = 0.0065 if at < .03 else 0.062
            level[i:] = np.maximum(level[i:], much * np.exp(-np.arange(n - i) / fall / SR))
        rows.append(x * (level + 0.10 * dies(seconds, 0.13)))
    skin = modes([186, 331], [1, .55], [.055, .032], seconds, rise=0.0008)
    x = np.stack(rows) * 0.42 + 0.34 * skin
    return edges(x / np.abs(x).max() * strength, 0.0004, 0.05)


@lru_cache(maxsize=96)
def hat(fall: float = 0.035, strength: float = 1.0, seed: int = 0, tone: float = 1.0) -> Sound:
    """Six square waves that have nothing to do with each other, and only their top: the hi-hat of
    every drum machine since 1980."""
    rng = np.random.default_rng(80 + seed)
    seconds = min(1.4, 0.03 + 6 * fall)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    metal = np.zeros(n, np.float32)
    for f in (205.3, 304.4, 369.6, 522.7, 800.0, 540.0):
        metal += np.sign(np.sin(TAU * f * 1.72 * tone * t + rng.uniform(0, 6)))
    x = through(metal / 6 + 0.55 * noise(rng, seconds), highpass(7200 * tone, 0.8), highpass(5200),
                lowpass(14500))
    curve = np.exp(-t / fall) * 0.8 + 0.2 * np.exp(-t / (fall * 0.25))
    x = x * curve
    return edges(pan(x / (np.abs(x).max() + 1e-9) * strength), 0.0003, 0.01)


@lru_cache(maxsize=32)
def crash(strength: float = 1.0, seconds: float = 2.2, seed: int = 0) -> Sound:
    """A cymbal hit once: a bloom, then a long shine."""
    rng = np.random.default_rng(120 + seed)
    f = np.exp(rng.uniform(np.log(420), np.log(13500), 420))
    rows = []
    for _ in range(2):
        gain = rng.uniform(0.3, 1, 420) * (f / 5200) ** 0.35 / (1 + (f / 9500) ** 4)
        fall = rng.uniform(0.5, 1.3, 420) * 0.62 * (3000 / f) ** 0.30
        rows.append(modes(f, gain, fall, seconds, rng.uniform(0, 6, 420), rise=0.0015))
    x = np.stack(rows)
    t = np.arange(x.shape[1]) / SR
    x = x / np.abs(x).max() + 0.5 * noise(rng, seconds, highpass(4200)) * np.exp(-t / 0.05) * 0.2
    return edges(through(x, highpass(900)) * strength, 0.0008, 0.5)


@lru_cache(maxsize=32)
def tick(which: int = 0, strength: float = 1.0) -> Sound:
    """The escapement of a clock: three tiny blows of metal a few milliseconds apart, in a wooden
    case. ``which``: 0 says tick, 1 says tock."""
    rng = np.random.default_rng(200 + which)
    seconds = 0.12
    tone = (1.0, 0.78)[which]
    x = np.zeros(int(seconds * SR), np.float32)
    for at, much in ((0.0, 1.0), (0.0052 + 0.0016 * which, 0.34), (0.0121, 0.52)):
        metal = modes(np.array([2450, 3380, 4710, 6890, 9400]) * tone * rng.uniform(.99, 1.01, 5),
                      [.8, 1, .62, .42, .22], [.0062, .0048, .0036, .0024, .0015], 0.06,
                      rng.uniform(0, 1.5, 5), rise=0.0002)
        i = int(at * SR)
        x[i:i + len(metal)] += metal * much
    case = modes(np.array([310, 520, 865, 1240]) * tone, [.55, .8, .6, .35],
                 [.019, .015, .010, .007], seconds, rise=0.0004)
    x = x + case * 0.75
    return edges(pan(x / np.abs(x).max() * strength, (-0.12, 0.12)[which]), 0.0002, 0.02)


@lru_cache(maxsize=16)
def shaker(strength: float = 1.0, seed: int = 0, fall: float = 0.028) -> Sound:
    """Sand in a box, moved and stopped."""
    rng = np.random.default_rng(300 + seed)
    seconds = 0.14
    t = np.arange(int(seconds * SR)) / SR
    level = np.minimum(1, t / 0.014) ** 1.5 * np.exp(-np.maximum(0, t - 0.014) / fall)
    x = noise(rng, seconds, bandpass(6800, 0.8), highpass(3800)) * level
    return edges(pan(x / np.abs(x).max() * strength, 0.25), 0.001, 0.02)


# --- blows and swells --------------------------------------------------------------------------


@lru_cache(maxsize=16)
def boom(freq: float = 38.0, strength: float = 1.0, seconds: float = 2.4) -> Sound:
    """Something very heavy, very far down. It falls as it goes."""
    t = np.arange(int(seconds * SR)) / SR
    rng = np.random.default_rng(7)
    pitch = freq * (0.82 + 0.55 * np.exp(-t / 0.30) + 2.4 * np.exp(-t / 0.022))
    low = np.sin(TAU * np.cumsum(pitch) / SR) * (0.75 * np.exp(-t / 0.42) + 0.25 * np.exp(-t / 1.0))
    low = drive(low.astype(np.float32), 2.0, 0.3)
    wood = modes([112, 171, 243, 356, 512], [1, .9, .7, .5, .3], [.10, .08, .06, .045, .03],
                 seconds, rng.uniform(0, 6, 5))
    dust = noise(rng, seconds, bandpass(420, 0.5), lowpass(1800)) * (
        np.exp(-t / 0.05) + 0.12 * np.exp(-t / 0.5))
    x = low + 0.34 * wood + 0.10 * dust
    return edges(pan((x / np.abs(x).max() * strength).astype(np.float32)), 0.0006, 0.4)


def swell(rng: np.random.Generator, seconds: float, strength: float = 1.0,
          low: float = 500.0, high: float = 7000.0) -> Sound:
    """Air drawn in, brighter and brighter, gone at the last sample: the blow comes next."""
    n = int(seconds * SR)
    u = np.arange(n) / n
    bands = np.geomspace(low, high, 6)
    rows = []
    for _ in range(2):
        x = np.zeros(n, np.float32)
        for i, centre in enumerate(bands):
            near = np.clip(1 - np.abs(u * 5.4 - i), 0, 1)
            x += noise(rng, seconds + 0.001, bandpass(centre, 1.1))[:n] * near * 0.8 ** i
        rows.append(x)
    x = np.stack(rows) * u ** 2.6
    return edges(x / (np.abs(x).max() + 1e-9) * strength, 0.02, 0.004)


def backwards(sound: Sound, seconds: float) -> Sound:
    """The last ``seconds`` before a sound, as if time ran the other way."""
    n = min(int(seconds * SR), sound.shape[1])
    x = sound[:, :n][:, ::-1] * np.linspace(0, 1, n) ** 1.4
    return edges(x.astype(np.float32), 0.02, 0.004)


# --- rooms -------------------------------------------------------------------------------------


@lru_cache(maxsize=8)
def _room(low_s: float, high_s: float, pre_s: float, seed: int) -> np.ndarray:
    """Two echoes of one room, whose highs die first."""
    rng = np.random.default_rng(seed)
    n = int(low_s * 1.15 * SR)
    t = np.arange(n) / SR
    rows = []
    for _ in range(2):
        out = np.zeros(n)
        for centre in 90 * 2.0 ** np.arange(0, 8):
            lasts = high_s + (low_s - high_s) / (1 + (centre / 900) ** 1.2)
            out += noise(rng, n / SR + 0.001, bandpass(centre, 0.9))[:n] * np.exp(
                -6.9 * t / lasts) * (centre / 90) ** -0.12
        out *= 1 - np.exp(-t / 0.009)
        early = np.zeros(n)
        for at in np.sort(rng.uniform(0.004, 0.055, 12)):
            early[int(at * SR)] += rng.choice([-1, 1]) * np.exp(-at / 0.03)
        out = out / np.sqrt((out ** 2).sum()) + 0.30 * early / np.sqrt((early ** 2).sum())
        rows.append(np.concatenate([np.zeros(int(pre_s * SR)), out]))
    return np.stack(rows)


def in_room(x: Sound, low_s: float = 2.2, high_s: float = 0.8, pre_s: float = 0.016,
            seed: int = 5) -> Sound:
    """What the room sends back, without the sound itself."""
    echo = _room(low_s, high_s, pre_s, seed)
    n = x.shape[1]
    size = _fast(n + echo.shape[1])
    f = np.fft.rfftfreq(size, 1 / SR)
    side = np.fft.rfft(x, size)
    mixed = np.stack([0.78 * side[0] + 0.35 * side[1], 0.35 * side[0] + 0.78 * side[1]])
    keep = highpass(130, 0.6)(f) * lowpass(6500, 0.6)(f)
    return np.fft.irfft(mixed * np.fft.rfft(echo, size) * keep, size)[:, :n].astype(np.float32)


# --- how loud ----------------------------------------------------------------------------------


def ear(x: np.ndarray) -> np.ndarray:
    """A sound weighted the way an ear weighs it (ITU-R BS.1770)."""
    n = x.shape[-1]
    size = _fast(n)
    z = np.exp(-1j * TAU * np.fft.rfftfreq(size, 1 / SR) / SR)
    shelf = (1.53512485958697 - 2.69169618940638 * z + 1.19839281085285 * z * z) / (
        1 - 1.69065929318241 * z + 0.73248077421585 * z * z)
    low = (1 - 2 * z + z * z) / (1 - 1.99004745483398 * z + 0.99007225036621 * z * z)
    return np.fft.irfft(np.fft.rfft(x, size) * shelf * low, size)[..., :n]


def loudness(x: Sound) -> float:
    """LUFS of a whole sound, its silences left out."""
    n, hop = int(0.4 * SR), int(0.1 * SR)
    power = (ear(x) ** 2).sum(0)
    total = np.concatenate([[0], np.cumsum(power)])
    at = np.arange(0, max(1, x.shape[1] - n + 1), hop)
    blocks = (total[np.minimum(at + n, x.shape[1])] - total[at]) / n
    blocks = blocks[blocks > 10 ** ((-70 + 0.691) / 10)]
    if not len(blocks):
        return -120.0
    blocks = blocks[blocks > blocks.mean() / 10]
    return float(-0.691 + 10 * np.log10(blocks.mean()))
