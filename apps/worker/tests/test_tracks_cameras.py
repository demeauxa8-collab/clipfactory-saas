"""What a picture catches of the camera next to its own, on real renders of a source that cuts.

Its frames carry their number, and each of its cameras has its own ground: a frame of the clip says
by itself which instant it shows, so which camera.
"""

import random
import shutil
from itertools import accumulate

import pytest
from PIL import Image

from app.pipeline.tracks import read_timeline, render, render_timeline
from app.pipeline.tracks.cameras import Own, cuts_of, own_part
from app.pipeline.tracks.pictures import Seen
from tests.tracks_source import (
    PUNCH_FRAMES,
    clip,
    ffmpeg,
    frames_of,
    make_source,
    number_on,
    picture,
)

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)
A, B, C = ("110+50*sin(X/11)*sin(Y/13)", "120+60*sin((X+2*Y)/9)", "90+50*sin(Y/6)")
# Three cameras cut at 60, 100 and 104, then a dissolve from 150 to 162.
CAMERAS = [(0, 60), (60, 100), (100, 104), (104, 150), (162, 250)]
GROUND = (f"if(lt(N,60),{A},if(lt(N,100),{B},if(lt(N,104),{C},"
          f"({A})+(({B})-({A}))*clip((N-149)/13,0,1))))")


def ms(frame: int) -> int:
    return frame * 40


def camera(number: int) -> int | None:
    return next((n for n, (a, b) in enumerate(CAMERAS) if a <= number < b), None)


@pytest.fixture(scope="module")
def cut(tmp_path_factory) -> str:
    return make_source(tmp_path_factory.mktemp("cameras") / "cut.mp4", background=GROUND, thick=12)


async def numbers(raw, source, out, **options) -> tuple[list[list[int]], list, list[bytes]]:
    """What each view of each picture shows, frame by frame."""
    done = await render_timeline(raw, source=source, out_path=str(out), **options)
    frames, line, seen = await frames_of(str(out)), read_timeline(raw), []
    for item in line.pictures:
        tops = [0, round(1920 * item.views[0].share)]
        talls = [1920] if len(item.views) == 1 else [tops[1], 1920 - tops[1]]
        for view, top, tall in zip(item.views, tops, talls, strict=False):
            shown = []
            for k in range(item.frames):
                closer = 1 + (view.zoom_to - 1) * k / item.frames
                if k < PUNCH_FRAMES:
                    closer *= 1 + item.punch * (1 - k / PUNCH_FRAMES) ** 3
                shown.append(number_on(
                    frames[item.first + k], view=view, tall=tall, top=top, closer=closer)[0])
            seen.append(shown)
    return seen, done.pictures, frames


async def test_the_frames_of_another_camera_are_covered_and_nothing_else_moves(cut, tmp_path):
    raw = clip(
        ms(134),
        picture(0, ms(30), ms(34)),                                # 34 to 63: the cut is at 60
        picture(ms(30), ms(60), ms(56), punch=0.08),               # 56 to 85: asked too early
        picture(ms(60), ms(90), ms(65), zoom_to=1.2),              # 65 to 94: right
        picture(ms(90), ms(112), ms(142), zoom_to=1.2),            # into the dissolve
        picture(ms(112), ms(134), ms(92), mirror=True),            # 92 to 113: two cuts
    )
    asked, nothing, _ = await numbers(raw, cut, tmp_path / "as-asked.mp4")
    first, late, right, dissolve, twice = asked
    assert not nothing and {camera(n) for n in first} == {0, 1}
    shown, notes, frames = await numbers(raw, cut, tmp_path / "own.mp4", own_cameras=True)
    # The last three show the camera of the others; the first ones are exactly those asked.
    assert {camera(n) for n in shown[0]} == {0} and shown[0][:22] == first[:22]
    assert len(set(shown[0][-4:])) == 1
    assert shown[1] == [max(60, n) for n in late] and shown[1][0] == 60
    assert shown[2] == right
    # A dissolve is covered from where it starts, if that is not too long before the end.
    assert shown[3][:2] == dissolve[:2] and max(shown[3]) <= 150
    # The start is covered up to the second cut; that camera has the rest of the picture.
    assert {camera(n) for n in shown[4]} == {3} and shown[4][12:] == twice[12:]
    # A still under a move goes on moving, and the punch lands on the cut.
    still = [frames[90 + k] for k in (18, 19, 20, 21)]
    assert len(set(still)) == 4
    assert [note["at_frame"] for note in notes] == [0, 30, 90, 112]
    assert notes[1]["own_frames"] == [4, 30]


