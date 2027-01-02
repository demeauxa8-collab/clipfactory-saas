"""A wrong description is refused with its reason and its place, before anything is decoded."""

import copy
import random

import pytest
from PIL import Image, ImageFilter

from app.pipeline.tracks import TimelineRefused, read_timeline
from app.pipeline.tracks.lettering import widened
from tests.tracks_source import clip, picture

GOOD = clip(
    2000, picture(0, 900, 1000, zoom_to=1.08, punch=0.06), picture(900, 2000, 5000),
    bands=[{"at": 0, "until": 900, "text": "une ligne\nune autre 👀", "y": 430, "bare": False}],
    captions=[{"at": 120, "until": 400, "text": "mot", "y": 1240, "size": 78, "style": "word"}],
    sounds=[{"at": 900, "kind": "impact", "gain_db": -11}], music=None)


def refused(change) -> list[tuple[str, str]]:
    raw = copy.deepcopy(GOOD)
    change(raw)
    with pytest.raises(TimelineRefused) as error:
        read_timeline(raw)
    return [(fault.code, fault.where) for fault in error.value.faults]


def test_a_good_description_becomes_frames():
    line = read_timeline(GOOD)
    assert (line.fps, line.frames, line.duration_ms) == (25, 50, 2000)
    # 900 ms is frame 22.5: the picture that leaves and the one that comes agree on 23.
    assert [(p.first, p.last) for p in line.pictures] == [(0, 23), (23, 50)]
    assert (line.bands[0].first, line.bands[0].last) == (0, 23)
    assert line.voice[0].until_ms == 2000


def put(path: str, value):
    """Changes one field: put("pictures.1.crop", ...)."""
    def change(raw):
        *way, last = path.split(".")
        for step in way:
            raw = raw[int(step) if step.isdigit() else step]
        raw[int(last) if last.isdigit() else last] = value
    return change


def tune(*spans):
    """The pieces of a music: when each starts, and the part of the file it plays."""
    return {"file": "song.mp3", "pieces": [
        {"at": at, "from": start, "to": end, "under_db": 20, "alone_db": 10, "thin": False}
        for at, start, end in spans]}


@pytest.mark.parametrize(("change", "code", "where"), [
    (put("pictures.1.at", 1000), "hole_between_pictures", "pictures[1]"),
    (put("pictures.1.at", 800), "two_pictures_at_once", "pictures[1]"),
    (put("pictures.1.until", 1900), "the_last_picture_stops_early", "pictures[1]"),
    (put("pictures.1.until", 2100), "after_the_end_of_the_clip", "pictures[1]"),
    (put("pictures.1.until", 900), "ends_before_it_starts", "pictures[1]"),
    (put("pictures.0.crop", [0.5, 0.5]), "crop_not_three_numbers", "pictures[0].crop"),
    (put("pictures.0.crop", [0.5, 1.5, 1]), "crop_outside_the_picture", "pictures[0].crop"),
    (put("pictures.0.speed", 0), "out_of_bounds", "pictures[0].speed"),
    (put("pictures.0.speed", float("nan")), "not_a_number", "pictures[0].speed"),
    (put("pictures.0.from", "12"), "not_a_number", "pictures[0].from"),
    (put("pictures.0.freeze", 1), "not_a_yes_or_no", "pictures[0].freeze"),
    (put("pictures.0.look", "sepia"), "unknown_look", "pictures[0].look"),
    (put("pictures.0.enter", "spin"), "unknown_enter", "pictures[0].enter"),
    (put("pictures.0.zoomto", 1.1), "unknown_field", "pictures[0].zoomto"),
    (put("pictures.0.faces", [[0, 0.4, 0.3, 0.5]]), "not_a_face", "pictures[0].faces"),
    (put("pictures.0.faces", [[0, 0.3, 0.5]]), "not_a_face", "pictures[0].faces"),
    (put("pictures.0.faces", [[0, 0.3, 0.4, 1.5]]), "not_a_face", "pictures[0].faces"),
    (put("pictures.0.faces", [[-40, 0.3, 0.4, 0.5]]), "not_a_face", "pictures[0].faces"),
    (put("pictures.0.faces", {"0": 0.3}), "not_a_face", "pictures[0].faces"),
    (put("pictures.0.stack", [picture(0, 0, 0)]), "unknown_field", "pictures[0].stack[0].at"),
    (put("pictures", []), "no_picture", "pictures"),
    (put("voice", []), "no_voice", "voice"),
    (put("voice.0.to", 500), "ends_before_it_starts", "voice[0]"),
    (put("voice.0.to", 3500), "after_the_end_of_the_clip", "voice[0]"),
    (put("bands.0.text", " "), "text_empty", "bands[0].text"),
    (put("captions.0.text", "a" * 81), "text_too_long", "captions[0].text"),
    (put("captions.0.style", "huge"), "unknown_style", "captions[0].style"),
    (put("captions.0.until", 125), "shorter_than_a_frame", "captions[0]"),
    (put("captions.0", "mot"), "not_an_object", "captions[0]"),
    (put("captions", "mot"), "not_a_list", "captions"),
    (put("sounds.0.kind", "boing"), "unknown_sound", "sounds[0].kind"),
    (put("sounds.0.at", 2000), "after_the_end_of_the_clip", "sounds[0]"),
    (put("music", tune((0, 500, 500))), "ends_before_it_starts", "music.pieces[0]"),
    (put("music", tune((0, 0, 1000), (900, 0, 500))), "two_musics_at_once", "music.pieces[1]"),
    (put("accent", "red"), "not_a_colour", "accent"),
    (put("accent", "#ff00"), "not_a_colour", "accent"),
    (put("accent", 0xFF0000), "not_a_colour", "accent"),
    (put("duration", 0), "out_of_bounds", "duration"),
    (put("subtitles", []), "unknown_field", "subtitles"),
])
def test_each_fault_has_its_code_and_its_place(change, code, where):
    assert (code, where) in refused(change)


