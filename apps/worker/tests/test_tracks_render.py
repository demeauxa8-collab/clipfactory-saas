"""The four tracks on real renders of a neutral source, read back frame by frame."""

import json
import shutil
from itertools import pairwise

import pytest
from PIL import Image, ImageChops

from app.pipeline.ffmpeg import probe_media
from app.pipeline.tracks import TimelineRefused, render_timeline
from app.pipeline.tracks.__main__ import main
from app.pipeline.tracks.pictures import Source, frame_box, ground, read_source
from app.pipeline.tracks.render import _pictures
from app.pipeline.tracks.timeline import View, read_timeline
from app.pipeline.tracks.voice import decibels, power
from tests.tracks_source import (
    BEEP_EVERY_S,
    RATE,
    clip,
    ffmpeg,
    frames_of,
    make_source,
    number_on,
    picture,
    shown,
    sound_of,
)

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)
STACK = [{"from": 7000, "crop": [0.5, 0.5, 1], "share": 0.4},
         {"from": 3000, "crop": [0.5, 0.5, 1.5], "share": 0.6}]


@pytest.fixture(scope="module")
def numbered(tmp_path_factory) -> str:
    return make_source(tmp_path_factory.mktemp("tracks") / "numbered.mp4")


@pytest.fixture(scope="module")
async def everything(numbered, tmp_path_factory):
    """One clip with every picture of the format, under a voice cut somewhere else."""
    raw = clip(
        3600,
        picture(0, 400, 1000),
        picture(400, 640, 6000, punch=0.08),                      # six frames
        picture(640, 1000, 6240, zoom_to=1.3),                    # the same instant goes on
        picture(1000, 1400, 2000, speed=0.5),
        picture(1400, 1800, 8000, look="bw", enter="flash"),
        picture(1800, 2000, 8400, look="alarm"),
        picture(2000, 2400, 7000, stack=STACK),
        picture(2400, 2440, 5000),                                # one frame
        picture(2440, 3000, 4000, speed=1.4, zoom_to=0.9),
        picture(3000, 3600, 9000, freeze=True, zoom_to=1.1),      # and the clip ends on it
        voice=[{"at": 0, "from": 1000, "to": 2500}, {"at": 2100, "from": 5100, "to": 6600}],
        bands=[{"at": 0, "until": 400, "y": 430, "bare": False,
                "text": "une première ligne\nune deuxième\net une troisième 👨\u200d👩\u200d👧"}],
        captions=[{"at": 1000, "until": 1200, "text": "mot", "y": 1240, "size": 78,
                   "style": "word"},
                  {"at": 2440, "until": 3000, "text": "grand", "y": 1240, "size": 168,
                   "style": "big"}],
        sounds=[{"at": 3000, "kind": "impact", "gain_db": -11}],
    )
    out = str(tmp_path_factory.mktemp("everything") / "clip.mp4")
    done = await render_timeline(raw, source=numbered, out_path=out)
    return raw, done, await frames_of(out)


async def test_each_frame_shows_the_instant_that_was_asked(everything):
    raw, done, frames = everything
    assert len(frames) == 90 and done.seconds == 3.6
    for n in range(len(raw["pictures"])):
        if raw["pictures"][n].get("look") != "alarm":
            shown(raw, frames, n)


def mean(frame: bytes, top: int, bottom: int, left: int = 0, right: int = 1080) -> float:
    rows = [frame[y * 1080 + left:y * 1080 + right] for y in range(top, bottom, 4)]
    return sum(map(sum, rows)) / sum(map(len, rows))


async def test_texts_land_and_leave_on_their_own_frames(everything):
    _, _, frames = everything
    # The strip darkens the picture, and goes with the first cut.
    assert mean(frames[9], 440, 455) < 0.55 * mean(frames[10], 440, 455)
    assert mean(frames[0], 440, 455) == pytest.approx(mean(frames[9], 440, 455), abs=2)
    word = [max(frame[1240 * 1080 + 400:1240 * 1080 + 680]) for frame in frames]
    assert word[24] < 200 and min(word[25:30]) > 230 and word[30] < 200
    # A very big word overshoots before it settles.
    def spread(frame):
        row = [x for y in range(1200, 1280, 8) for x in range(1080)
               if frame[y * 1080 + x] > 240]
        return max(row) - min(row)

    sizes = [spread(frames[n]) for n in range(61, 70)]
    assert sizes[0] < sizes[-1] < max(sizes[1:4])
    assert sizes[4:] == [sizes[-1]] * 5