async def test_a_still_follows_the_picture_whose_edge_it_holds(cut, tmp_path):
    raw = clip(
        ms(60),
        picture(0, ms(22), ms(41)),                                          # 41 to 62
        picture(ms(22), ms(26), ms(62), freeze=True, zoom_to=1.05),          # its last frame
        picture(ms(26), ms(30), ms(97), freeze=True),                        # the next one's first
        picture(ms(30), ms(52), ms(97)),                                     # 97 to 118
        picture(ms(52), ms(56), ms(20), freeze=True),                        # nobody's
        picture(ms(56), ms(60), ms(153), freeze=True),                       # half of each
    )
    shown, notes, _ = await numbers(raw, cut, tmp_path / "stills.mp4", own_cameras=True)
    assert set(shown[1]) == {shown[0][-1]} and camera(shown[0][-1]) == 0
    assert set(shown[2]) == {shown[3][0]} == {104}
    assert set(shown[4]) == {20}
    assert len(set(shown[5])) == 1 and 147 <= shown[5][0] <= 150
    assert sum("now_from_ms" in note for note in notes) == 3


async def test_only_the_view_that_is_wrong_changes(cut, tmp_path):
    raw = clip(ms(25), picture(0, ms(25), ms(38), stack=[
        {"from": ms(38), "crop": [0.5, 0.5, 1], "share": 0.4},
        {"from": ms(65), "crop": [0.5, 0.5, 1.2], "share": 0.6}]))
    asked, _, _ = await numbers(raw, cut, tmp_path / "as-asked.mp4")
    shown, notes, _ = await numbers(raw, cut, tmp_path / "own.mp4", own_cameras=True)
    assert camera(asked[0][-1]) == 1 and {camera(n) for n in shown[0]} == {0}
    assert shown[1] == asked[1]
    assert [note["view"] for note in notes] == [0]


async def test_a_cut_the_viewer_has_time_to_see_is_left_alone_and_said(cut, tmp_path):
    raw = clip(ms(40), picture(0, ms(40), ms(40)))                           # 40 to 79
    asked, _, _ = await numbers(raw, cut, tmp_path / "as-asked.mp4")
    shown, notes, _ = await numbers(raw, cut, tmp_path / "own.mp4", own_cameras=True)
    assert shown == asked
    assert [cut["at"] for note in notes for cut in note["cuts_left_inside"]] == [20]


