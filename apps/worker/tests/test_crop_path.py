"""How the 9:16 crop goes after a face (pipeline/crop_path.py): calm, and never late."""

import math
from itertools import pairwise

import pytest

from app.pipeline.crop_path import TICK_MS, Tick, center_at, follow, glides

CROP = 9 / 16 / (16 / 9)  # a 9:16 crop of a 16:9 picture
REACH = 0.3 * CROP  # a face this far from the middle has an eye near the edge


def ticks(*faces, cuts=()):
    return [
        Tick(index * TICK_MS, face, cut=index in cuts, **(
            {} if face is None else {"low": face - REACH, "high": face + REACH}
        ))
        for index, face in enumerate(faces)
    ]


def way(*faces, cuts=()):
    """The centre of the crop at each tick, and where it jumped."""
    seen = ticks(*faces, cuts=cuts)
    stretches = follow(seen, crop_width=CROP)
    ends = [first for first, _ in stretches[1:]] + [len(seen)]
    centers = [
        center_at(keys, tick.ms)
        for (first, keys), end in zip(stretches, ends, strict=True) for tick in seen[first:end]
    ]
    return centers, [first for first, _ in stretches[1:]], [keys for _, keys in stretches]


def assert_held(centers, faces):
    """Both eyes in the picture, at every tick where somebody is seen."""
    late = [index for index, (center, face) in enumerate(zip(centers, faces, strict=True))
            if face is not None and abs(center - face) > REACH + 1e-6]
    assert late == []


def widths_per_second(centers):
    return [(after - before) / CROP * 1000 / TICK_MS for before, after in pairwise(centers)]


def test_a_face_that_nods_and_sways_leaves_the_crop_perfectly_still():
    faces = [0.45 + 0.025 * math.sin(index / 2) + 0.004 * (-1) ** index for index in range(60)]
    centers, jumps, (keys,) = way(*faces)
    assert len(keys) == 1 and jumps == []
    assert centers[0] == pytest.approx(0.45, abs=0.01)


def test_a_speaker_who_moves_to_another_seat_is_followed_once():
    walk = [0.30 + 0.25 * index / 8 for index in range(9)]
    faces = [0.30] * 24 + walk + [0.55] * 24
    centers, jumps, _ = way(*faces)
    assert jumps == []
    assert_held(centers, faces)
    # One way only, from rest to rest: no overshoot, no correction afterwards.
    assert all(after >= before - 1e-9 for before, after in pairwise(centers))
    assert centers[0] == pytest.approx(0.30, abs=0.1 * CROP)
    assert centers[-1] == pytest.approx(0.55, abs=0.1 * CROP)
    assert centers[:12] == [centers[0]] * 12 and centers[-12:] == [centers[-1]] * 12
    # It leaves before the face does, as somebody who knows: an operator cannot.
    assert centers[24] > centers[0]
    # Slowly, and without a jolt at either end.
    speeds = [0.0, *widths_per_second(centers), 0.0]
    assert max(speeds) < 0.5
    assert max(abs(after - before) for before, after in pairwise(speeds)) < 0.12


def test_somebody_who_walks_is_walked_with():
    faces = [0.20 + 0.01 * index for index in range(60)]
    centers, _, _ = way(*faces)
    assert_held(centers, faces)
    speeds = widths_per_second(centers)[6:-6]
    # The pace of the walk, without a stop and go.
    assert min(speeds) > 0.6 * 0.06 / CROP and max(speeds) < 1.4 * 0.06 / CROP


def test_the_crop_never_goes_faster_than_a_calm_operator():
    # Without a cut to jump with, even a face that leaps is reached by a glide.
    centers, jumps, _ = way(*[0.2] * 12, *[0.8] * 24)
    assert jumps == []
    assert centers[-1] == pytest.approx(0.8, abs=0.1 * CROP)
    assert max(map(abs, widths_per_second(centers))) <= 0.8 + 1e-6


def test_it_jumps_on_a_cut_of_the_source_and_stands_still_on_both_sides():
    centers, jumps, spans = way(*[0.25] * 18, *[0.70] * 18, cuts=(18,))
    assert jumps == [18]
    assert [len(keys) for keys in spans] == [1, 1]
    assert centers[17] == pytest.approx(0.25, abs=0.01)
    assert centers[18] == pytest.approx(0.70, abs=0.01)


def test_a_cut_that_leaves_the_face_where_it_is_does_not_move_the_crop():
    _, jumps, (keys,) = way(*[0.45] * 18, *[0.46] * 18, cuts=(18,))
    assert jumps == [] and len(keys) == 1


def test_a_speaker_out_of_sight_is_waited_for():
    faces = [0.30] * 12 + [None] * 12 + [0.32] * 12
    _, jumps, (keys,) = way(*faces)
    assert len(keys) == 1 and jumps == []


def test_the_crop_stays_inside_the_picture():
    centers, _, _ = way(*[0.02] * 12, *[0.98] * 12, cuts=(12,))
    assert centers[0] == pytest.approx(CROP / 2) and centers[-1] == pytest.approx(1 - CROP / 2)


def test_a_picture_as_narrow_as_the_crop_has_nowhere_to_go():
    assert follow(ticks(0.2, 0.8), crop_width=1.0) == [(0, [(0.0, 0.5)])]
    assert follow([], crop_width=CROP) == []


def test_the_curve_goes_through_its_keys_and_never_beyond():
    keys = [(0, 0.30), (1000, 0.30), (1200, 0.34), (1300, 0.50), (1500, 0.50), (2600, 0.42)]
    curve = glides(keys)
    assert [piece.at(ms / 1000) for piece, (ms, _) in zip(curve, keys, strict=True)] == (
        pytest.approx([center for _, center in keys]))
    for (start, before), (end, after) in pairwise(keys):
        inside = [center_at(keys, start + (end - start) * step / 50) for step in range(51)]
        assert min(before, after) - 1e-9 <= min(inside)
        assert max(inside) <= max(before, after) + 1e-9
    assert center_at(keys, 500) == 0.30  # a hold is a hold
    assert center_at(keys, -900) == 0.30 and center_at(keys, 9000) == pytest.approx(0.42)
