"""The gestures of a clip editor, each asked with one field, read back frame by frame."""

import shutil

import pytest

from app.pipeline.tracks import render_timeline
from app.pipeline.tracks.lettering import width
from app.pipeline.tracks.texts import _CARD_LEFT, _CARD_WIDE, card_layout
from app.pipeline.tracks.voice import decibels, power
from tests.tracks_source import clip, frames_of, make_source, picture, shown, sound_of

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)

WIDTH, HEIGHT = 1080, 1920


@pytest.fixture(scope="module")
def numbered(tmp_path_factory) -> str:
    return make_source(tmp_path_factory.mktemp("tracks") / "numbered.mp4")


async def drawn(raw, source, tmp_path):
    out = str(tmp_path / "clip.mp4")
    done = await render_timeline(raw, source=source, out_path=out)
    frames = await frames_of(out)
    assert len(frames) == round(raw["duration"] * raw["fps"] / 1000)
    return done, frames


def ink(frame: bytes, floor: int = 200) -> tuple[int, int, int, int, int]:
    """How much is written on a frame, and the box around it: count, left, right, top, bottom."""
    rows = [(y, frame[y * WIDTH:(y + 1) * WIDTH]) for y in range(0, HEIGHT, 4)]
    found = [(x, y) for y, row in rows if max(row) > floor
             for x in range(0, WIDTH, 2) if row[x] > floor]
    if not found:
        return 0, 0, 0, 0, 0
    columns, lines = [x for x, _ in found], [y for _, y in found]
    return len(found), min(columns), max(columns), min(lines), max(lines)


def corner(frame: bytes) -> float:
    """The light of the picture itself, where nothing is ever written."""
    block = [frame[y * WIDTH + x] for y in range(1700, 1760, 6) for x in range(40, 100, 6)]
    return sum(block) / len(block)


# --- card: a sentence alone on the screen -------------------------------------


async def test_a_card_says_its_words_on_black_then_gives_the_picture_back(numbered, tmp_path):
    words = [{"at": 200, "text": "une"}, {"at": 400, "text": "phrase"}, {"at": 640, "text": "dure"}]
    raw = clip(
        1000, picture(0, 1000, 1000),
        captions=[{"at": 0, "until": 1000, "text": "mot", "y": 1240, "size": 78, "style": "word"}],
        cards=[{"at": 200, "until": 800, "words": words}])
    _, frames = await drawn(raw, numbered, tmp_path)
    assert corner(frames[4]) > 90 and corner(frames[20]) > 90
    assert all(corner(frame) <= 17 for frame in frames[5:20])
    # One word, two words, three: each on its own frame, and none of them moves.
    written = [ink(frame) for frame in frames[5:20]]
    amounts = [count for count, *_ in written]
    assert len({amounts[n] // 20 for n in range(5)}) <= 2
    assert amounts[4] < amounts[5] and amounts[10] < amounts[11] == amounts[14]
    first = [n for n in range(0, WIDTH * HEIGHT, 7) if frames[5][n] > 230]
    assert first and all(min(frames[n][spot] for spot in first) > 150 for n in range(6, 20))
    # Everything around the card is untouched.
    shown(raw | {"pictures": [picture(0, 200, 1000), picture(200, 1000, 1200)]}, frames, 0)


async def test_a_card_over_a_face_leaves_it_in_the_dark(numbered, tmp_path):
    raw = clip(1000, picture(0, 1000, 1000),
               cards=[{"at": 200, "until": 800, "on": "face",
                       "words": [{"at": 200, "text": "dur"}]}])
    _, frames = await drawn(raw, numbered, tmp_path)
    light = [corner(frame) for frame in frames]
    assert light[4] == pytest.approx(light[20], abs=2)
    assert light[4] > light[5] > light[6] == pytest.approx(light[19], abs=2)
    assert 20 < light[6] < 0.5 * light[4]


@pytest.mark.parametrize("words", [
    ("non",), ("je", "ne", "sais", "pas"), ("anticonstitutionnellement",),
    tuple("on ne lui a jamais dit pourquoi elle est partie ce soir là sans un mot".split()),
])
def test_a_card_is_large_and_stays_clear_of_the_buttons(words):
    rows, size = card_layout(words)
    assert [word for row in rows for word in row] == list(words)
    assert size >= 64
    assert max(width(" ".join(row), "bold", size) for row in rows) <= _CARD_WIDE * 1.05
    assert _CARD_LEFT + _CARD_WIDE <= 960


# --- black: the voice alone, just before the word that hurts -------------------


async def test_a_black_puts_the_picture_out_and_leaves_the_voice(numbered, tmp_path):
    raw = clip(
        1200, picture(0, 720, 1000), picture(720, 1200, 5000, punch=0.08),
        bands=[{"at": 0, "until": 1200, "text": "une bande", "y": 430, "bare": False}],
        captions=[{"at": 0, "until": 1200, "text": "mot", "y": 1240, "size": 78, "style": "word"}],
        blacks=[{"at": 320, "until": 720}])
    done, frames = await drawn(raw, numbered, tmp_path)
    for n, frame in enumerate(frames):
        if 8 <= n < 18:
            assert max(frame[::97]) <= 20, n       # not a letter, not a grey
        else:
            assert corner(frame) > 90 and ink(frame)[0] > 100, n
    # The picture comes back on its own time, not where the light went out.
    shown(raw, frames, 1)
    # The beep of the source at 1.5 s is in the dark: it is heard all the same.
    samples = await sound_of(done.path)
    beep, before = (decibels(power(samples[ms * 48:(ms + 40) * 48])) for ms in (510, 400))
    assert beep > -20 > -40 > before


# --- mirror and tone: one person who plays two ---------------------------------


async def test_a_mirrored_view_is_the_same_picture_the_other_way_round(numbered, tmp_path):
    crop = [0.45, 0.5, 1.1]    # off centre: a frame taken on the wrong side would show
    raw = clip(
        1600,
        picture(0, 400, 1000, crop=crop), picture(400, 800, 1000, crop=crop, mirror=True),
        picture(800, 1200, 1000, crop=crop, mirror=True, punch=0.1, zoom_to=1.08),
        picture(1200, 1600, 1000, stack=[
            {"from": 1000, "crop": crop, "share": 0.5},
            {"from": 1000, "crop": crop, "share": 0.5, "mirror": True}]))
    _, frames = await drawn(raw, numbered, tmp_path)
    for n in range(4):
        shown(raw, frames, n)
    # Pixel for pixel, but for what the last pass loses.
    plain, turned = frames[5], frames[15]
    rows = range(600, 1300, 50)
    apart = [abs(plain[y * WIDTH + x] - turned[y * WIDTH + WIDTH - 1 - x])
             for y in rows for x in range(0, WIDTH, 5)]
    assert sum(apart) / len(apart) < 1.5
    assert sum(abs(plain[y * WIDTH + x] - turned[y * WIDTH + x])
               for y in rows for x in range(0, WIDTH, 5)) / len(apart) > 10