def test_two_musics_may_follow_each_other():
    line = read_timeline(GOOD | {"music": tune((0, 0, 1000), (1000, 4000, 4500)),
                                 "accent": "#FF8000"})
    assert [(piece.at_ms, piece.until_ms) for piece in line.music.pieces] == [
        (0, 1000), (1000, 1500)]
    assert line.accent == (255, 128, 0)


def test_a_card_says_what_is_wrong_with_it():
    def card(**changes):
        words = [{"at": 400, "text": "une"}, {"at": 700, "text": "phrase"}]
        return lambda raw: raw.update(cards=[{"at": 400, "until": 1400, "words": words} | changes])

    raw = copy.deepcopy(GOOD)
    card()(raw)
    [item] = read_timeline(raw).cards
    assert (item.first, item.last, item.on) == (10, 35, "black")
    assert [(word.first, word.text) for word in item.words] == [(10, "une"), (18, "phrase")]
    assert refused(card(until=600)) == [
        ("card_too_short_or_too_long", "cards[0]"),
        ("outside_its_sentence", "cards[0].words[1].at")]
    assert refused(card(words=[])) == [("too_few_or_too_many_words", "cards[0].words")]
    assert refused(card(on="green")) == [("unknown_ground", "cards[0].on")]
    assert refused(card(words=[{"at": 800, "text": "à"}, {"at": 500, "text": "rebours"}])) == [
        ("words_out_of_order", "cards[0].words")]


def test_the_words_of_a_caption_are_its_text_as_it_is_spelled():
    def caption(*words, **changes):
        words = [{"at": at, "text": text} for at, text in words]
        return lambda raw: raw["captions"][0].update(
            {"at": 1000, "until": 1085, "text": "j'ai dit non", "words": words} | changes)

    raw = copy.deepcopy(GOOD)
    caption((1000, "J\u2019ai"), (1040, "dit"), (1082, "non !"))(raw)
    [item] = read_timeline(raw).captions
    assert (item.first, item.last, item.text) == (25, 27, "j'ai dit non")
    # The last one starts and ends within one frame, the one the caption stops on.
    assert [(word.first, word.text) for word in item.words] == [
        (25, "J\u2019ai"), (26, "dit"), (26, "non !")]
    for nothing in ({"words": None}, {"words": []}):
        caption(**nothing)(raw)
        assert read_timeline(raw).captions[0].words == ()
    assert refused(caption((1000, "j'ai"), (1040, "dit"), (1080, "oui"))) == [
        ("words_say_something_else", "captions[0].words")]
    assert refused(caption((1000, "j'ai"), (1040, "dit"), (1160, "non"))) == [
        ("outside_its_sentence", "captions[0].words[2].at")]


def test_a_black_is_a_blink_not_a_breakdown():
    def black(until):
        return lambda raw: raw.update(blacks=[{"at": 400, "until": until}])

    raw = copy.deepcopy(GOOD)
    black(900)(raw)
    assert [(item.first, item.last) for item in read_timeline(raw).blacks] == [(10, 23)]
    assert refused(black(480)) == [("black_too_short_or_too_long", "blacks[0]")]
    assert refused(black(1960)) == [("black_too_short_or_too_long", "blacks[0]")]


def test_a_message_is_written_before_it_is_sent():
    def message(**changes):
        words = [{"at": 200, "text": "tu"}, {"at": 900, "text": "rentres"}]
        return lambda raw: raw.update(messages=[
            {"at": 200, "until": 1800, "who": "elle", "words": words} | changes])

    raw = copy.deepcopy(GOOD)
    message()(raw)
    [item] = read_timeline(raw).messages
    assert (item.first, item.last, item.sent) == (5, 45, 33)
    assert (item.who, item.side) == ("ELLE", "right")
    message(who="lui", sent=1000)(raw)
    [item] = read_timeline(raw).messages
    assert (item.who, item.side, item.sent) == ("LUI", "left", 25)
    assert refused(message(sent=600)) == [("sent_before_it_is_written", "messages[0].sent")]
    assert refused(message(side="middle")) == [("unknown_side", "messages[0].side")]
    assert refused(message(until=600))[0] == ("message_too_short_or_too_long", "messages[0]")


