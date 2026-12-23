"""The mixing desk: one strip per family of instruments, a room, a hand on the faders, the voice
in front."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise

import numpy as np

from .listen import EDGES, FRAME, HOP, STEP, Voice, halves, pictures, played
from .sounds import SR, Sound, bell, db, ear, edges, highpass, in_room, lowpass, pan, through

# How far the music is under the voice, as an ear weighs both. Its quiet moments then end up 12 to
# 17 dB under the loud ones of the voice, where eight clips of an agency measured 11 to 18.
UNDER_VOICE_DB = 8.5
# While a word is said, how far the music keeps under it in each half octave where the word is,
# and the most it may give up for that.
CLEAR_DB, MOST_CUT_DB = 11.0, 12.0
# The hotter the story, the louder the music, and the further it steps aside: what it gains, it
# gains between the words.
HOT_CLEAR_DB = 3.0
# How much louder the music is when the clip gets to its hardest sentence than when it starts.
CLIMB_DB = 5.0
_BLOCK = SR // 20
_LETS_GO = int(0.13 * SR)

# How loud each octave of a finished music is, in dB next to the whole as an ear weighs it: from
# 30, 60, 125, 250, 500 Hz, 1, 2, 4 and 8 kHz up. Read on the passages without a voice of eight
# clips that worked, then leaned for the styles that have no loud drums.
OCTAVES = (30, 60, 120, 250, 500, 1000, 2000, 4000, 8000, 14000)
STREET = (-5.0, -6.5, -9.0, -9.5, -8.5, -9.8, -12.5, -16.5, -22.5)
CLOCK = (-7.5, -6.5, -8.5, -8.8, -8.2, -10.5, -14.0, -17.5, -24.0)
PIANO = (-11.0, -7.0, -8.0, -7.8, -8.0, -10.5, -14.5, -20.0, -26.5)
_MOST_TINT_DB = 7.0


@dataclass
class Strip:
    """One family: its fader, what it sends to the room, how it gives way to the drum."""

    gain_db: float = 0.0
    room: float = 0.0
    echo: float = 0.0                 # thrown from one side to the other, in time
    pumped_db: float = 0.0            # how far the drum pushes it down
    gives_way_db: float = 0.0         # how far a voice does
    filters: tuple = ()
    sound: Sound | None = field(default=None, repr=False)


class Desk:
    def __init__(self, frames: int, strips: dict[str, Strip], *, echo_s: float = 0.375,
                 room: tuple[float, float] = (2.0, 0.8),
                 colour: tuple[float, ...] = STREET) -> None:
        self.frames, self.strips, self.room = frames, strips, room
        self.echo_s, self.colour = echo_s, colour
        self.drums: list[tuple[float, float]] = []
        self.words: list[tuple[float, float, float]] = []
        self.blows: list[float] = []
        for strip in strips.values():
            strip.sound = np.zeros((2, frames), np.float32)

    def play(self, strip: str, at: float, sound: Sound, gain_db: float = 0.0,
             side: float = 0.0, until: float | None = None) -> None:
        """Lays a sound at an instant, in seconds. What goes past the end is lost. ``until`` is
        when the hand lets it go: a chord does not ring into the next one."""
        out, x = self.strips[strip].sound, pan(sound, side)
        start = round(at * SR)
        if until is not None and (long := int((until - at) * SR) + _LETS_GO) < x.shape[1]:
            x = edges(x[:, :max(long, _LETS_GO)], 1 / SR, _LETS_GO / SR)
        if start < 0:
            x, start = x[:, -start:], 0
        n = min(x.shape[1], self.frames - start)
        if n > 0:
            out[:, start:start + n] += x[:, :n] * db(gain_db)

    def drum(self, at: float, strength: float = 1.0) -> None:
        """Says a drum is hit there: what is under it steps back for a moment."""
        self.drums.append((at, strength))

    def word(self, at: float, until: float | None = None, dear: float = 1.0) -> None:
        """Says that what is said there is what the clip exists for. The music may come back on
        that word with all its weight, and still not one letter is covered."""
        self.words.append((at, at + 0.75 if until is None else until, dear))

    def blow(self, at: float) -> None:
        """Says that something lands there with the picture: its first thirtieth of a second goes
        through whole, even over a voice. An ear needs no more to know when it was hit."""
        self.blows.append(at)

    # --- the mix -------------------------------------------------------------------------------

    def _pump(self) -> np.ndarray:
        """0 to 1 for every sample: how much the last drum pushes."""
        out = np.zeros(self.frames, np.float32)
        t = np.arange(int(0.34 * SR)) / SR
        shape = (np.minimum(1, t / 0.004) * np.exp(-(t / 0.13) ** 1.6)).astype(np.float32)
        for at, strength in self.drums:
            i = round(at * SR)
            n = min(len(shape), self.frames - i)
            if n > 0:
                out[i:i + n] = np.maximum(out[i:i + n], shape[:n] * strength)
        return out

    def mix(self, voice: Voice, stops: list[tuple[float, float]], heat: np.ndarray,
            under_db: float = UNDER_VOICE_DB) -> tuple[Sound, dict[str, float]]:
        """Everything together, as loud as it should be next to this voice. ``heat`` says how far
        the story has got, one value for each hundredth of a second."""
        pump, talks = self._pump(), self._talks(voice)
        dry, wet = (np.zeros((2, self.frames), np.float32) for _ in range(2))
        for strip in self.strips.values():
            x = strip.sound
            if strip.filters:
                x = through(x, *strip.filters)
            level = db(strip.gain_db) * np.ones(self.frames, np.float32)
            if strip.pumped_db:
                level *= 10 ** (-strip.pumped_db * pump / 20)
            if strip.gives_way_db:
                level *= 10 ** (-strip.gives_way_db * talks / 20)
            x = x * level
            if strip.echo:
                x = x + self._echoes(x) * strip.echo
            dry += x
            if strip.room:
                wet += x * strip.room
        gate = self._gate(stops) * self._hand(heat)
        x = _glued(_coloured(dry + in_room(wet, *self.room), self.colour)) * gate
        gain, _ = self._level(x, voice, stops, under_db)
        x = self._clears(x, voice, gain, heat) * self._gate(stops)
        gain, facts = self._level(x, voice, stops, under_db)
        x = (x * gain).astype(np.float32)
        return edges(x, 0.0004, 0.022), facts

    def _hand(self, heat: np.ndarray) -> np.ndarray:
        """The hand on the main fader: it goes up with the story. The first blow keeps all its
        weight, it is what stops a thumb."""
        now = np.arange(len(heat)) * HOP / SR
        down = CLIMB_DB * (1 - heat) * np.clip((now - 0.25) / 0.8, 0, 1)
        return np.interp(np.arange(self.frames), now * SR, 10 ** (-down / 20)).astype(np.float32)

    def _echoes(self, x: Sound) -> Sound:
        """The same thing again, three sixteenths later, darker each time, left then right."""
        out, step = np.zeros_like(x), int(self.echo_s * SR)
        part, gain = through(x.mean(0), highpass(260), lowpass(3800)), 1.0
        for n in range(1, 5):
            if n * step >= x.shape[1]:
                break
            gain *= 0.55
            out[n % 2, n * step:] += part[:-n * step] * gain * 1.3
            out[1 - n % 2, n * step:] += part[:-n * step] * gain * 0.35
        return out

    def _talks(self, voice: Voice) -> np.ndarray:
        """0 to 1 for every sample: somebody speaks. Down in 60 ms, a little before the word, and
        back in 300."""
        ahead = 5
        on = np.concatenate([voice.speaks[ahead:], np.zeros(ahead)]) + voice.speaks
        level, out = 0.0, np.zeros(len(on))
        for n, value in enumerate(on > 0):
            level += (1 - level) * 0.28 if value else -level * 0.055
            out[n] = level
        return np.interp(np.arange(self.frames), np.arange(len(out)) * HOP, out).astype(np.float32)

    def _clears(self, x: Sound, voice: Voice, gain: float, heat: np.ndarray) -> Sound:
        """Steps aside for the voice, in the half octaves where it is, while it is there, and
        nowhere else: the music stays whole, and every consonant goes through."""
        sides = [pictures(row) for row in x]
        said = voice.bands[:len(sides[0])]
        plays = sum(halves(side) for side in sides)[:len(said)] / 2 * gain ** 2
        said, plays = (10 * np.log10(_steady(v, 3) + 1e-14) for v in (said, plays))
        there = np.clip((said - np.percentile(said, 90, axis=0) + 30) / 8, 0, 1)
        now = np.arange(len(said)) * STEP / SR
        dear = np.zeros(len(said))
        for at, until, much in self.words:
            dear = np.maximum(dear, much * np.clip((now - at + 0.10) / 0.05, 0, 1) * np.clip(
                (until - now) / 0.25, 0, 1))
        more = HOT_CLEAR_DB * np.interp(now, np.arange(len(heat)) * HOP / SR, heat)
        cut = there * np.clip(CLEAR_DB + (more + 5 * dear)[:, None] - (said - plays), 0,
                              MOST_CUT_DB + (more + 9 * dear)[:, None])
        for n in range(len(cut) - 2, -1, -1):          # down in 50 ms, before the word
            cut[n] = np.maximum(cut[n], cut[n + 1] - 2.5)
        for n in range(1, len(cut)):                   # and back in 200
            cut[n] = np.maximum(cut[n], cut[n - 1] - 0.7)
        cut = np.pad(cut, ((0, len(sides[0]) - len(cut)), (0, 0)))
        f = np.maximum(np.fft.rfftfreq(FRAME, 1 / SR), 1.0)
        place = np.log2(f / EDGES[0]) * 2 - 0.5
        low = np.clip(np.floor(place).astype(int), 0, cut.shape[1] - 2)
        share = np.clip(place - low, 0, 1)
        wide = cut[:, low] * (1 - share) + cut[:, low + 1] * share
        wide *= np.clip(np.log2(f / 120), 0, 1)        # drums and basses are not in the way
        level = 10 ** (-wide / 20).astype(np.float32)
        clear = np.stack([played(side * level, x.shape[1]) for side in sides])
        return clear + (x - clear) * self._struck()

    def _struck(self) -> np.ndarray:
        """1 when something has just landed, else 0: open at the very instant, not before, or
        what was ringing would be heard to jump."""
        out = np.zeros(self.frames, np.float32)
        shape = np.interp(np.arange(int(0.056 * SR)) / SR, (0, 0.002, 0.026, 0.056), (0, 1, 1, 0))
        for at in self.blows:
            i = max(0, round((at - 0.002) * SR))
            n = min(len(shape), self.frames - i)
            if n > 0:
                out[i:i + n] = np.maximum(out[i:i + n], 0.85 * shape[:n])
        return out

    def _gate(self, stops: list[tuple[float, float]]) -> np.ndarray:
        """Dead silence in every stop."""
        gate = np.ones(self.frames, np.float32)
        close = int(0.007 * SR)
        for at, back in stops:
            a, b = round(at * SR), round(back * SR)
            first = max(0, a - close)
            gate[first:a] *= np.linspace(1, 0, a - first, dtype=np.float32)
            gate[a:b] = 0
        return gate

    def _level(self, x: Sound, voice: Voice, stops, under_db: float) -> tuple[float, dict]:
        """The one gain that leaves the music ``under_db`` under the voice, silences left out. The
        facts also say where its quiet moments are, next to the loud ones of the voice."""
        size = _BLOCK // HOP
        count = min(len(voice.level) // size, x.shape[1] // _BLOCK)
        at = (np.arange(count) + 0.5) * _BLOCK / SR
        live = np.ones(count, bool)
        for a, b in stops:
            live &= (at < a) | (at > b)
        plays = (ear(x)[:, :count * _BLOCK] ** 2).reshape(2, count, _BLOCK).mean((0, 2))[live]
        # Both channels of the voice are the same sound: one of them is its power.
        gain = (voice.heard * 10 ** (-under_db / 10) / (plays.mean() + 1e-15)) ** 0.5
        said = voice.level[:count * size].reshape(count, size).mean(1)
        quiet = (x[:, :count * _BLOCK].mean(0) ** 2).reshape(count, _BLOCK).mean(1) * gain ** 2
        floor = np.percentile((said + quiet)[live], 10) / (np.percentile(said, 95) + 1e-15)
        return float(gain), {"under_voice_db": round(under_db, 1),
                             "floor_db": round(float(10 * np.log10(floor + 1e-15)), 1)}


def _coloured(x: Sound, wanted: tuple[float, ...]) -> Sound:
    """Leans the whole towards the balance of a finished record, a few decibels at most: what is
    composed changes with every clip, the record it has to sound like does not."""
    power = (np.abs(np.fft.rfft(x)) ** 2).sum(0)
    f = np.fft.rfftfreq(x.shape[1], 1 / SR)
    whole = (np.abs(np.fft.rfft(ear(x))) ** 2).sum() + 1e-12
    bands = list(pairwise(OCTAVES))
    for _ in range(3):                # neighbours overlap: look again after each round
        off = []
        for (low, high), want in zip(bands, wanted, strict=True):
            has = 10 * np.log10(power[(f >= low) & (f < high)].sum() / whole + 1e-12)
            off.append(want - has)
        off = np.array(off) - np.average(off[1:7])
        gains = np.clip(off * 0.6, -_MOST_TINT_DB, _MOST_TINT_DB)
        filters = [bell((low * high) ** 0.5, gain, 1.0)
                   for (low, high), gain in zip(bands, gains, strict=True) if abs(gain) > 0.2]
        x = through(x, *filters) if filters else x
        for each in filters:
            power = power * np.abs(each(np.maximum(f, 1.0))) ** 2
        if np.abs(off).max() < 1.5:
            break
    return x


def _steady(x: np.ndarray, reach: int) -> np.ndarray:
    """The mean of each row with its neighbours."""
    total = np.cumsum(np.pad(x.astype(float), ((reach + 1, reach), (0, 0)), mode="edge"), axis=0)
    return (total[2 * reach + 1:] - total[:-2 * reach - 1]) / (2 * reach + 1)


def _glued(x: Sound) -> Sound:
    """What a bus compressor and a tape do: the peaks come down a little, together."""
    power = np.maximum(x[0] ** 2, x[1] ** 2)
    hop = SR // 200
    n = x.shape[1] // hop
    blocks = np.sqrt(power[:n * hop].reshape(n, hop).mean(1) + 1e-12)
    slow = np.convolve(np.pad(blocks, 4, mode="edge"), np.ones(9) / 9, "valid")
    middle = np.percentile(slow, 75) + 1e-9
    over = np.maximum(0, 20 * np.log10(slow / middle))
    level = 10 ** (-(0.35 * over + 0.35 * np.maximum(0, over - 5)) / 20)
    x = x * np.interp(np.arange(x.shape[1]), (np.arange(n) + 0.5) * hop, level)
    top = np.percentile(np.abs(x), 99.95) + 1e-9
    return (np.tanh(x / top * 1.05) * top / 1.05).astype(np.float32)
