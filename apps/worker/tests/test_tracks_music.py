"""A bed under the voice: it steps aside for every word, and it can stop dead."""

import math
import random
import shutil
import subprocess
from array import array

import pytest

from app.pipeline.tracks import TimelineRefused, render_timeline
from app.pipeline.tracks.sound import MUSIC_UNDER_VOICE_DB, lay_music, looped
from app.pipeline.tracks.voice import RATE, decibels, power
from tests.tracks_source import clip, make_source, picture, sound_of

ROOM_DB = -70.0


def stereo(values) -> array:
    out = array("f")
    for value in values:
        out.extend((value, value))
    return out


def tone(seconds: float, hz: float, size: float) -> array:
    turn = 2 * math.pi * hz / RATE
    return stereo(size * math.sin(turn * n) for n in range(round(seconds * RATE)))


def talk(*parts: tuple[float, float]) -> array:
    """A voice that speaks so loud for so long, over the noise of a room."""
    noise = random.Random(5)
    return stereo(
        size * math.sin(2 * math.pi * 300 * n / RATE) * (0.55 + 0.45 * math.sin(n * 25 / RATE))
        + 0.0008 * (noise.random() - 0.5)
        for seconds, size in parts for n in range(round(seconds * RATE)))


def laid(voice: array, music: array, **more) -> array:
    """The music alone, as it comes out under the voice."""
    track = voice[:]
    lay_music(track, music, **{"room_db": ROOM_DB, "gain_db": -14.0, "duck_db": -8.0,
                               "silences": ()} | more)
    return array("f", [a - b for a, b in zip(track, voice, strict=True)])


def level(sound: array, start: float, end: float, channels: int = 2) -> float:
    cut = sound[channels * round(start * RATE):channels * round(end * RATE)]
    return decibels(power(cut))


def test_the_music_steps_aside_for_the_words_and_comes_back_in_a_silence():
    voice = talk((2, 0.2), (2, 0.0), (2, 0.2))
    bed = laid(voice, tone(6, 110, 0.5))
    said, alone = level(bed, 0.5, 1.8), level(bed, 3, 3.6)
    assert alone - said == pytest.approx(8, abs=0.7)
    assert level(voice, 0.5, 1.8) - alone == pytest.approx(14, abs=1.5)
    # It is already down when the word starts, and takes its time to come back.
    assert level(bed, 3.98, 4.0) < alone - 6
    assert alone - 6 < level(bed, 2.3, 2.4) < alone


def test_a_breath_between_two_words_does_not_make_it_jump():
    bed = laid(talk((1.5, 0.2), (0.35, 0.0), (1.5, 0.2)), tone(3.35, 110, 0.5))
    steps = [level(bed, n / 10, n / 10 + 0.1) for n in range(2, 32)]
    assert max(steps) - min(steps) < 1.5


def test_a_murmur_after_a_shout_is_not_covered():
    voice = talk((1.5, 0.5), (0.2, 0.0), (2, 0.004), (0.2, 0.0), (1, 0.5))
    bed = laid(voice, tone(4.9, 110, 0.5))
    for start in (1.95, 2.4, 2.9, 3.3):
        assert level(voice, start, start + 0.3) - level(bed, start, start + 0.3) > \
            MUSIC_UNDER_VOICE_DB - 2


@pytest.mark.parametrize("size", [0.9, 0.02])
def test_a_loud_file_and_a_low_one_give_the_same_balance(size):
    bed = laid(talk((3, 0.2)), tone(3, 110, size))
    assert level(bed, 1, 2.8) == pytest.approx(
        level(laid(talk((3, 0.2)), tone(3, 110, 0.3)), 1, 2.8), abs=0.1)