async def test_in_slow_motion_and_after_a_tape_too(cut, tmp_path):
    raw = clip(
        ms(75),
        picture(0, ms(30), ms(48), speed=0.5),                               # 48 to 62.5
        picture(ms(30), ms(75), ms(20)),                                     # 20 to 64
        rewinds=[{"at": ms(45), "until": ms(55), "to": 0}],
        voice=[{"at": 0, "from": 1000, "to": 1000 + ms(45)},
               {"at": ms(55), "from": 5000, "to": 5000 + ms(20)}])
    shown, notes, _ = await numbers(raw, cut, tmp_path / "own.mp4", own_cameras=True)
    assert {camera(n) for n in shown[0]} == {0}
    assert shown[0][:16] == [48 + k // 2 for k in range(16)]
    assert {camera(n) for k, n in enumerate(shown[1]) if not 15 <= k < 25} == {0}
    assert [note["at_frame"] for note in notes] == [0, 55]


async def test_a_clip_that_is_right_is_drawn_once_and_comes_out_the_same(
    cut, tmp_path, monkeypatch,
):
    drawn = []
    draw = render.draw_picture

    async def counted(source, piece, **options):
        drawn.append(piece.first)
        return await draw(source, piece, **options)

    monkeypatch.setattr(render, "draw_picture", counted)
    # From the very first frame of the file to the last one, and from one cut to the next.
    raw = clip(ms(96), picture(0, ms(20), 0), picture(ms(20), ms(60), ms(60), zoom_to=1.1),
               picture(ms(60), ms(61), ms(103)), picture(ms(61), ms(96), ms(215)))
    outs = [str(tmp_path / f"{n}.mp4") for n in range(2)]
    for out, own in zip(outs, (False, True), strict=True):
        assert not (await render_timeline(raw, source=cut, out_path=out, own_cameras=own)).pictures
    assert sorted(drawn) == sorted([0, 20, 60, 61] * 2)
    one, other = [await ffmpeg("-i", out, "-f", "md5", "-") for out in outs]
    assert one == other


def looked_at(*cameras: tuple[int, int], before: int = 0) -> Seen:
    """Copies of a view that goes through these cameras, each for so many frames."""
    grounds = [
        Image.effect_noise((15, 15), 90).resize((120, 120), Image.Resampling.BICUBIC)
        for _ in range(4)]
    copies = []
    for number, frames in cameras:
        for frame in range(frames):
            copy = grounds[number].copy()
            copy.paste(255 * (frame % 2), (0, 0, 8, 8))   # something moves
            copies.append(copy.tobytes())
    return Seen(b"".join(copies), before)


@pytest.mark.parametrize("cameras,dark,own,inside", [
    ([(0, 40)], 0, (0, 40), 0),
    ([(0, 3), (1, 15), (2, 40)], 0, (3, 58), 1),              # one is a mistake, one is a cut
    ([(0, 8), (1, 4), (2, 10)], 0, (12, 22), 0),              # the longest, not the first one
    ([(0, 9), (1, 9)], 0, (0, 9), 0),
    ([(0, 12), (1, 18)], 0, (0, 30), 1),
    ([(0, 12), (1, 18)], 15, (0, 12), 0),                     # three frames of it are seen
    ([(0, 5), (1, 25)], 30, (0, 30), 0),                      # nobody sees any of it
    ([(0, 10), (1, 10), (2, 10), (3, 11)], 0, (0, 41), 3),    # the episode goes fast by itself
])
def test_the_camera_of_a_picture_is_the_one_it_shows_the_longest(cameras, dark, own, inside):
    frames = sum(count for _, count in cameras)
    light = [1.0] * (frames - dark) + [0.0] * dark
    found = own_part(looked_at(*cameras), light, fps=25)
    assert (found.first, found.last, len(found.inside)) == (*own, inside)
    assert all(cut.alike < 0.5 for cut in found.inside)


def test_a_ground_that_never_moves_has_no_neighbours():
    # A slide, or a black: every copy is the same, and there is nothing to compare.
    seen = Seen(bytes([90]) * 14_400 * 54, before=12)
    assert own_part(seen, [1.0] * 30, fps=25) == Own(0, 30)


@pytest.mark.parametrize("moves,cuts", [
    ([0] * 12 + [14] + [0] * 12, 1),                            # the same face, a jump cut
    ([1] * 9 + [14] + [1] * 9, 1),                              # in front of a room that drifts
    ([0] * 12 + [9] * 14, 0),                                   # a camera turned all at once
    ([1] * 10 + [9, 5, 7, 12, 4, 8, 11, 3] + [1] * 10, 0),      # held in a hand that moves
    ([1] * 30, 0),                                              # a room that slides behind her
])
def test_what_moves_in_front_of_one_camera_is_not_a_cut(moves, cuts):
    """Somebody still, before a room that goes left by so many points at each frame."""
    drawn = random.Random(5).randbytes(30 * 7)
    room = Image.frombytes("L", (30, 7), drawn).resize((600, 120), Image.Resampling.BICUBIC)
    copies = []
    for left in accumulate(moves, initial=0):
        copy = room.crop((left, 0, left + 120, 120))
        copy.paste(200, (35, 25, 85, 120))
        copies.append(copy.tobytes())
    assert len(cuts_of(Seen(b"".join(copies), 0))[0]) == cuts
