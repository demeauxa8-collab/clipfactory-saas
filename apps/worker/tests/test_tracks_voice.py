"""A cut of the voice is not heard, and moves nothing but its own edge."""

import asyncio
import math
import random
import shutil
import subprocess
from array import array
from itertools import pairwise

import pytest

from app.pipeline import onset
from app.pipeline.ffmpeg import FFmpegError
from app.pipeline.tracks import voice
from app.pipeline.tracks.sound import loudness
from app.pipeline.tracks.timeline import VoicePiece
from app.pipeline.tracks.voice import (
    RATE,
    assemble,
    decibels,
    decode,
    power,
    quietest,
    room_loop,
    voice_track,
)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

MARGIN = 120 * RATE // 1000


def stereo(values) -> array:
    out = array("f")
    for value in values:
        out.extend((value, value))
    return out


def level(track: array, start_ms: float, end_ms: float) -> float:
    return decibels(power(track[2 * round(start_ms * RATE / 1000):2 * round(end_ms * RATE / 1000)]))


def hum(start_ms: float, end_ms: float, *, quiet=()) -> array:
    """A steady voice between two instants of the source, margins included, silent in ``quiet``."""
    first = round(start_ms * RATE / 1000) - MARGIN
    last = round(end_ms * RATE / 1000) + MARGIN
    return stereo(
        0.0 if any(a <= n * 1000 / RATE < b for a, b in quiet)
        else 0.3 * math.sin(2 * math.pi * 220 * n / RATE)
        for n in range(first, last))


@pytest.fixture(scope="module")
def room() -> array:
    noise = random.Random(3)
    return stereo(0.002 * (noise.random() - 0.5) for _ in range(RATE // 2))


def test_an_edge_goes_to_the_quiet_spot_nearby_and_the_rest_stays(room):
    # The words around the cut are silent 25 ms after its start and 30 ms before its end.
    piece = VoicePiece(500, 2000, 3000)
    sound = hum(2000, 3000, quiet=((2020, 2035), (2962, 2978)))
    track = assemble([piece], [sound], room, 2 * RATE)
    whole = assemble([piece], [hum(2000, 3000)], room, 2 * RATE)
    # Cut in the first silence, not at the middle of the hum before it.
    assert level(track, 500, 518) < -50 < -20 < level(track, 540, 560)
    assert level(track, 985, 1015) > -20
    assert level(track, 1475, 1500) < -50
    # Nothing in between has moved, not by one sample.
    assert track[2 * 600 * 48:2 * 1400 * 48] == whole[2 * 600 * 48:2 * 1400 * 48]


def test_a_hole_is_filled_with_the_room_and_never_with_nothing(room):
    pieces = [VoicePiece(0, 1000, 1400), VoicePiece(900, 5000, 5500)]
    sounds = [hum(1000, 1400), hum(5000, 5500)]
    track = assemble(pieces, sounds, room, round(1.6 * RATE))
    for start in range(500, 880, 20):
        assert -72 < level(track, start, start + 20) < -55, start
    assert level(track, 1590, 1600) > -72


def test_a_sentence_that_goes_on_is_not_cut(room):
    whole = assemble([VoicePiece(0, 1000, 3000)], [hum(1000, 3000)], room, 2 * RATE)
    halves = assemble(
        [VoicePiece(0, 1000, 1700), VoicePiece(700, 1700, 3000)],
        [hum(1000, 1700), hum(1700, 3000)], room, 2 * RATE)
    assert max(abs(a - b) for a, b in zip(whole, halves, strict=True)) < 1e-6


def test_a_cut_in_the_middle_of_a_vowel_dies_away(room):
    # Nowhere quiet within reach: the voice falls over several hundredths, without a step.
    track = assemble([VoicePiece(0, 1000, 1500)], [hum(1000, 1500)], room, RATE)
    falls = [level(track, start, start + 5) for start in range(500, 640, 10)]
    assert falls[0] > -16 and falls[-1] < -55
    assert all(after < before + 1 for before, after in pairwise(falls[:8]))
    steps = [abs(track[2 * n + 2] - track[2 * n]) for n in range(500 * 48, 650 * 48)]
    assert max(steps) < 1.2 * 0.3 * 2 * math.pi * 220 / RATE


def test_two_microphones_reach_one_level(room):
    pieces = [VoicePiece(0, 1000, 1500), VoicePiece(500, 4000, 4500, gain_db=-6)]
    track = assemble(pieces, [hum(1000, 1500), hum(4000, 4500)], room, RATE)
    assert level(track, 100, 400) - level(track, 650, 950) == pytest.approx(6, abs=0.1)


def test_the_room_has_no_seam(room):
    loop = room_loop(room, 3 * RATE)
    assert len(loop) == 6 * RATE
    assert loop[:len(room)] == room
    assert loop[len(room):len(room) + 2] == room[-2:]      # it turns round on itself
    assert len(room_loop(array("f"), 100)) == 200


def test_the_room_is_looked_for_where_someone_recorded_it():
    noise = random.Random(5)

    def some(seconds, size):
        return [size * (noise.random() - 0.5) for _ in range(round(seconds * 8000))]

    # Digital nothing, then a loud voice, then the room, then the voice again.
    mono = array("f", [0.0] * 8000 + some(1, 0.5) + some(0.8, 0.004) + some(1, 0.5))
    place, seconds = quietest(mono)
    assert 1.99 <= place and place + seconds <= 2.81 and seconds == 0.6
    # People who never stop talking still breathe.
    busy = array("f", (some(0.5, 0.5) + some(0.2, 0.004)) * 4)
    place, seconds = quietest(busy)
    assert seconds == 0.14 and place % 0.7 >= 0.49
    assert quietest(array("f", [0.0] * 16000)) is None


# --- a voice on the phone -------------------------------------------------------


@pytest.fixture(scope="module")
def speech(tmp_path_factory) -> str:
    """Something like a voice: a deep tone, its harmonics, a hiss, and syllables."""
    path = tmp_path_factory.mktemp("voice") / "speech.wav"
    said = "+".join(f"{size}*sin(2*PI*{hz}*t)" for hz, size in (
        (120, 0.12), (240, 0.1), (600, 0.06), (1200, 0.05), (2400, 0.03), (6000, 0.02)))
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
        f"aevalsrc='({said})*(0.55+0.45*sin(2*PI*4*t))+0.0004*(random(0)-0.5)':s=48000:d=6",
        str(path)], check=True, timeout=60)
    return str(path)


