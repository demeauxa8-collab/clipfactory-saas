"""The vertical frames of a person (pipeline/shot_frames.py): the whole head stays in, at
every size, wherever it sits and however close the camera is."""

import random

import pytest

from app.pipeline.shot_frames import (
    SIZES,
    Extent,
    Head,
    Picture,
    closest,
    exits,
    frames,
    parts,
    titled,
)

FULL_HD = Picture(16 / 9, 1080)


def head(ms, x, *, eyes=0.35, tall=0.35, aside=0.0):
    """A head seen from the front. ``aside``: how much of its back shows on the right."""
    half = tall * 0.36 / (16 / 9)
    return Head(ms, x - half, x + half * (1 + aside), eyes - 0.42 * tall, eyes - 0.2 * tall,
                eyes, eyes + 0.58 * tall, (x - 0.8 * half, x + 0.8 * half))


def still(x, *, lasts=4000, **kwargs):
    return [head(ms, x, **kwargs) for ms in range(0, lasts, 160)]


def seen(crop, picture, value, axis):
    """Where a place of the source falls in the frame, 0 to 1."""
    cx, cy, zoom = crop
    centre, size = (cx, picture.width / zoom) if axis == "x" else (cy, 1 / zoom)
    return (value - centre) / size + 0.5


@pytest.mark.parametrize("height", [720, 1080, 2160])
def test_no_frame_cuts_a_head(height):
    picture = Picture(16 / 9, height)
    draw = random.Random(23)
    for _ in range(300):
        tall = draw.uniform(0.1, 0.62)
        eyes = draw.uniform(0.42 * tall + 0.02, 0.55)
        heads = still(draw.uniform(0.2, 0.8), eyes=eyes, tall=tall, aside=draw.uniform(0, 1))
        extent = Extent.of(heads)
        for name, crop in (*frames(extent, picture).items(), ("titled", titled(extent, picture))):
            inside = [seen(crop, picture, side, "x") for side in heads[0].face]
            assert -1e-3 <= min(inside) and max(inside) <= 1.001, name
            assert seen(crop, picture, heads[0].crown, "y") >= -1e-3, name
            # Above the captions, unless the camera itself is too close or too low for that.
            assert seen(crop, picture, heads[0].chin, "y") <= max(0.71, heads[0].chin) + 1e-3, name


def test_the_three_sizes_do_not_look_the_same():
    crops = frames(Extent.of(still(0.5, tall=0.3)), FULL_HD)
    zooms = [crops[size][2] for size in SIZES]
    assert zooms[1] >= 1.11 * zooms[0] and zooms[2] >= 1.11 * zooms[1]


def test_a_small_face_is_not_enlarged_into_a_blur():
    extent = Extent.of(still(0.3, tall=0.12))
    assert frames(extent, Picture(16 / 9, 720))["close"][2] == pytest.approx(1.988, abs=0.01)
    assert frames(extent, FULL_HD)["close"][2] == pytest.approx(2.98, abs=0.01)


def test_the_eyes_go_under_a_title():
    for tall in (0.2, 0.35, 0.45):
        heads = still(0.5, tall=tall, eyes=0.4)
        crop = titled(Extent.of(heads), FULL_HD)
        assert seen(crop, FULL_HD, 0.4, "y") >= 0.4


def test_an_editor_may_come_closer_until_the_head_touches_an_edge():
    heads = still(0.5, tall=0.3)
    extent = Extent.of(heads)
    crop = frames(extent, FULL_HD)["wide"]
    most = closest(extent, crop, FULL_HD)
    assert most > crop[2]
    edge = (crop[0], crop[1], most)
    assert seen(edge, FULL_HD, heads[0].crown, "y") >= -1e-3
    assert min(seen(edge, FULL_HD, side, "x") for side in heads[0].face) >= -1e-3


def test_a_logo_in_a_corner_is_left_out():
    logo = (0.62, 0.02, 0.72, 0.1)
    plain = frames(Extent.of(still(0.5, eyes=0.4)), FULL_HD)["wide"]
    clean = frames(Extent.of(still(0.5, eyes=0.4)), Picture(16 / 9, 1080, (logo,)))["wide"]
    assert seen(plain, FULL_HD, logo[0], "x") < 1 and seen(plain, FULL_HD, logo[3], "y") > 0
    assert seen(clean, FULL_HD, logo[0], "x") >= 1 or seen(clean, FULL_HD, logo[3], "y") <= 0


def test_it_says_when_a_face_leaves_its_frame():
    heads = [head(ms, 0.5 if not 2000 <= ms < 2600 else 0.75) for ms in range(0, 5000, 40)]
    crop = frames(Extent.of(still(0.5)), FULL_HD)["close"]
    assert exits(heads, crop, FULL_HD) == [(2000, 2600)]
    assert exits(still(0.5), crop, FULL_HD) == []


def test_somebody_who_moves_to_another_chair_gets_two_parts():
    heads = [head(ms, 0.35 if ms < 9000 else 0.6) for ms in range(0, 20_000, 160)]
    pieces = parts(heads, 0, 20_000)
    assert len(pieces) == 2
    assert pieces[0][0] == 0 and pieces[-1][1] == 20_000
    assert pieces[0][1] == pytest.approx(9000, abs=350)


def test_somebody_who_only_nods_stays_in_one_part():
    draw = random.Random(7)
    heads = [head(ms, 0.5 + draw.uniform(-0.01, 0.01)) for ms in range(0, 20_000, 160)]
    assert parts(heads, 0, 20_000) == [(0, 20_000)]
