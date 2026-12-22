"""Rebuild ClipFactory's original sound effects with no samples or downloads.

Run python scripts/make_sfx.py from the worker, or pass --output-dir for a
scratch build. The filters run sample by sample, including on workers without
NumPy. Each noise source owns its seed so changing one sound cannot change another.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import wave
from array import array
from math import cos, exp, fsum, pi, sin, sqrt, tanh, tau
from pathlib import Path

RATE = 48_000
FADE_MS = 4
PEAK = round(32768 * 10 ** (-3 / 20))
PACK = Path(__file__).resolve().parents[1] / "app" / "assets" / "sfx"
Channels = tuple[list[float], ...]


class BandNoise:
    """White noise through two identical band-pass biquads with a moving center."""

    def __init__(self, seed: int, q: float):
        self.random = random.Random(seed).random
        self.q = q
        self.z1 = self.z2 = self.z3 = self.z4 = 0.0

    def __call__(self, hz: float) -> float:
        angle = tau * hz / RATE
        alpha = sin(angle) / (2 * self.q)
        b = alpha / (1 + alpha)
        c = 2 * cos(angle) / (1 + alpha)
        d = 2 * b - 1
        x = self.random() * 2 - 1
        mid = b * x + self.z1
        self.z1, self.z2 = c * mid + self.z2, d * mid - b * x
        y = b * mid + self.z3
        self.z3, self.z4 = c * y + self.z4, d * y - b * mid
        # Compensate for the larger bandwidth at high frequencies.
        return y * sqrt(6 / b)


def whoosh(seconds: float = 0.40, closest: float = 0.45) -> Channels:
    """Passing air with a shared mid channel and a softer, diffuse high band."""
    wind, body = BandNoise(22, 1.15), BandNoise(12, 0.85)
    air_l, air_r = BandNoise(13, 0.7), BandNoise(14, 0.7)
    left, right = [], []
    frames = round(seconds * RATE)
    for i in range(frames):
        u = i / frames
        distance = (u - closest) / (closest if u < closest else 1 - closest)
        approach = exp(-4.3 * distance**2)
        center = 310 + 2270 * approach**1.4
        core = wind(center) + 0.64 * body(0.28 * center)
        pan = pi / 4 + 0.24 * tanh(3 * distance)
        level = approach * (0.9 + 0.1 * cos(tau * distance * 1.8))
        left.append(level * cos(pan) * (core + 0.16 * air_l(2 * center)))
        right.append(level * sin(pan) * (core + 0.16 * air_r(2 * center)))
    return left, right


def impact(seconds: float = 0.96, start_hz: float = 90, end_hz: float = 40) -> Channels:
    """A falling membrane, the sound of contact and a short, dark room return."""
    crack, knock, room = BandNoise(21, 0.65), BandNoise(25, 1.4), BandNoise(23, 1.1)
    samples = []
    phase = 0.0
    for i in range(round(seconds * RATE)):
        t = i / RATE
        phase += tau * (end_hz + (start_hz - end_hz) * exp(-t / 0.054)) / RATE
        sub = sin(phase) * exp(-t / 0.16)
        edge = 0.38 * sin(4 * phase + 0.4) + 0.27 * sin(5 * phase)
        shell = 0.27 * sin(tau * 236 * t + 0.8) * exp(-t / 0.062)
        attack = 0.52 * crack(2650) * exp(-t / 0.008) + 0.4 * knock(520) * exp(-t / 0.045)
        tail = 0.14 * room(185) * (1 - exp(-t / 0.045)) * exp(-t / 0.28)
        samples.append(sub + edge * exp(-t / 0.105) + shell + attack + tail)
    return (samples,)


def riser(seconds: float = 1.60, start_hz: float = 145, end_hz: float = 1120) -> Channels:
    """Accelerating pulses under a continuous pitch climb, cut at full tension."""
    wash, air = BandNoise(31, 0.85), BandNoise(32, 1.6)
    samples = []
    phase = 0.0
    frames = round(seconds * RATE)
    for i in range(frames):
        u = i / frames
        hz = start_hz * (end_hz / start_hz) ** (0.65 * u + 0.35 * u**2)
        phase += tau * hz / RATE
        swell = (0.07 + 0.93 * u**1.45) * (0.84 + 0.16 * cos(tau * (2 * u + 6 * u**3)))
        # A detuned voice beats faster as the pitch rises; air takes over near the cut.
        unison = sin(phase) + 0.45 * sin(1.009 * phase + 0.4)
        chord = (0.86 - 0.36 * u) * unison + 0.32 * sin(1.502 * phase) + 0.19 * sin(2.01 * phase)
        noise = 0.65 * wash(hz * 2.5) + (0.12 + 0.6 * u) * air(hz * 5.2)
        samples.append(swell * (chord + noise))
    return (samples,)


def rewind(seconds: float = 0.54) -> Channels:
    """Tape spins up and brakes. Reel wobble modulates both scrape and whine."""
    scrape, hiss = BandNoise(41, 2.4), BandNoise(42, 0.8)
    samples = []
    phase = 0.0
    frames = round(seconds * RATE)
    for i in range(frames):
        u = i / frames
        reel = tau * (7.5 * u - 2.0 * u**2)
        flutter = 0.21 * sin(reel) + 0.038 * sin(4.7 * reel)
        speed = (0.48 + 0.52 * (1 - exp(-u / 0.055))) * (1 - 0.83 * u**1.55)
        hz = 1280 * speed * (1 + flutter)
        phase += tau * hz / RATE
        whine = 0.65 * sin(phase) + 0.32 * sin(2.03 * phase) + 0.13 * sin(3.1 * phase)
        chatter = 0.76 + 0.16 * cos(reel) + 0.08 * sin(reel * 3)
        brake = 1 - exp(-(1 - u) / 0.054)
        samples.append(brake * chatter * (whine + 0.56 * scrape(1.55 * hz) + 0.2 * hiss(3 * hz)))
    return (samples,)


def pop(seconds: float = 0.092) -> Channels:
    """A little bubble that tightens as it collapses."""
    skin = BandNoise(51, 1.6)
    samples = []
    phase = 0.0
    for i in range(round(seconds * RATE)):
        t = i / RATE
        phase += tau * (360 + 580 * (1 - exp(-t / 0.021))) / RATE
        bubble = sin(phase) + 0.18 * sin(2 * phase) * exp(-t / 0.014)
        samples.append(exp(-t / 0.016) * bubble + 0.13 * skin(1550) * exp(-t / 0.006))
    return (samples,)


def shutter(seconds: float = 0.20, gap: float = 0.087) -> Channels:
    """Two distinct curtain strikes, each with a spring and a short latch bounce."""
    samples = [0.0] * round(seconds * RATE)
    for seed, start, pitch, level in [(61, 0.005, 1.0, 1.0), (62, 0.005 + gap, 0.76, 0.86)]:
        metal, shell = BandNoise(seed, 0.85), BandNoise(seed + 2, 1.8)
        offset = round(start * RATE)
        for i in range(len(samples) - offset):
            t = i / RATE
            snap = (1 - exp(-t / 0.00024)) * exp(-t / 0.0038)
            bounce = max(0.0, t - 0.008 / pitch)
            latch = (1 - exp(-bounce / 0.0004)) * exp(-bounce / 0.004)
            clack = metal(5100 * pitch) * (0.81 * snap + 0.32 * latch)
            body = shell(960 * pitch) * (0.6 * snap + 0.68 * latch)
            spring = sin(tau * 3280 * pitch * t) + 0.7 * sin(tau * 2090 * pitch * t)
            mirror = sin(tau * 430 * pitch * t) + 0.6 * sin(tau * 711 * pitch * bounce)
            ring = (0.22 * spring + 0.29 * mirror) * exp(-t / 0.013)
            samples[offset + i] += level * (clack + body + ring)
    # Round off the needle peaks so the latch is audible after normalization.
    return ([tanh(1.45 * x) for x in samples],)


def heartbeat(seconds: float = 0.90, gap: float = 0.295) -> Channels:
    """Low, soft lub-dub with a shorter, higher second contraction."""
    samples = [0.0] * round(seconds * RATE)
    for seed, start, hz, level, decay in [(71, 0, 54, 1.0, 0.078), (72, gap, 63, 0.76, 0.058)]:
        rush = BandNoise(seed, 1.05)
        offset = round(start * RATE)
        phase = 0.0
        for i in range(len(samples) - offset):
            t = i / RATE
            phase += tau * (hz + 22 * exp(-t / 0.04)) / RATE
            pulse = sin(phase) + 0.51 * sin(2 * phase + 0.5)
            partials = 0.43 * sin(3 * phase) + 0.46 * sin(4 * phase + 0.2)
            envelope = (1 - exp(-t / 0.011)) ** 2 * exp(-t / decay)
            murmur = 0.32 * rush(240 - 75 * exp(-t / 0.05))
            samples[offset + i] += level * envelope * (pulse + partials * exp(-t / 0.24) + murmur)
    return (samples,)


def bleep(seconds: float = 1.60) -> Channels:
    """An integer number of identical 1 kHz cycles for censor cuts."""
    period = RATE // 1000
    return ([sin(tau * (i % period) / period) for i in range(round(seconds * RATE))],)


def write_wave(path: Path, channels: Channels) -> None:
    """Fade both ends, balance DC per channel and normalize the linked peak."""
    fade = round(RATE * FADE_MS / 1000)
    for samples in channels:
        for i in range(fade):
            gain = 0.5 - 0.5 * cos(pi * i / fade)
            samples[i] *= gain
            samples[-1 - i] *= gain
        # Weight the correction by activity so silent gaps and tails stay silent.
        bias = fsum(samples) / fsum(map(abs, samples))
        for i, value in enumerate(samples):
            samples[i] = value - bias * abs(value)
    scale = PEAK / max(max(map(abs, channel)) for channel in channels)
    pcm = array("h", (round(x * scale) for frame in zip(*channels, strict=True) for x in frame))
    if sys.byteorder == "big":
        pcm.byteswap()
    with wave.open(str(path), "wb") as stream:
        stream.setparams((len(channels), 2, RATE, 0, "NONE", "not compressed"))
        stream.writeframes(pcm.tobytes())


def build_pack(output_dir: Path) -> None:
    """Write a v1 registry rooted at the directory containing the WAVs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    # The renderer caps the cue's requested gain, so make the tested level the ceiling.
    # Generator, gain (dB), energy, mood, tags, editing roles.
    sounds = [
        # Both channels carry the air sweep; keep its bright center below consonants.
        (whoosh, -13, 75, "energetic", ["air", "swipe"], ["transition", "fast_cut"]),
        # Let the short thud come through without the sub dominating a whole syllable.
        (impact, -12, 92, "dramatic", ["hit", "bass"], ["payoff", "emphasis"]),
        # Leave space for speech through the loud, treble-heavy end of the climb.
        (riser, -12, 85, "tense", ["build", "sweep"], ["buildup", "transition"]),
        # Back off the sustained midrange whine that shares the voice band.
        (rewind, -12, 72, "playful", ["tape", "reverse"], ["flashback", "reset"]),
        # A very short bubble needs just enough presence to mark one word.
        (pop, -13, 46, "playful", ["bubble", "dry"], ["text", "reveal"]),
        # Preserve the quiet latch return after each sparse, high-crest click.
        (shutter, -10, 64, "crisp", ["camera", "click"], ["freeze_frame", "photo"]),
        # The first contraction is dense; leave 7 dB of dialogue margin over its loudest 40 ms.
        (heartbeat, -15, 48, "tense", ["pulse", "low"], ["suspense", "buildup"]),
        # The continuous sine has no quiet gaps; its RMS is only 3 dB below peak.
        (bleep, -21, 60, "neutral", ["tone", "censor"], ["censor"]),
    ]
    assets = []
    for synth, gain_db, energy, mood, tags, roles in sounds:
        sound_id = synth.__name__
        path = output_dir / f"{sound_id}.wav"
        channels = synth()
        write_wave(path, channels)
        assets.append(
            {
                "id": sound_id,
                "kind": "sfx",
                "relative_path": path.name,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "duration_seconds": len(channels[0]) / RATE,
                "license": {
                    "status": "cleared",
                    "source": "ClipFactory, generated by scripts/make_sfx.py",
                    "scopes": ["commercial_social_organic", "commercial_social_paid"],
                    "attribution_required": False,
                },
                "moods": [mood],
                "tags": tags,
                "roles": roles,
                "energy": energy,
                "mix": {
                    "default_gain_db": gain_db,
                    "max_gain_db": gain_db,
                    "fade_in_ms": FADE_MS,
                    "fade_out_ms": FADE_MS,
                },
            }
        )
    manifest = json.dumps({"version": 1, "assets": assets}, indent=2) + "\n"
    (output_dir / "manifest.json").write_bytes(manifest.encode("utf-8"))
    print(f"Wrote {len(assets)} WAVs and manifest.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=PACK, help="Override the SFX directory.")
    build_pack(parser.parse_args().output_dir)