def band(track: array, hz: float, start_ms: float, end_ms: float) -> float:
    """How much of one pitch there is in a stretch of a track."""
    cut = track[2 * round(start_ms * 48):2 * round(end_ms * 48):2]
    turn, soft = 2 * math.pi * hz / RATE, 2 * math.pi / len(cut)
    cut = [x * (1 - math.cos(soft * n)) for n, x in enumerate(cut)]
    parts = (2 / len(cut) * math.fsum(x * wave(turn * n) for n, x in enumerate(cut))
             for wave in (math.cos, math.sin))
    return decibels(sum(part * part for part in parts))


@needs_ffmpeg
async def test_a_voice_on_the_phone_loses_its_lows_and_not_its_loudness(speech, tmp_path):
    async def track(*tones):
        pieces = [VoicePiece(1000 * n, 1000 + 1000 * n, 2000 + 1000 * n, tone=tone)
                  for n, tone in enumerate(tones)]
        sound, _ = await voice_track(pieces, source=speech, frames=len(tones) * RATE,
                                     workdir=str(tmp_path), ffmpeg_bin="ffmpeg")
        return sound

    plain, mixed = await track(None, None, None), await track(None, "phone", None)
    for hz, low, high in ((120, -60, -25), (240, -25, -9), (1200, -1, 9), (6000, -40, -15)):
        change = band(mixed, hz, 1250, 1750) - band(plain, hz, 1250, 1750)
        assert low < change < high, hz
    # As loud to the ear, before, during and after.
    path = tmp_path / "mixed.f32"
    loud = []
    for sound in (plain, mixed):
        path.write_bytes(sound[2 * 1100 * 48:2 * 1900 * 48].tobytes())
        loud.append((await loudness(str(path), raw=True, seconds=0.8, ffmpeg_bin="ffmpeg"))[0])
    assert loud[0] == pytest.approx(loud[1], abs=0.7)
    # The voices next to it have not changed, and no edge clicks.
    assert mixed[:2 * 940 * 48] == plain[:2 * 940 * 48]
    assert mixed[2 * 2090 * 48:] == plain[2 * 2090 * 48:]
    steps = [abs(mixed[n + 4] - 2 * mixed[n + 2] + mixed[n]) for n in range(0, len(mixed) - 4, 2)]
    usual = max(steps[1300 * 48:1700 * 48] + steps[300 * 48:700 * 48])
    for edge in (1000, 2000):
        assert max(steps[(edge - 60) * 48:(edge + 60) * 48]) < 1.5 * usual


