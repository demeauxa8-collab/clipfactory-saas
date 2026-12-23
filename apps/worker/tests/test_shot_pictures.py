"""Which frames of an edited episode belong to a shot (shot_pictures.py)."""

from __future__ import annotations

import pytest
from PIL import Image, ImageChops, ImageFilter

from app.pipeline.edl_render import COMPARED_SIDE
from app.pipeline.shot_pictures import _mixes, own_frames, own_window, source_cuts

STILL = 1.0  # what a talking head changes from one frame to the next, out of 100


def seen(count: int, changes: dict[int, float], *, usual: float = STILL) -> list[float]:
    return [0.0, *(changes.get(index, usual) for index in range(1, count))]


def own(steps, *, mixes=(), first_word=3, last_word=None, held=0):
    count = len(steps)
    return own_frames(
        source_cuts(steps, mixes), steps, count=count, first_word=first_word,
        last_word=count - 12 if last_word is None else last_word, fps=30, held=held)


@pytest.mark.parametrize("changes,first,end", [
    ({}, 0, None),
    ({2: 30.0}, 3, None),  # the end of the picture before
    ({88: 12.0}, 0, 87),
    ({88: 6.5}, 0, 87),  # the same face, after a jump cut
    ({88: 5.5}, 0, None),  # a gesture
    ({1: 9.0, 5: 30.0, 88: 40.0}, 6, 87),
    ({40: 30.0}, 0, None),  # long enough to be seen: the editor's business
])
def test_a_shot_keeps_the_frames_between_the_cuts_of_the_source(changes, first, end):
    assert own(seen(90, changes)) == (first, end)


def test_everything_after_the_last_word_may_be_covered():
    # The word stops at 78; the next chapter opens at 80, and cuts again.
    assert own(seen(90, {80: 30.0, 86: 20.0}), last_word=78)[1] <= 79
    # Said until the end, the same cut is the editor's.
    assert own(seen(90, {80: 30.0}), last_word=90) == (0, None)


def test_a_film_burn_is_covered_from_its_first_frame():
    # Measured on a real one, 25 frames per second in 30: the word ends at frame 54, the
    # light leaks in at 53, the title card of the next chapter comes at 60.
    steps = seen(66, {
        44: 3, 45: 0, 46: 3, 47: 2, 48: 3, 49: 4, 50: 5, 51: 0, 52: 4, 53: 13, 54: 34, 55: 13,
        56: 17, 57: 0, 58: 37, 59: 17, 60: 2, 61: 0, 62: 0, 63: 0, 64: 0, 65: 0}, usual=2.0)
    first, end = own(steps, last_word=54)
    # The still is taken before the head turns and the eyes close, at 48.
    assert (first, end) == (0, 48)


def test_a_zoom_transition_is_covered_from_where_it_starts_to_race():
    ramp = {80: 3.0, 81: 5.0, 82: 7.0, 83: 10.0, 84: 14.0, 85: 20.0, 86: 30.0}
    cut = source_cuts(seen(90, ramp), ())[0]
    assert cut.start == 82 and cut.at == 85


def test_a_camera_thrown_around_is_not_a_cut():
    # 25 frames per second in 30: one frame in six is doubled, the next one is no jump.
    pan = [0.0 if index % 6 == 0 else min(9.0, 0.6 * index) for index in range(60)]
    assert source_cuts(pan, ()) == []


def test_a_picture_that_does_not_move_is_cut_too():
    # A slide, a screen: nothing changes but on the cut.
    assert own(seen(90, {2: 20.0, 87: 20.0}, usual=0.0)) == (3, 86)


def test_a_dissolve_never_jumps_and_is_seen():
    # Around each of its frames the picture changes, and the frame is in the middle.
    mixes = [(6.0, 0.3) if 80 <= index < 90 else (0.4, 1.0) for index in range(100)]
    first, end = own(seen(100, {}), mixes=mixes, last_word=84)
    assert first == 0 and end <= 78


def landscape(seed: int) -> Image.Image:
    noise = Image.effect_noise((COMPARED_SIDE // 8, COMPARED_SIDE // 8), 60)
    big = noise.resize((COMPARED_SIDE, COMPARED_SIDE), Image.Resampling.BICUBIC)
    return ImageChops.offset(big.filter(ImageFilter.GaussianBlur(2)), seed)


@pytest.mark.parametrize("after,mixed", [
    (lambda one: landscape(1), True),  # a dissolve
    (lambda one: Image.new("L", one.size, 16), True),  # a fade to black
    (lambda one: one.point(lambda v: v * 0.7), False),  # the car goes under a bridge
])
def test_the_light_that_changes_is_not_a_transition(after, mixed):
    one = landscape(0)
    other = after(one)
    frames = [one] * 10 + [Image.blend(one, other, i / 12) for i in range(1, 12)] + [other] * 10
    mixes = _mixes(b"".join(frame.tobytes() for frame in frames))
    assert any(change >= 2 and residue < 0.5 for change, residue in mixes) == mixed


def test_a_very_short_shot_keeps_its_longest_picture():
    for cut in range(1, 12):
        steps = seen(12, {cut: 20.0})
        first, end = own(steps, first_word=0, last_word=12)
        end = 12 if end is None else end
        assert 0 <= first < end <= 12
        assert not first <= cut < end - 1 and (first > cut) == (cut <= 6)


def test_a_suspended_second_does_not_freeze_a_blink():
    blink = {80: 3.0, 81: 3.0, 82: 1.0, 83: 3.0, 87: 2.5, 88: 3.0, 89: 3.0}
    steps = seen(90, blink)
    assert own(steps, last_word=78, held=20) == (0, 86)
    assert own(steps, last_word=78) == (0, None)  # nothing is held
    assert own(steps, last_word=90, held=20) == (0, None)  # never on a moving mouth


@pytest.mark.parametrize("missing,changes,shown", [
    (1, {}, (0, 89)),
    (6, {}, (0, 84)),
    (6, {82: 30.0}, (0, 81)),        # it was already covered from there
    (6, {2: 30.0}, (3, 84)),
    (6, {80: 3.0, 81: 1.0, 82: 3.0, 83: 3.0}, (0, 82)),  # not on a blink
])
def test_the_last_picture_is_held_when_a_file_has_none_until_its_end(missing, changes, shown):
    # Its sound goes on: of the 90 pictures of the shot, the last ones do not exist.
    steps = seen(90 - missing, changes)
    assert own_frames(source_cuts(steps, []), steps, count=90, first_word=3, last_word=88,
                      fps=30) == shown


def test_the_missing_pictures_are_covered_even_when_the_others_are_a_transition():
    steps = seen(6, {5: 20.0})
    assert own_frames(source_cuts(steps, []), steps, count=12, first_word=0, last_word=12,
                      fps=30) == (0, 6)


@pytest.mark.parametrize("changes,shown", [
    ({}, (40, 80)),
    ({70: 30.0}, (29, 69)),  # it goes back inside the picture asked for
    ({43: 30.0}, (44, 84)),  # asked a moment too early: the next picture
    ({30: 30.0, 70: 30.0}, (31, 69)),  # shorter than the cutaway
    ({30: 30.0, 70: 30.0, 75: 30.0}, (31, 69)),
])
def test_a_cutaway_stays_inside_one_picture(changes, shown):
    cuts = source_cuts(seen(92, changes), ())
    assert own_window(cuts, asked=40, frames=40, count=92, fps=30) == shown