async def test_a_flash_is_white_on_the_cut_and_only_there(everything):
    _, _, frames = everything
    light = [mean(frames[n], 200, 400) for n in range(30, 42)]
    # Two frames burn out, the first frame of the next picture is white, then it settles.
    assert light[2] == pytest.approx(light[0], abs=2)
    assert light[2] < light[3] <= light[4]
    assert light[5] > 230 and light[6] > 200
    assert light[8] == pytest.approx(light[11], abs=2) and light[8] < 160


async def test_looks_change_the_colours_and_nothing_else(everything, numbered):
    _, done, _ = everything
    async def colour(frame: int) -> tuple[int, ...]:
        return tuple(await ffmpeg(
            "-i", done.path, "-vf", f"select=eq(n\\,{frame}),crop=8:8:540:300", "-frames:v", "1",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"))[:3]

    red, green, blue = await colour(41)
    assert max(red, green, blue) - min(red, green, blue) <= 2      # no colour is left
    seen = [await colour(n) for n in range(45, 50)]
    assert max(r - max(g, b) for r, g, b in seen) > 60             # the light turns red
    assert min(r - max(g, b) for r, g, b in seen) < 40             # and comes back


async def test_the_voice_runs_under_the_pictures_and_the_hole_is_the_room(everything):
    _, done, _ = everything
    samples = await sound_of(done.path)
    assert len(samples) / RATE == pytest.approx(3.6, abs=0.03)
    # A beep each half second of the source: those heard are where the voice was cut.
    def loud(ms):
        return decibels(power(samples[round(ms * 48):round((ms + 40) * 48)])) > -20

    heard = [0, *(ms for ms in range(20, 3560, 20) if loud(ms) and not loud(ms - 20))]
    starts = [round(1000 * (t * BEEP_EVERY_S)) for t in range(3)]
    starts += [2100 + round(1000 * BEEP_EVERY_S * t) - 5100 for t in range(11, 14)]
    assert len(heard) == len(starts)
    assert all(abs(a - b) <= 40 for a, b in zip(heard, starts, strict=True)), (heard, starts)
    # From the end of the first piece to the second, somebody's room and not digital silence.
    hole = [decibels(power(samples[ms * 48:(ms + 20) * 48])) for ms in range(1560, 2060, 20)]
    assert -75 < min(hole) and max(hole) < -45


async def test_the_clip_is_delivered_as_the_others_are(everything):
    _, done, _ = everything
    media = await probe_media(done.path)
    assert (media.width, media.height, media.video_fps) == (1080, 1920, 25)
    assert (media.audio_sample_rate, media.audio_channels) == (RATE, 2)
    assert done.loudness_lufs == pytest.approx(-14, abs=0.5)


async def test_a_wide_or_an_upright_source_gives_a_full_screen(tmp_path):
    for size in ((1280, 720), (360, 640)):
        source = make_source(tmp_path / f"{size[0]}.mp4", size=size, seconds=3)
        raw = clip(600, picture(0, 320, 1000, zoom_to=1.2), picture(320, 600, 2000, punch=0.1),
                   voice=[{"at": 0, "from": 1000, "to": 1600}])
        out = str(tmp_path / "clip.mp4")
        await render_timeline(raw, source=source, out_path=out)
        frames = await frames_of(out)
        assert len(frames) == 15
        view = View(1000, 0.5, 0.5, 1.0)
        seen = Source("", *size, 3, "bt709")
        value, mask = number_on(frames[0], view=view, source=seen)
        assert mask and value == 25 & mask
        # No black edge anywhere: the frame is filled from side to side.
        for x, y in ((2, 2), (1077, 2), (2, 1917), (1077, 1917)):
            assert frames[3][y * 1080 + x] > 60


async def test_a_frame_taller_than_the_picture_lays_it_over_its_own_middle(numbered, tmp_path):
    whole = {"crop": [0.5, 0.5, 0.1]}
    raw = clip(
        2000, picture(0, 400, 1000, **whole),
        picture(400, 800, 2000, crop=[0.5, 0.7, 0.5], zoom_to=1.4, punch=0.08),
        picture(800, 1200, 3000, crop=[0.5, 0.5, 0.6], zoom_to=0.5),     # back to its full width
        picture(1200, 1600, 4000, crop=[0.5, 1, 0.55], zoom_to=2),       # until it fills the screen
        picture(1600, 2000, 0, stack=[{"from": 5000, "share": 0.5, **whole},
                                      {"from": 6000, "share": 0.5, "crop": [0.5, 0.3, 0.7]}]))
    out = str(tmp_path / "clip.mp4")
    await render_timeline(raw, source=numbered, out_path=out, own_cameras=True)
    frames = await frames_of(out)
    for n in range(len(raw["pictures"])):
        shown(raw, frames, n)

    def column(n: int, x: int, *rows: int) -> list[int]:
        return [frames[n][y * 1080 + x] for y in range(*rows)]

    # As wide as the screen, 608 pixels high: 0.45 of the light above it and under it.
    for x in (3, 1076):
        assert column(0, x, 640, 673, 32) == pytest.approx([53, 117], abs=3)
        assert column(0, x, 1247, 1280, 32) == pytest.approx([117, 53], abs=3)
    assert min(column(29, 3, 700, 1220)) > 110 and max(column(29, 3, 0, 600)) < 60
    assert min(column(39, 3, 0, 1920)) > 110
    # The blocks are behind the end of the picture too: they are seen, and have no edge.
    ground = column(30, 500, 1066, 1900)
    assert max(ground) - min(ground) > 15
    assert max(abs(one - other) for one, other in pairwise(ground)) <= 4


async def test_what_lies_under_the_texts_is_what_the_clip_shows(numbered, tmp_path):
    """After the frame, the colours and the light, and on every picture. Nothing is known of a
    tape that runs back."""
    line = read_timeline(clip(
        2000, picture(0, 480, 1000, zoom_to=1.4), picture(480, 1000, 3000, look="bw", punch=0.1),
        picture(1000, 1480, 7000, stack=STACK, enter="flash"), picture(1480, 2000, 5000),
        rewinds=[{"at": 1480, "until": 1800, "to": 200}]))
    pieces, _ = await _pictures(line, await read_source(numbered, ffprobe_bin="ffprobe"),
                                str(tmp_path), ffmpeg_bin="ffmpeg")
    frames = [frame for file, _ in pieces for frame in await frames_of(file)]
    assert len(frames) == 50
    tape = [n for n in range(50) if ground(pieces, n) is None]
    assert tape == [*range(37, 45)]
    first = 0
    for _, count in pieces:
        for n in range(first, first + count):
            copied = n - (n - first) % 5
            if n not in tape:
                small = Image.frombytes("L", (1080, 1920), frames[copied]).resize(
                    (270, 480), Image.Resampling.BOX)
                apart = ImageChops.difference(small, ground(pieces, n))
                assert apart.getextrema()[1] <= 6, n
        first += count


async def test_words_over_something_printed_are_set_apart_and_only_there(tmp_path):
    """The left of a jumper has stripes, and its right none."""
    source = make_source(tmp_path / "striped.mp4", seconds=4,
                         background="if(lt(X,300),if(lt(mod(X+Y,8),3),180,50),110)")
    raw = clip(800, picture(0, 400, 1000, crop=[0.2, 0.5, 1]),
               picture(400, 800, 1000, crop=[0.8, 0.5, 1]),
               captions=[{"at": at, "until": at + 400, "text": "lit", "y": 1370, "size": 204}
                         for at in (0, 400)])
    out = str(tmp_path / "clip.mp4")
    await render_timeline(raw, source=source, out_path=out)
    frames = await frames_of(out)

    def beside_the_first_letter(frame: bytes) -> int:
        """How dark it is at least, right on its left: its shadow falls on the right."""
        rows = [frame[y * 1080:(y + 1) * 1080] for y in range(1330, 1400, 3)]
        starts = [next(x for x in range(300, 780) if min(row[x:x + 8]) > 235) for row in rows]
        assert max(starts) - min(starts) <= 3
        return max(min(row[x - 7:x]) for row, x in zip(rows, starts, strict=True))

    assert beside_the_first_letter(frames[5]) < 40 < 60 < beside_the_first_letter(frames[15])


@pytest.mark.parametrize("own_cameras", [False, True])
async def test_a_clip_may_end_with_its_episode(tmp_path, own_cameras):
    """The last sentence of an episode is often the one that counts, and the pictures of a file
    often stop a few frames before its sound. The last one is held, over silence, and it is said."""
    source, out = str(tmp_path / "episode.mp4"), str(tmp_path / "clip.mp4")
    whole = make_source(tmp_path / "whole.mp4", thick=12)
    await ffmpeg("-i", whole, "-vf", "trim=end_frame=244", "-c:v", "libx264",
                 "-preset", "ultrafast", "-crf", "8", "-c:a", "copy", source)
    raw = clip(
        2400, picture(0, 1000, 1000), picture(1000, 2000, 9000),       # 225 to 249, of 243
        picture(2000, 2200, 9800), picture(2200, 2400, 9840, freeze=True),
        voice=[{"at": 0, "from": 7850, "to": 10_200}])
    done = await render_timeline(raw, source=source, out_path=out, own_cameras=own_cameras)
    frames, view = await frames_of(out), View(0, 0.5, 0.5, 1.0)
    seen = [number_on(frame, view=view)[0] for frame in frames]
    assert seen == [*range(25, 50), *range(225, 244), *[243] * 16]
    assert [(note["at_frame"], note["held_at_the_end_ms"]) for note in done.pictures] == [
        (25, 200), (50, 200), (55, 80)]


async def test_what_the_source_does_not_have_is_refused(numbered, tmp_path):
    out = tmp_path / "clip.mp4"
    late = clip(1000, picture(0, 1000, 9600), voice=[{"at": 0, "from": 9800, "to": 10800}])
    with pytest.raises(TimelineRefused) as error:
        await render_timeline(late, source=numbered, out_path=str(out))
    assert [(fault.code, fault.where) for fault in error.value.faults] == [
        ("after_the_end_of_the_source", "pictures[0]"),
        ("after_the_end_of_the_source", "voice[0]")]
    assert not list(tmp_path.iterdir())


def test_the_command_line_says_what_is_wrong(numbered, tmp_path, monkeypatch, capsys):
    (tmp_path / "clip.json").write_text(json.dumps(
        clip(400, picture(0, 400, 1000, look="sepia"))))
    monkeypatch.setattr("sys.argv", [
        "tracks", str(tmp_path / "clip.json"), numbered, str(tmp_path / "clip.mp4")])
    assert main() == 2
    assert "pictures[0].look: unknown_look" in capsys.readouterr().err
    assert not (tmp_path / "clip.mp4").exists()


def test_a_close_up_stays_inside_the_source():
    source = Source("", 3840, 2160, 10, "bt709")
    for cx, cy, zoom in ((0, 0, 1), (1, 1, 2.2), (0.5, 0, 3), (0.02, 0.98, 8)):
        x, y, wide, tall = frame_box(source, View(0, cx, cy, zoom), 1920)
        assert x >= 0 and y >= 0 and x + wide <= 3840 and y + tall <= 2160
        assert wide / tall == pytest.approx(1080 / 1920)
        assert tall == pytest.approx(2160 / zoom)


@pytest.mark.parametrize(("size", "widest"), [
    ((3840, 2160), 81 / 256), ((1440, 1080), 27 / 64), ((1080, 1080), 9 / 16), ((1080, 1920), 1)])
def test_a_frame_steps_back_to_the_full_width_of_the_source(size, widest):
    source = Source("", *size, 10, "bt709")
    for cy in (0, 0.5, 1):
        x, y, wide, tall = frame_box(source, View(0, 0.3, cy, 0.1), 1920)
        assert (x, wide) == (0, size[0]) and tall == pytest.approx(size[1] / widest)
        assert y <= 0 and y + tall >= size[1]
        assert -y / tall == pytest.approx(min(max(0.5 - cy * widest, 0), 1 - widest))