@pytest.mark.parametrize(("tone", "through"), [(None, ""), ("phone", voice._EAR)])
async def test_a_piece_that_cannot_be_read_stops_the_others(monkeypatch, tmp_path, tone, through):
    """Left alone, they would still write in the folder of the clip while it is deleted."""
    begun, put_away = [], []

    async def decode(_source, *, start_s, through="", **_options):
        begun.append((start_s, through))
        try:
            if (start_s, through) == broken:
                raise FFmpegError("this piece cannot be read")
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.01)
            put_away.append((start_s, through))

    monkeypatch.setattr(voice, "decode", decode)
    pieces = [VoicePiece(0, 1000, 2000), VoicePiece(1000, 5000, 6000, tone=tone)]
    broken = (4.88, through)
    with pytest.raises(FFmpegError, match="cannot be read"):
        await voice_track(pieces, source="source.mp4", frames=2 * RATE, workdir=str(tmp_path),
                          ffmpeg_bin="ffmpeg")
    assert broken in begun and sorted(put_away) == sorted(begun)


@needs_ffmpeg
@pytest.mark.parametrize(("name", "encoder", "late"), [
    ("sent.mp4", "aac", 0.0), ("sent.mkv", "libopus", 0.0), ("late.mp4", "aac", 0.7),
])
async def test_a_stretch_of_sound_begins_where_it_was_asked(tmp_path, name, encoder, late):
    """A click each quarter of a second, over a faint noise. Encoders put some silence of their own
    ahead of the sound, and in the last file it also begins after the picture."""
    source = str(tmp_path / name)
    subprocess.run([
        "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=gray:s=160x90:r=25:d=6",
        "-itsoffset", str(late), "-f", "lavfi", "-i",
        f"aevalsrc='if(lt(mod(t,0.25),0.0005),0.8,0.02*(random(0)-0.5))':s={RATE}:d=5",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", encoder, "-b:a", "192k", source,
    ], check=True, timeout=60)

    async def voice_or_room(start: float, rate: int, channels: int) -> array:
        heard = await decode(source, start_s=start, seconds=1, workdir=str(tmp_path),
                             ffmpeg_bin="ffmpeg", rate=rate, channels=channels)
        return heard[::channels]

    async def before_a_word(start: float, rate: int, channels: int) -> array:
        heard = await onset._decode_pcm(
            source, start_s=start, duration_s=1, workdir=str(tmp_path))
        return array("f", [x / 32768 for x in heard])

    for read, rate, channels in (
        (voice_or_room, RATE, 2), (voice_or_room, 8_000, 1),
        (before_a_word, onset.SAMPLE_RATE, 1),
    ):
        ms = rate // 1000
        for start in (0, 0.02, 0.1, 0.35, 1, 1.024, 2.5, 3.333):
            heard = await read(start, rate, channels)
            assert len(heard) == rate
            clicks = [late + n / 4 - start for n in range(20)]
            for at in (round(rate * t) for t in clicks if 0.03 <= t <= 0.97):
                near = [abs(x) for x in heard[at - 25 * ms:at + 25 * ms]]
                off = (near.index(max(near)) - 25 * ms) / ms
                assert max(near) > 0.2 and abs(off) <= 1.5, (rate, start, off)
            if start > late:  # and nothing is missing where it begins
                first, after = heard[:15 * ms], heard[30 * ms:45 * ms]
                assert decibels(power(first)) > decibels(power(after)) - 6
