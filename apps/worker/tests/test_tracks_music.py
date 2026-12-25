"""A beat under the voice: at the level that was asked, waiting without its lows, then hitting."""

import math
import random
import shutil
import subprocess
from array import array
from pathlib import Path

import pytest

from app.pipeline.tracks import TimelineRefused, render_timeline
from app.pipeline.tracks.sound import lay_music, loudness, nobody_speaks
from app.pipeline.tracks.timeline import Music, MusicPiece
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


def level(sound: array, start: float, end: float, channels: int = 2) -> float:
    cut = sound[channels * round(start * RATE):channels * round(end * RATE)]
    return decibels(power(cut))


def test_the_music_steps_aside_before_a_word_and_takes_its_time_to_come_back():
    free = nobody_speaks(talk((2, 0.2), (2, 0.0), (2, 0.2)), room_db=ROOM_DB)
    assert max(free[:199]) == 0 and max(free[401:]) == 0
    assert free[300] == 1
    assert 0 < free[212] < 1 and free[230] == 1
    assert free[385] == 1 and 0 < free[396] < 1


def test_a_breath_between_two_words_is_still_speech():
    free = nobody_speaks(talk((1.5, 0.2), (0.35, 0.0), (1.5, 0.2)), room_db=ROOM_DB)
    assert max(free[:330]) == 0


def test_a_murmur_after_a_shout_is_speech_too():
    free = nobody_speaks(
        talk((1.5, 0.5), (0.2, 0.0), (2, 0.004), (0.2, 0.0), (1, 0.5)), room_db=ROOM_DB)
    assert max(free) == 0


def test_a_clip_where_nobody_speaks_leaves_the_music_alone():
    assert set(nobody_speaks(array("f", bytes(8 * RATE)), room_db=ROOM_DB)) == {1.0}


# --- in a clip ------------------------------------------------------------------

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)


@pytest.fixture(scope="module")
def files(tmp_path_factory) -> tuple[str, str, str]:
    """The numbered source, and one music, loud and low: a kick at 60 Hz and a note at 400 Hz.
    The note goes up by a fifth after four seconds, so a test can tell where in the file it is."""
    folder = tmp_path_factory.mktemp("music")
    made = []
    for name, size in (("loud", 0.45), ("low", 0.01)):
        made.append(str(folder / f"{name}.wav"))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"aevalsrc='{size}*(sin(2*PI*60*t)+0.5*sin(2*PI*if(lt(t,4),400,600)*t))'"
                        ":s=48000:d=8", made[-1]], check=True, timeout=60)
    return make_source(folder / "numbered.mp4"), *made


def at(sound: array, hz: float, start: float, end: float) -> float:
    """How loud one note of the music is there, whatever else is heard."""
    cut = sound[round(start * RATE):round(end * RATE)]
    turn, soft = 2 * math.pi * hz / RATE, 2 * math.pi / len(cut)
    cut = [x * (1 - math.cos(soft * n)) for n, x in enumerate(cut)]
    real, other = (2 / len(cut) * math.fsum(x * wave(turn * n) for n, x in enumerate(cut))
                   for wave in (math.cos, math.sin))
    return 10 * math.log10(max(1e-12, real * real + other * other))


def piece(at_ms: int, from_ms: int, to_ms: int, under: float, alone: float, **more) -> dict:
    return {"at": at_ms, "from": from_ms, "to": to_ms, "under_db": under, "alone_db": alone,
            **more}


async def alone(tmp_path, file: str, voice: array, *pieces: MusicPiece) -> array:
    """What the music adds to a voice, one side of it."""
    track = voice[:]
    path = tmp_path / "voice.f32"
    path.write_bytes(voice.tobytes())
    said, _ = await loudness(str(path), raw=True, seconds=len(voice) / 2 / RATE,
                             ffmpeg_bin="ffmpeg")
    await lay_music(track, Music(file, pieces), voice_lufs=said, room_db=ROOM_DB, silences=(),
                    workdir=str(tmp_path), ffmpeg_bin="ffmpeg")
    return array("f", [a - b for a, b in zip(track, voice, strict=True)])


@needs_ffmpeg
@pytest.mark.parametrize("which", [1, 2])
async def test_the_ear_finds_the_music_as_far_under_the_voice_as_asked(files, tmp_path, which):
    """Whatever the level of the file: that is what went wrong, it came out 8 dB too low."""
    voice = talk((4, 0.2))
    bed = await alone(tmp_path, files[which], voice, MusicPiece(0, 0, 4000, 9, 5))
    heard = []
    for name, sound in (("voice", voice), ("bed", bed)):
        path = tmp_path / f"{name}.raw"
        Path(path).write_bytes(sound.tobytes())
        heard.append((await loudness(str(path), raw=True, seconds=4, ffmpeg_bin="ffmpeg"))[0])
    assert heard[0] - heard[1] == pytest.approx(9, abs=0.4)