def test_a_short_music_goes_round_without_a_click():
    short = stereo(0.4 * math.sin(2 * math.pi * 97.3 * n / RATE) for n in range(RATE))
    whole = looped(short, round(3.3 * RATE))
    assert len(whole) == 2 * round(3.3 * RATE)
    steps = [abs(whole[2 * n + 2] - whole[2 * n]) for n in range(len(whole) // 2 - 1)]
    assert max(steps) < 1.3 * 0.4 * 2 * math.pi * 97.3 / RATE


def test_the_cut_is_dead_and_leaves_the_voice_as_it_was():
    voice, music = talk((3, 0.2)), tone(3, 110, 0.5)
    track = voice[:]
    lay_music(track, music, room_db=ROOM_DB, gain_db=-14, duck_db=-8,
              silences=[(round(1.5 * RATE), 3 * RATE)])
    assert track[2 * round(1.5 * RATE):] == voice[2 * round(1.5 * RATE):]
    bed = laid(voice, music, silences=[(round(1.5 * RATE), 3 * RATE)])
    assert level(bed, 1.48, 1.494) == pytest.approx(level(bed, 1.2, 1.45), abs=3)


# --- in a clip ------------------------------------------------------------------

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)


@pytest.fixture(scope="module")
def files(tmp_path_factory) -> tuple[str, str]:
    """The numbered source, and one second of music."""
    folder = tmp_path_factory.mktemp("music")
    music = folder / "bed.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc='0.3*sin(2*PI*200*t)':s=48000:d=1", str(music)],
                   check=True, timeout=60)
    return make_source(folder / "numbered.mp4"), str(music)


def at_200_hz(sound: array, start: float, end: float) -> float:
    """How loud the music is there, whatever else is heard."""
    cut = sound[round(start * RATE):round(end * RATE)]
    turn, soft = 2 * math.pi * 200 / RATE, 2 * math.pi / len(cut)
    cut = [x * (1 - math.cos(soft * n)) for n, x in enumerate(cut)]
    real, other = (2 / len(cut) * math.fsum(x * wave(turn * n) for n, x in enumerate(cut))
                   for wave in (math.cos, math.sin))
    return 10 * math.log10(max(1e-12, real * real + other * other))


@needs_ffmpeg
async def test_a_clip_has_music_until_it_is_cut_and_none_in_the_dark(files, tmp_path):
    source, music = files
    raw = clip(3000, picture(0, 3000, 1000),
               voice=[{"at": 0, "from": 1000, "to": 3000}],
               blacks=[{"at": 800, "until": 1200}],
               music={"file": music, "gain_db": -14, "duck_db": -8, "cut": 2600,
                      "silences": [{"at": 1800, "until": 2000}]})
    out = str(tmp_path / "clip.mp4")
    done = await render_timeline(raw, source=source, out_path=out)
    assert done.loudness_lufs == pytest.approx(-14, abs=0.5)
    heard = await sound_of(out)
    under = at_200_hz(heard, 0.1, 0.45)
    assert -50 < under < -20
    # The file lasts one second and the clip three: it is still there after two turns, and
    # comes back up when the voice has said its last word.
    assert at_200_hz(heard, 1.25, 1.48) == pytest.approx(under, abs=2.5)
    assert at_200_hz(heard, 2.3, 2.55) == pytest.approx(under + 8, abs=2.5)
    for start, end in ((0.85, 1.15), (1.85, 1.95), (2.65, 2.95)):
        assert at_200_hz(heard, start, end) < under - 25, (start, end)


@needs_ffmpeg
async def test_a_music_that_is_not_there_is_refused_before_anything_is_drawn(files, tmp_path):
    source, music = files
    for changes, code in (({"file": str(tmp_path / "none.wav")}, "music_not_found"),
                          ({"from": 5000}, "after_the_end_of_the_music")):
        raw = clip(1000, picture(0, 1000, 1000), music={"file": music} | changes)
        with pytest.raises(TimelineRefused) as refused:
            await render_timeline(raw, source=source, out_path=str(tmp_path / "clip.mp4"))
        assert refused.value.code == code
    assert not (tmp_path / "clip.mp4").exists()