def test_a_tape_needs_something_to_run_back_over():
    def rewinds(*items):
        return lambda raw: raw.update(rewinds=[*items])

    raw = copy.deepcopy(GOOD)
    rewinds({"at": 1000, "until": 1400, "to": 200})(raw)
    assert [(item.first, item.last, item.to) for item in read_timeline(raw).rewinds] == [
        (25, 35, 5)]
    assert refused(rewinds({"at": 0, "until": 400})) == [("nothing_to_rewind", "rewinds[0].to")]
    assert refused(rewinds({"at": 1000, "until": 1100})) == [
        ("rewind_too_short_or_too_long", "rewinds[0]")]
    assert refused(rewinds({"at": 1000, "until": 1400}, {"at": 1200, "until": 1600})) == [
        ("two_rewinds_at_once", "rewinds[1]")]


def test_a_tone_nobody_knows_and_a_mirror_that_is_not_a_yes_are_refused():
    raw = copy.deepcopy(GOOD)
    raw["voice"][0]["tone"], raw["pictures"][0]["mirror"] = "phone", True
    line = read_timeline(raw)
    assert line.voice[0].tone == "phone" and line.pictures[0].views[0].mirror
    assert read_timeline(GOOD).voice[0].tone is None
    assert refused(lambda raw: raw["voice"][0].update(tone="radio")) == [
        ("unknown_tone", "voice[0].tone")]
    assert refused(lambda raw: raw["pictures"][0].update(mirror="yes")) == [
        ("not_a_yes_or_no", "pictures[0].mirror")]


def test_two_voices_at_once_are_refused_but_not_a_rounding():
    def overlap(ms):
        def change(raw):
            raw["voice"] = [{"at": 0, "from": 1000, "to": 2000 + ms},
                            {"at": 1000, "from": 4000, "to": 5000}]
        return change

    assert refused(overlap(30)) == [("two_voices_at_once", "voice[1]")]
    raw = copy.deepcopy(GOOD)
    overlap(1)(raw)
    assert len(read_timeline(raw).voice) == 2


def test_two_views_fill_the_screen_together():
    def stack(*shares):
        return put("pictures.1.stack", [
            {"from": 5000, "crop": [0.3, 0.5, 2], "share": share} for share in shares])

    assert ("stack_does_not_fill_the_screen", "pictures[1].stack") in refused(stack(0.5, 0.3))
    assert ("stack_is_two_views", "pictures[1].stack") in refused(stack(0.4, 0.3, 0.3))
    raw = copy.deepcopy(GOOD)
    stack(0.6, 0.4)(raw)
    assert [view.share for view in read_timeline(raw).pictures[1].views] == [0.6, 0.4]


def test_a_view_says_where_its_faces_are_each_time_somebody_looked():
    raw = copy.deepcopy(GOOD)
    raw["pictures"][0]["faces"] = [[0, 0.2, 0.4, 0.5], [160, 0.21, 0.41, 0.51]]
    raw["pictures"][1]["stack"] = [
        {"from": 5000, "crop": [0.3, 0.5, 2], "faces": [[0, 0, 0.9, 1]]},
        {"from": 5000, "crop": [0.7, 0.5, 2]}]
    alone, divided = read_timeline(raw).pictures
    assert alone.views[0].faces == ((0, 0.2, 0.4, 0.5), (160, 0.21, 0.41, 0.51))
    assert [view.faces for view in divided.views] == [((0, 0.0, 0.9, 1.0),), ()]


def test_every_fault_is_told_at_once():
    def change(raw):
        raw["pictures"][0]["look"] = "sepia"
        raw["voice"][0]["to"] = 500
        del raw["captions"][0]["text"]

    told = refused(change)
    assert {code for code, _ in told} >= {
        "unknown_look", "ends_before_it_starts", "missing_field"}
    assert read_timeline(GOOD).frames == 50  # the description itself was never touched


# --- letters --------------------------------------------------------------------


@pytest.mark.parametrize("size,reach", [((90, 40), 1), ((61, 33), 8), ((40, 70), 17)])
def test_the_halo_of_a_text_is_the_one_a_filter_would_give(size, reach):
    dots = random.Random(reach)
    ink = Image.new("L", size, 0)
    for _ in range(12):   # some of them on the edges
        ink.putpixel((dots.choice((0, size[0] - 1, dots.randrange(size[0]))),
                      dots.randrange(size[1])), dots.randrange(1, 256))
    assert widened(ink, reach).tobytes() == ink.filter(
        ImageFilter.MaxFilter(2 * reach + 1)).tobytes()