@needs_ffmpeg
async def test_it_comes_up_when_nobody_speaks(files, tmp_path):
    bed = await alone(tmp_path, files[1], talk((1.5, 0.2), (1.5, 0.0)),
                      MusicPiece(0, 0, 3000, 12, 4))
    said, free = (level(bed, *when) for when in ((0.3, 1.3), (2, 2.9)))
    assert free - said == pytest.approx(8, abs=0.3)


@needs_ffmpeg
async def test_it_waits_without_its_lows_then_hits_on_the_very_first_beat(files, tmp_path):
    bed = await alone(tmp_path, files[1], talk((3, 0.2)),
                      MusicPiece(0, 0, 1500, 12, 12, thin=True), MusicPiece(1500, 4000, 5500, 9, 9))
    one = bed[::2]
    assert at(one, 60, 0.3, 1.3) < at(one, 400, 0.3, 1.3) - 20
    assert at(one, 60, 1.6, 2.6) > at(one, 600, 1.6, 2.6) + 4
    assert at(one, 400, 1.6, 2.6) < at(one, 600, 1.6, 2.6) - 30
    # Whole from its first hundredth of a second: a kick that fades in is not a kick.
    assert level(bed, 1.5, 1.52) > level(bed, 1.9, 2.6) - 3


@needs_ffmpeg
async def test_two_pieces_that_touch_meet_without_a_hole_or_a_click(files, tmp_path):
    """A second of the file holds whole turns of its notes: put back after itself, it goes on."""
    bed = await alone(tmp_path, files[1], talk((3, 0.2)), *(
        MusicPiece(1000 * n, 1000, 2000, 9, 9) for n in range(3)))
    straight = await alone(tmp_path, files[1], talk((3, 0.2)), MusicPiece(0, 1000, 4000, 9, 9))
    middle = slice(2 * RATE // 10, 2 * (3 * RATE - RATE // 10))
    apart = max(abs(a - b) for a, b in zip(bed[middle], straight[middle], strict=True))
    assert apart < 0.02 * max(map(abs, straight))


@needs_ffmpeg
async def test_a_clip_has_its_music_and_none_in_the_dark(files, tmp_path):
    source, music, _ = files
    raw = clip(3000, picture(0, 3000, 1000),
               voice=[{"at": 0, "from": 1000, "to": 3000}],
               blacks=[{"at": 800, "until": 1200}],
               music={"file": music, "pieces": [
                   piece(0, 0, 1600, 14, 14, thin=True), piece(2000, 4000, 4900, 9, 5)]})
    out = str(tmp_path / "clip.mp4")
    done = await render_timeline(raw, source=source, out_path=out)
    assert done.loudness_lufs == pytest.approx(-14, abs=0.5)
    heard = await sound_of(out)
    waits = at(heard, 400, 0.1, 0.7)
    assert at(heard, 400, 1.25, 1.55) == pytest.approx(waits, abs=2)
    assert at(heard, 600, 2.1, 2.8) > waits + 3
    for start, end in ((0.85, 1.15), (1.65, 1.95)):
        assert at(heard, 400, start, end) < waits - 25, (start, end)


@needs_ffmpeg
async def test_a_music_that_cannot_be_laid_is_refused_before_anything_is_drawn(files, tmp_path):
    source, music, _ = files
    good = piece(0, 0, 900, 9, 5)
    for changes, code in (
        ({"file": str(tmp_path / "none.wav")}, "music_not_found"),
        ({"pieces": [piece(0, 7000, 9000, 9, 5)]}, "after_the_end_of_the_music"),
        ({"pieces": [good, piece(500, 0, 400, 9, 5)]}, "two_musics_at_once"),
        ({"pieces": [piece(0, 900, 900, 9, 5)]}, "ends_before_it_starts"),
        ({"pieces": [good | {"gain_db": -9}]}, "unknown_field"),
    ):
        raw = clip(1000, picture(0, 1000, 1000),
                   music={"file": music, "pieces": [good]} | changes)
        with pytest.raises(TimelineRefused) as refused:
            await render_timeline(raw, source=source, out_path=str(tmp_path / "clip.mp4"))
        assert refused.value.code == code
    assert not (tmp_path / "clip.mp4").exists()
