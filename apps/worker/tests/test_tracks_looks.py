"""The looks of a clip: what a person chooses, and what no choice can break."""

import math
import random
import shutil
from dataclasses import fields, replace
from functools import reduce
from itertools import accumulate, combinations, pairwise, product

import pytest
from PIL import Image, ImageChops, ImageFilter

from app.pipeline.tracks import TimelineRefused, blocks, render_timeline
from app.pipeline.tracks.blocks import Setting, set_in, spelled
from app.pipeline.tracks.lettering import BLACK, EDGED, UNDER, WHITE, YELLOW, font, line, width
from app.pipeline.tracks.looks import INK, LOOKS, Writing, contrast, palette
from app.pipeline.tracks.pictures import GROUND, Source
from app.pipeline.tracks.texts import Text, draw, seen, text_layer, written
from app.pipeline.tracks.timeline import read_timeline
from tests.tracks_source import FPS, clip, frames_of, make_source, picture

WIDTH, HEIGHT = 1080, 1920
SENTENCE = ("Le plus beau jour du club ? C\u2019est quand on a repeint tout le gymnase en bleu. "
            "Ensuite, j\u2019ai vendu 12 500 € : « oui », anticonstitutionnellement, en un été ou "
            "deux saisons").split()
TWO_FACES = {"stack": [{"from": 0, "crop": [0.5, 0.5, 1]}] * 2}
# Those that cut the sentences and place the texts their own way. The raw one leaves it all to the
# timeline.
DRESSED = [look for look in LOOKS if LOOKS[look].together]


def saying(words, *, at=0, each=200, y=1370, strong=(), together=2):
    """Captions of a few words, each word on its own time. A strong word is alone and large."""
    captions = []
    for n, word in enumerate(words):
        start = at + n * each
        alone = n in strong or n - 1 in strong
        if captions and not alone and len(captions[-1]["words"]) < together:
            captions[-1]["words"].append({"at": start, "text": word})
        else:
            captions.append({"at": start, "y": y, "words": [{"at": start, "text": word}],
                             "style": "big" if n in strong else "word"})
        captions[-1] |= {"until": start + each,
                         "text": " ".join(one["text"] for one in captions[-1]["words"])}
    return captions


def heard(sentence, each=240):
    """A caption for each word, as a transcript has them. « … » is a silence of the voice, and the
    word before it lasts until the next one."""
    captions, at = [], 0
    for word in sentence.split():
        if word == "…":
            at += 360
            continue
        captions += saying([word], at=at)
        at += each
    for one, after in pairwise(captions):
        one["until"] = after["at"]
    return captions


NOTE = {"at": 0, "until": 2000, "text": "*le chat traverse*", "y": 1488, "style": "direction"}
COUNT = {"at": 0, "until": 2000, "text": "12 500 €", "y": 262, "style": "big"}
TITLE = {"at": 0, "until": 2000, "text": "Elle a vendu 12 500 €\nde confiture 😳", "y": 430}


def dressed(look, duration=8000, pictures=None, **tracks):
    timeline = read_timeline(clip(duration, *(pictures or [picture(0, duration, 0)]),
                                  look=look, **tracks))
    return timeline, written(timeline)


@pytest.fixture
def typewriter(monkeypatch):
    """Letters half as wide as they are tall, whatever the fonts of the machine: for where a
    sentence is cut."""
    monkeypatch.setattr(blocks, "width", lambda text, face, size, tracking: len(text) * size / 2)
    set_in.cache_clear()
    yield
    set_in.cache_clear()


def there(things, timeline, frame) -> list[Text]:
    return [things[n] for n, _ in seen(things, timeline, frame)]


def box(text: Text) -> tuple[float, float]:
    return text.y - text.height / 2, text.y + text.height / 2


def on_screen(things, timeline, frame) -> Image.Image:
    return draw(things, seen(things, timeline, frame))


# --- the raw look: what the timeline says ---------------------------------------------


def same(image: Image.Image, other: Image.Image) -> bool:
    return ImageChops.difference(image, other).getbbox(alpha_only=False) is None


@pytest.mark.parametrize("bare", [False, True])
@pytest.mark.parametrize("look", [None, "brut"])
def test_raw_or_without_a_look_a_clip_is_written_as_its_timeline_says(look, bare):
    """Pixel for pixel, against the raw style drawn by hand."""
    timeline, things = dressed(
        look, 3000,
        bands=[{"at": 0, "until": 1000, "text": "Il a dit 10 000 €\net c'est fini 😳",
                "y": 430, "size": 46, "bare": bare}],
        captions=[
            {"at": 0, "until": 1000, "text": "quand j'ai", "y": 1370, "size": 114},
            {"at": 1000, "until": 2000, "text": "rue.", "y": 1370, "size": 204, "style": "big"},
            {"at": 1000, "until": 2000, "text": "*vite*", "y": 1488, "size": 78,
             "style": "direction"}],
        cards=[{"at": 2000, "until": 3000, "on": "face",
                "words": [{"at": 2000, "text": "non"}]}])
    blank = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))

    first = blank.copy()
    if not bare:
        first.paste((0, 0, 0, 160), (0, 430, WIDTH, 430 + 2 * 59 + 36))
    for n, row in enumerate(("Il a dit 10 000 €", "et c'est fini 😳")):
        line(row, "plain", 46, WHITE, shadow=UNDER if bare else None).onto(
            first, WIDTH / 2, 430 + 18 + (n + 0.5) * 59)
    line("quand j'ai", "bold", 83, WHITE).onto(first, WIDTH / 2, 1370)
    assert same(on_screen(things, timeline, 10), first)

    # The strong word overshoots, then settles.
    for frame, share in ((25, 0.88), (27, 1.06), (29, 1.0), (45, 1.0)):
        second = blank.copy()
        line("rue.", "bold", round(149 * share), WHITE).onto(second, WIDTH / 2, 1370)
        line("*vite*", "bold", 57, YELLOW).onto(second, WIDTH / 2, 1488)
        assert same(on_screen(things, timeline, frame), second), frame

    third = blank.copy()
    line("non", "bold", 190, WHITE, tracking=-0.02).from_left(third, 110, HEIGHT / 2)
    assert same(on_screen(things, timeline, 60), third)


# --- the choice --------------------------------------------------------------------------


def test_a_person_chooses_between_three_looks():
    assert list(LOOKS) == ["brut", "etiquettes", "surligne"]


@pytest.mark.parametrize(("field", "value", "code"), [
    ("look", "neon", "unknown_look"), ("look", "", "unknown_look"),
    ("accent", "red", "not_a_colour"), ("accent", "#12345", "not_a_colour"),
    ("accent", 255, "not_a_colour"), ("accent", "#12345g", "not_a_colour"),
])
def test_a_look_nobody_knows_and_a_colour_that_is_not_one_are_refused(field, value, code):
    with pytest.raises(TimelineRefused) as refused:
        read_timeline(clip(1000, picture(0, 1000, 0), **{field: value}))
    assert [(fault.code, fault.where) for fault in refused.value.faults] == [(code, field)]


def test_a_colour_is_read_as_it_is_written_on_the_web():
    assert read_timeline(clip(1000, picture(0, 1000, 0), accent="#0B1f4B")).accent == (11, 31, 75)


# --- what is said ---------------------------------------------------------------------------


def letters_of(text: str) -> str:
    return "".join(filter(str.isalnum, text.lower()))


@pytest.mark.parametrize("look", LOOKS)
@pytest.mark.parametrize("seed", range(6))
def test_every_word_is_read_when_it_is_said(look, seed):
    """Whatever the cutting: none is lost, and only a word that hits makes the next ones wait."""
    dice = random.Random(seed)
    words = [dice.choice(SENTENCE) for _ in range(30)]
    strong = {n for n in range(2, 30, 9)}
    each = dice.choice([120, 200, 240])
    timeline, things = dressed(look, 30 * each + 400, captions=saying(
        words, each=each, strong=strong, together=dice.choice([1, 2, 3])))
    for n, word in enumerate(words):
        late = max(0, 400 - each) if {n - 1, n - 2, n - 3} & strong else 0
        first, last = (round(at * FPS / 1000) for at in (n * each, n * each + late))
        said = [letters_of(" ".join(row for text in there(things, timeline, frame)
                                    for row in text.setting.rows))
                for frame in range(first, last + 1)]
        assert any(letters_of(word) in one for one in said), (n, word, said)


@pytest.mark.parametrize("look", DRESSED)
def test_a_strong_word_has_time_to_be_read_and_nothing_blinks(look):
    timeline, things = dressed(look, 3000, captions=[
        *saying(["à", "la"], each=100), *saying(["mer."], at=200, each=160, strong={0}),
        *saying(["et", "puis"], at=560, each=300), *saying(["plus", "tard"], at=1700, each=300)])
    texts = [[text.setting.rows[0] for text in there(things, timeline, frame)]
             for frame in range(75)]
    word = spelled("mer.", LOOKS[look].hit.spelling)
    assert texts.count([word]) >= 0.4 * FPS and texts[5] == [word]
    # A silence of 0.2 s is not seen. One of half a second is.
    first, last = 0, round(1.16 * FPS) - 1
    assert all(texts[first:last]) and not texts[round(1.4 * FPS)]


@pytest.mark.usefixtures("typewriter")
@pytest.mark.parametrize("look", DRESSED)
def test_a_sentence_is_cut_where_it_breathes(look):
    words = "Je prends mon vélo demain, on peut toujours rouler et voir combien il pèse".split()
    _, things = dressed(look, captions=saying(words, each=240))
    ends = [" ".join(text.lines).split(" ")[-1].strip(",") for text in things]
    assert "demain" in ends and not {"Je", "mon", "on", "et", "il"} & set(ends)


@pytest.mark.usefixtures("typewriter")
@pytest.mark.parametrize(("looks", "each", "sentence"), [
    # The voice says where it stops, but not after a word that leads to the next: there, it is
    # somebody who looks for their words. Nor does it say where it goes on: some speak fast.
    ("etiquettes surligne", 240, "le boulanger ferme … | demain la rue reste vide"),
    ("etiquettes surligne", 240, "la voisine arrose son jardin | quand … le chien dort dehors"),
    ("etiquettes", 160, "la fin de la course | dans le noir"),
    # A clause starts with its conjunction or its subject.
    ("etiquettes", 240, "il pleut encore | et … la mer monte"),
    ("surligne", 240, "mon frère range les rames dans le noir | quand il pleut"),
    ("etiquettes", 240, "mon frère répare le vieux moteur | tu tiens la lampe"),
    ("surligne", 240, "une amie ne trouve pas la clé | tu tiens la lampe"),
    # One thing may be several words: what is counted, a name. A year counts nothing.
    ("etiquettes", 240, "elle a vendu 35 vélos rouges | au marché"),
    ("etiquettes surligne", 240, "en 2019 | il ne reste rien ce matin"),
    ("etiquettes surligne", 240, "la barque d\u2019Anne Marchand | arrive demain midi"),
    ("surligne", 240, "le boulanger cherche | la clé du garage ce matin"),
])
def test_a_screen_ends_where_the_voice_or_the_words_do(looks, each, sentence):
    """Without the full stops and the commas: some transcripts have none."""
    for look in looks.split():
        _, things = dressed(look, captions=heard(sentence.replace(" |", ""), each))
        read = accumulate(letters_of(" ".join(text.lines)) for text in things)
        assert set(accumulate(map(letters_of, sentence.split("|")))) <= set(read), look


@pytest.mark.usefixtures("typewriter")
def test_a_screen_is_as_good_as_its_rows():
    """Two screens of fewer words would cut a row after « et »."""
    _, things = dressed("surligne", captions=heard(
        "papa cherche … son jardin et on ferme la porte"))
    assert [text.setting.rows for text in things] == [
        ("papa cherche son jardin", "et on ferme la porte")]


@pytest.mark.usefixtures("typewriter")
@pytest.mark.parametrize("sentence", ["ma voisine connaît Zoé Marchand depuis dix ans",
                                      "tu connais Zoé Marchand la fille du port"])
@pytest.mark.parametrize("look", DRESSED)
def test_a_name_is_not_cut_in_two(look, sentence):
    _, things = dressed(look, captions=saying(sentence.split(), each=240))
    assert any("Zoé Marchand" in row for text in things for row in text.setting.rows)


@pytest.mark.usefixtures("typewriter")
@pytest.mark.parametrize("sentence", ["ils ne sortent pas on reste au port",
                                      "la pluie ne tombe jamais on arrose le jardin",
                                      "nous n'avons plus une seule pomme au grenier",
                                      "mais tu ne sauras pas nager avant midi"])
@pytest.mark.parametrize("look", DRESSED)
def test_what_is_denied_is_read_with_its_verb(look, sentence):
    _, things = dressed(look, captions=saying(sentence.split(), each=240))
    screens = [" ".join(text.lines).split(" ") for text in things]
    assert not {"pas", "jamais", "plus"} & {screen[0] for screen in screens}
    assert "ne" not in {row.split(" ")[-1] for text in things for row in text.setting.rows}


@pytest.mark.usefixtures("typewriter")
@pytest.mark.parametrize(("look", "sentence", "settings"), [
    ("etiquettes", "on répare le bateau", [Setting(("on répare le bateau",), 77)]),
    ("surligne", "Je prends mon vélo demain, on peut toujours rouler et voir combien il pèse", [
        Setting(("Je prends", "mon vélo demain,"), 72),
        Setting(("on peut toujours rouler", "et voir combien il pèse"), 69)]),
])
def test_letters_are_a_little_smaller_when_it_saves_a_cut(look, sentence, settings):
    _, things = dressed(look, captions=saying(sentence.split(), each=240))
    assert [text.setting for text in things] == settings


@pytest.mark.parametrize("two", [False, True])
@pytest.mark.parametrize("stays", [0, 200])
@pytest.mark.parametrize("look", DRESSED)
def test_nothing_is_left_on_a_silent_face_after_the_last_word(look, stays, two):
    """A clip may end on somebody who says nothing, for a second or two. What it counts would
    stay there: the timeline has it until the end."""
    captions = saying("alors elle a répondu.".split(), each=400, strong={3})
    captions[-1]["until"] += stays
    timeline, things = dressed(look, 3600, [
        picture(0, 1600, 0, **(TWO_FACES if two else {})), picture(1600, 3600, 1600)],
        captions=[*captions, COUNT | {"until": 3600}])
    written_on = [bool(there(things, timeline, frame)) for frame in range(timeline.frames)]
    assert all(written_on[:40]) and not any(written_on[40 + stays * FPS // 1000:])


@pytest.mark.parametrize("look", DRESSED)
def test_what_is_counted_after_the_last_word_is_seen(look):
    timeline, things = dressed(look, 3600, captions=[
        *saying(["voilà."]), COUNT | {"at": 1000, "until": 3600}])
    assert [text.kind for text in there(things, timeline, 80)] == ["count"]


@pytest.mark.parametrize("captions", [
    [{"at": 0, "until": 900, "y": 1370, "text": "Oui. le chat", "words": [
        {"at": at, "text": word} for at, word in ((0, "Oui."), (10, "le"), (500, "chat"))]}],
    [*saying(["Oui."], each=60), *saying(["le", "chat"], at=10, each=300)],
], ids=["in one caption", "in two captions"])
@pytest.mark.parametrize("look", LOOKS)
def test_two_words_on_the_same_frame_are_both_seen(look, captions):
    timeline, things = dressed(look, 1000, captions=captions)
    texts = {letters_of(" ".join(text.lines)) for frame in range(timeline.frames)
             for text in there(things, timeline, frame)}
    assert letters_of("".join(sorted(texts, key="ouilechat".find))) == "ouilechat"


@pytest.mark.usefixtures("typewriter")
@pytest.mark.parametrize("look", DRESSED)
def test_words_said_fast_are_read_together(look):
    """The sentence would breathe after « midi »: two words, gone before they are read."""
    _, things = dressed(look, captions=saying(
        "à midi elle ne trouve plus la clé".split(), each=160, together=1))
    assert min(text.last - text.first for text in things) >= 0.4 * FPS


@pytest.mark.parametrize("look", LOOKS)
def test_nothing_gives_away_what_a_card_is_about_to_say(look):
    words = "elle a couru plus de 42 kilomètres sous la pluie".split()
    timeline, things = dressed(look, 2400, captions=saying(words), cards=[
        {"at": 1200, "until": 1600, "words": [{"at": 1200, "text": "kilomètres"}]}])
    before = [text for frame in range(30) for text in there(things, timeline, frame)]
    assert before and not any("kilomètres" in row for text in before for row in text.setting.rows)


@pytest.mark.parametrize("look", LOOKS)
def test_captions_without_the_time_of_their_words_are_all_read(look):
    """In any order, and even when one runs on after a card."""
    captions = [{"at": at, "until": at + 600, "text": text, "y": 1370} for at, text in (
        (1800, "sous la pluie"), (0, "elle a couru "), (1200, "de 42 bornes"), (600, "hier soir"))]
    timeline, things = dressed(look, 2400, captions=captions, cards=[
        {"at": 1000, "until": 1400, "words": [{"at": 1000, "text": "42"}]}])
    for at, text in ((300, "elle a couru"), (900, "hier soir"), (1500, "de 42 bornes"),
                     (2100, "sous la pluie")):
        said = " ".join(row for one in there(things, timeline, at * FPS // 1000)
                        for row in one.setting.rows)
        assert letters_of(text) in letters_of(said), at


# --- where it is written -----------------------------------------------------------------------


def busy(look, *, two=False, title=4000):
    """Everything a clip can write, at the same time."""
    pictures = [picture(0, 3000, 0), picture(3000, 8000, 0, **TWO_FACES) if two
                else picture(3000, 8000, 0)]
    return dressed(
        look, 8000, pictures,
        bands=[{"at": 0, "until": title, "y": 430, "text":
                "Elle a vendu 60 000 bocaux cet été\nparce que sa sœur y croyait 😳"}],
        captions=[
            *saying(SENTENCE[:15], strong={14}),
            *saying(SENTENCE[15:], at=3000, y=960 if two else 1370, strong={3}),
            {"at": 500, "until": 8000, "text": "12 500 €", "y": 262, "style": "big"},
            {"at": 1000, "until": 6000, "text": "*là, le chat passe devant*", "y": 1488,
             "style": "direction"}],
        cards=[{"at": 7000, "until": 8000, "on": "face", "words": [
            {"at": 7000 + 100 * n, "text": word}
            for n, word in enumerate("on est encore 10 000 anticonstitutionnels".split())]}])


def clear(text: Text) -> bool:
    """Whether nothing is out of the screen, nor under what the applications write on it."""
    size, writing = text.setting.size, text.writing
    side = writing.plate.side if writing.plate else 0
    long = 2 * side * size + max(
        width(row, writing.face, size, writing.tracking) for row in text.setting.rows)
    left = writing.left if writing.left is not None else (WIDTH - long) / 2
    # A strip goes under the buttons, from edge to edge. Letters do not.
    beside = text.y + size * writing.leading * len(text.setting.rows) / 2 > 880
    top, bottom = box(text)
    return (250 <= top and bottom <= 1520
            and 40 <= left and left + long <= (941 if beside else 1040))


@pytest.mark.parametrize("two", [False, True])
@pytest.mark.parametrize("look", DRESSED)
def test_the_longest_word_of_french_gets_smaller(look, two):
    word = "anticonstitutionnellement"
    for kind, tracks in {
        "title": {"bands": [TITLE | {"text": word}]},
        "caption": {"captions": saying([word])},
        "hit": {"captions": saying([word], strong={0})},
        "count": {"captions": [COUNT | {"text": word}]},
        "note": {"captions": [NOTE | {"text": f"*{word}*"}]},
        "card": {"cards": [{"at": 0, "until": 2000, "words": [{"at": 0, "text": word}]}]},
    }.items():
        _, (text,) = dressed(look, 2000, [picture(0, 2000, 0, **(TWO_FACES if two else {}))],
                             **tracks)
        assert text.kind == kind and len(text.setting.rows) == 1 and clear(text), text


@pytest.mark.parametrize("look", [LOOKS[look] for look in DRESSED], ids=DRESSED)
def test_a_row_fits_where_each_letter_is_rounded_to_a_pixel(monkeypatch, typewriter, look):
    """As on a machine without Raqm: small letters are wider than in proportion."""
    def rounded(text, face, size, tracking):
        return len(text) * math.ceil(size / 2)

    monkeypatch.setattr(blocks, "width", rounded)
    for writing, room in product((look.title, look.hit, look.card), range(700, 960, 10)):
        (row,), size = vars(set_in(("anticonstitutionnellement",), writing, writing.size,
                                   room)).values()
        long = rounded(row, "bold", size, 0)
        long += 2 * writing.plate.side * size if writing.plate else 0
        assert long <= room and (size == writing.size or long > 0.9 * room)


@pytest.mark.parametrize("two", [False, True])
@pytest.mark.parametrize("look", DRESSED)
def test_texts_never_touch_and_stay_clear_of_the_buttons(look, two):
    timeline, things = busy(look, two=two)
    kinds = set()
    for frame in range(timeline.frames):
        texts = there(things, timeline, frame)
        kinds |= {text.kind for text in texts}
        for text in texts:
            assert clear(text), (frame, text.setting)
            # On a phone, 36 is 13 points.
            assert text.setting.size >= 36 and text.height <= text.tall + 1, text.setting
        for one, other in combinations(texts, 2):
            apart = max(box(one)[0] - box(other)[1], box(other)[0] - box(one)[1])
            strips = one.writing.strip and other.writing.strip
            assert apart >= (0 if strips else 20), (frame, one.setting, other.setting)
    assert kinds == {"title", "caption", "hit", "count", "note", "card"}
    # A card has the screen for itself.
    assert [text.kind for text in there(things, timeline, 7 * FPS)] == ["card"]


@pytest.mark.parametrize("there_too", [TITLE | {"y": 884}, COUNT, COUNT | {"y": 960}])
@pytest.mark.parametrize("look", DRESSED)
def test_over_two_faces_nothing_is_written_on_either(look, there_too):
    """All is between the chin of one and the eyes of the other, a note under all the rest,
    wherever the timeline has its counter, its note and its words."""
    counts = "style" in there_too
    timeline, things = dressed(
        look, 4000, [picture(0, 4000, 0, **TWO_FACES)],
        bands=[] if counts else [there_too | {"until": 4000}], captions=[
            *saying(SENTENCE[:16], y=780, strong={14}), NOTE | {"until": 4000},
            *([there_too | {"until": 4000}] if counts else [])])
    kinds = set()
    for frame in range(timeline.frames):
        for text in there(things, timeline, frame):
            top, bottom = box(text)
            kinds.add(text.kind)
            assert (1040 < top and bottom <= 1200) if text.kind == "note" else (
                640 <= top and bottom <= 1080), (frame, text.kind, text.setting)
            # As wide as what the buttons leave, when it is beside them.
            assert bottom < 880 or text.room == 800
            assert text.height <= text.tall + 1, text.setting
    assert kinds == {"caption", "hit", "note", "count" if counts else "title"}


@pytest.mark.parametrize("look", LOOKS)
def test_a_title_and_a_count_at_once_leave_the_eyes_of_the_face(look):
    timeline, things = dressed(look, 2000, bands=[TITLE],
                               captions=[COUNT, *saying(["on", "parle"], each=1000)])
    texts = [text for text in there(things, timeline, 20) if text.kind != "caption"]
    # Under a title, the engine keeps the eyes at 0.43 of the height.
    assert len(texts) == 2 and max(box(text)[1] for text in texts) < 0.36 * HEIGHT


# --- what is written at the top stays off the faces ----------------------------------------------


def face(brows, chin, *, after=0, until=3000):
    """A face in a picture that takes the whole height of its source, in pixels of the screen, as
    often as somebody looks."""
    mouth = chin - (chin - brows) / 5
    return [[ms, brows / HEIGHT, mouth / HEIGHT, chin / HEIGHT] for ms in range(after, until, 200)]


# Where a title is usually written, and under it.
HIGH, LOW = face(290, 705), face(640, 1190)
WORDS = saying("elle a repeint tout le gymnase en bleu".split(), each=250)


def titled(look, *pictures, until=2000, **tracks):
    """A clip with a title, and its texts on each of its frames, by kind."""
    ends = pictures[-1]["until"] if pictures else 2000
    timeline, things = dressed(
        look, ends, pictures or None, bands=[TITLE | {"until": min(until, ends)}],
        **{"captions": WORDS, **tracks})
    return timeline, things, [{text.kind: text for text in there(things, timeline, frame)}
                              for frame in range(timeline.frames)]


def title_of(look, *pictures, **more) -> Text:
    """The title of a clip, which has only one place."""
    (title,) = {texts["title"] for texts in titled(look, *pictures, **more)[2] if "title" in texts}
    return title


@pytest.mark.parametrize("look", LOOKS)
def test_a_title_that_would_be_on_a_face_goes_under_the_chin(look):
    _, _, frames = titled(look, picture(0, 2000, 0, faces=HIGH))
    for texts in frames:
        title = texts["title"]
        assert box(title)[0] > 705 and clear(title) and title.setting.size >= 44
        assert box(texts.get("caption", title))[0] - box(title)[1] >= 20 or len(texts) == 1
    assert len({texts["title"].y for texts in frames}) == 1


@pytest.mark.parametrize("look", LOOKS)
def test_a_title_that_would_touch_the_eyebrows_goes_up_or_gets_smaller(look):
    brows = box(title_of(look))[1] - 30
    title = title_of(look, picture(0, 2000, 0, faces=face(brows, 1194)))
    assert 250 <= box(title)[0] and box(title)[1] <= brows and title.setting.size >= 44


@pytest.mark.parametrize("look", LOOKS)
def test_a_title_would_rather_be_on_a_chin_than_on_eyes(look):
    """When a face leaves no room above it nor under it."""
    title = title_of(look, picture(0, 2000, 0, faces=face(290, 1200)))
    assert box(title)[0] >= 1018 and box(title)[1] <= 1300


# As long as a title gets.
LONG = "Elle a vendu sa maison à sa voisine pour une bouchée de pain".split()


@pytest.mark.parametrize("look", LOOKS)
def test_a_long_title_takes_one_more_row_rather_than_small_letters(look):
    """There is room for it under the mouth, whatever is the easiest to read there."""
    for words in range(4, 12):
        timeline, things = dressed(
            look, 2000, [picture(0, 2000, 0, faces=face(290, 1200))],
            bands=[TITLE | {"text": " ".join(LONG[:words])}], captions=WORDS)
        (title,) = (text for text in there(things, timeline, 20) if text.kind == "title")
        assert box(title)[0] >= 1018 and title.setting.size >= 44, (words, title.setting)


@pytest.mark.parametrize("look", LOOKS)
def test_a_title_that_is_on_no_face_does_not_move(look):
    """Pixel for pixel. An eyebrow under its very edge is no face covered, and a face that comes
    once it has left never was."""
    timeline, things, _ = titled(look, until=1000)
    usual = on_screen(things, timeline, 20)
    edge = box(title_of(look, until=1000))[1]
    leaves = face(640, 1190, until=1500) + face(290, 705, after=1500)
    for faces in (LOW, face(edge - 8, 1190), leaves):
        timeline, things, _ = titled(look, picture(0, 2000, 0, faces=faces), until=1000)
        assert same(on_screen(things, timeline, 20), usual)


@pytest.mark.parametrize("look", LOOKS)
def test_a_title_has_one_place_for_as_long_as_it_lasts(look):
    """Off every face that comes under it: of somebody who leans, or of the next picture."""
    leans = [*face(640, 1000, until=700), *face(500, 860, after=700, until=1300),
             *face(290, 705, after=1300)]
    cut = [picture(0, 900, 0, faces=face(640, 1000)), picture(900, 2000, 0, faces=HIGH)]
    for pictures in ([picture(0, 2000, 0, faces=leans)], cut):
        assert box(title_of(look, *pictures))[0] >= 1000


@pytest.mark.parametrize("look", LOOKS)
def test_a_title_knows_where_a_picture_that_moves_shows_a_face(look):
    """A push, a punch, half the speed, a still."""
    usual = box(title_of(look))
    under = face(usual[1] + 20, 1000)
    rises = [*face(usual[1] + 20, 1000, until=1200), *face(290, 705, after=1200)]

    def moved(faces, **gesture):
        return box(title_of(look, picture(0, 2000, 0, faces=faces, **gesture))) != usual

    assert not moved(under) and moved(under, zoom_to=1.3) and moved(under, punch=0.3)
    # At half the speed, what the source shows after 1.2 s comes after the title.
    assert moved(rises) and not moved(rises, speed=0.5) and not moved(rises, freeze=True)


def test_a_picture_that_does_not_fill_the_screen_has_its_faces_where_it_lies():
    """The whole of a 4:3 source, over its own ground, takes 810 pixels in the middle."""
    line = read_timeline(clip(2000, picture(0, 2000, 0, crop=[0.5, 0.5, 0.1],
                                            faces=[[0, 0.02, 0.2, 0.3]]), bands=[TITLE]))
    (usual,), (title,) = written(line), written(line, Source("", 1440, 1080, 10, "bt709"))
    assert box(usual) == (430, 584) and box(title)[1] <= 555 + 0.02 * 810


@pytest.mark.parametrize("look", LOOKS)
def test_a_title_leaves_with_the_last_picture_that_has_room_for_it(look):
    """A quarter of a second early is better than on a mouth, unless nobody had time to read it:
    then it is off the face that is there the longest."""
    def cut(at):
        return (picture(0, at, 0, faces=face(290, 1000)),
                picture(at, 3000, 0, faces=face(290, 1290)))

    for at, leaves in ((2520, 63), (1800, 70)):
        _, _, frames = titled(look, *cut(at), until=2800)
        assert [frame for frame, texts in enumerate(frames) if "title" in texts] == [*range(leaves)]
        assert box(title_of(look, *cut(at), until=2800))[0] >= 1000


@pytest.mark.parametrize("brows", [290, 380, 450, 540])
@pytest.mark.parametrize("look", DRESSED)
def test_a_title_and_a_count_are_both_off_the_face(look, brows):
    """The count does not follow the title under the chin when there is room at the top."""
    texts = titled(look, picture(0, 2000, 0, faces=face(brows, 800)),
                   captions=[*WORDS, COUNT])[2][20]
    title, count = (box(texts[kind]) for kind in ("title", "count"))
    for top, bottom in (title, count):
        assert 250 <= top and (bottom <= brows + 12 or top >= 800)
    assert max(count[0] - title[1], title[0] - count[1]) >= 20
    assert texts["title"].setting.size >= 44 and texts["count"].setting.size >= 60


@pytest.mark.parametrize("look", DRESSED)
def test_a_long_title_leaves_room_for_what_is_counted(look):
    """Under the chin both fit, whatever the title says. When it is not in the way, it is as large
    as it would be alone."""
    def beside(text, *captions):
        timeline, things = dressed(look, 2000, [picture(0, 2000, 0, faces=face(290, 800))],
                                   bands=[TITLE | {"text": text}], captions=[*WORDS, *captions])
        return {text.kind: text for text in there(things, timeline, 20)}

    for words in range(4, len(LONG) + 1):
        texts = beside(" ".join(LONG[:words]), COUNT)
        for kind, least in (("title", 44), ("count", 60)):
            assert box(texts[kind])[0] >= 800, (words, kind)
            assert texts[kind].setting.size >= least, (words, kind)
        assert abs(texts["title"].y - texts["count"].y) >= 20 + (
            texts["title"].height + texts["count"].height) / 2
    short = " ".join(LONG[:4])
    assert beside(short, COUNT)["title"].setting == beside(short)["title"].setting


# --- what lies under the letters ---------------------------------------------------------------


def printed(*heights) -> Image.Image:
    """A small copy of a dark jumper, with letters printed on it between some heights of the
    screen."""
    copy = Image.new("L", GROUND, 60)
    for (top, bottom), x in product(heights, range(0, GROUND[0], 10)):
        copy.paste(230, (x, top // 4, x + 3, bottom // 4))
    return copy


PLAIN, CHEST = printed(), printed((1300, 1440))


def closed(text: Text) -> bool:
    """Whether there is black all around its letters, and not only where their shadow falls."""
    layer = draw([text], [(0, text.phase(text.last - 1))])
    letters = inked(text, layer)
    around = ImageChops.subtract(letters.filter(ImageFilter.MaxFilter(5)),
                                 letters.filter(ImageFilter.MaxFilter(3)))
    white = Image.new("L", layer.size, 255)
    return Image.composite(layer.getchannel("A"), white, around).getextrema()[0] > 180


@pytest.mark.parametrize("look", LOOKS)
def test_letters_over_other_letters_have_a_thin_black_edge(look):
    """Those that stand on nothing. A label and a strip of paper are a ground already. None moves,
    and none changes size."""
    timeline, usual = dressed(look, captions=[*WORDS, NOTE, COUNT])
    things = written(timeline, ground=lambda frame: printed((0, HEIGHT)))
    assert {text.kind for text in things} == {"caption", "note", "count"}
    for before, text in zip(usual, things, strict=True):
        if look == "brut" or text.kind == "note":
            assert closed(text) and not closed(before)
            assert text == replace(before, writing=replace(before.writing, shadow=EDGED))
        else:
            assert text == before


def test_the_words_of_a_picture_are_all_written_the_same_way():
    """One of them over other letters is enough, for its picture and for no other. A word that
    goes over a cut is in both."""
    pictures = [picture(0, 1000, 0), picture(1000, 1900, 0), picture(1900, 3000, 0)]
    timeline, usual = dressed("brut", 3000, pictures, captions=saying(
        [*"abcdefghijkl"], each=250, together=1))

    def edged(copies) -> str:
        things = written(timeline, ground=copies.__getitem__)
        assert all(text == before for text, before in zip(things, usual, strict=True)
                   if text.writing.shadow == UNDER)
        return "".join(text.lines[0] for text in things if text.writing.shadow == EDGED)

    # Under the second word. Then higher than the words, all along.
    assert edged([PLAIN] * 6 + [CHEST] * 8 + [PLAIN] * 61) == "abcd"
    assert edged([printed((300, 1250))] * 75) == ""
    assert edged([PLAIN] * 60 + [CHEST] * 15) == "hijkl"


def half_dark(dark: int, light: int) -> Image.Image:
    copy = Image.new("L", GROUND, light)
    copy.paste(dark, (0, 0, GROUND[0] // 2, GROUND[1]))
    return copy


@pytest.mark.parametrize("ground", [
    None, Image.new("L", GROUND, 250), half_dark(20, 250), Image.radial_gradient("L").resize(GROUND)
], ids=["unknown", "a white wall", "somebody before a window", "folds"])
def test_a_ground_where_nothing_is_printed_changes_nothing(ground):
    timeline, usual = dressed("brut", captions=[*WORDS, NOTE, COUNT], bands=[TITLE])
    assert written(timeline, ground=lambda frame: ground) == usual


@pytest.mark.parametrize("accent", [None, "#2B2BD8"])
@pytest.mark.parametrize("look", LOOKS)
def test_the_note_is_yellow_and_under_the_words_whatever_the_look(look, accent):
    _, things = dressed(look, 2000, accent=accent,
                        captions=[NOTE | {"size": 90}, *saying(["on", "parle"], each=1000)])
    n = next(n for n, text in enumerate(things) if text.kind == "note")
    drawn = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    line("*le chat traverse*", "bold", 66, YELLOW).onto(drawn, WIDTH / 2, 1488)
    assert same(draw(things, [(n, things[n].phase(20))]), drawn)


@pytest.mark.parametrize("counts", [[], [COUNT]])
@pytest.mark.parametrize("two", [False, True])
@pytest.mark.parametrize("look", DRESSED)
def test_the_words_make_room_for_a_note_and_nothing_else_moves(look, two, counts):
    pictures = [picture(0, 2000, 0, **(TWO_FACES if two else {}))]
    said = [*counts, *saying("le petit chat traverse la grande rue".split(), each=280)]
    plain, noted = (dressed(look, 2000, pictures, captions=captions)[1]
                    for captions in (said, [NOTE, *said]))
    (note,) = (text for text in noted if text.kind == "note")
    counted, still = ([text.y for text in texts if text.kind == "count"]
                      for texts in (plain, noted))
    assert counted == still and len(still) == len(counts)
    words = [text for text in noted if text.kind == "caption"]
    assert words and all(len(text.setting.rows) == 1 for text in words)
    lowest = max(box(text)[1] for text in noted if text is not note)
    assert 20 <= box(note)[0] - lowest < 60
    # They stay under the chin, or above the second face: where the pictures meet, alone.
    assert min(box(text)[0] for text in words) >= (640 if two else 1280)
    assert not two or counts or {text.y for text in words} == {960}
    assert box(note)[1] <= (1180 if two else 1530)


def one_two_one(*captions, look):
    """One face for a second, two for a second, then one again."""
    return dressed(look, 4000, [picture(0, 1000, 0), picture(1000, 2000, 0, **TWO_FACES),
                                picture(2000, 4000, 0)], captions=[*captions])


@pytest.mark.parametrize("counts", [False, True])
@pytest.mark.parametrize("early", [40, 120])
@pytest.mark.parametrize("look", DRESSED)
def test_a_word_said_just_before_a_cut_lands_with_the_picture(look, early, counts):
    """It would jump. And a timeline may write it at the height of the other picture: it does not
    take the others with it."""
    timeline, things = one_two_one(
        *saying(["il", "chante"], each=300),
        *saying(["elle", "rit"], at=1000 - early, y=960, each=250, together=1),
        *saying(["fort"], at=1460, each=500),
        *saying(["il", "reprend", "le", "refrain"], at=2000 - early, each=300),
        *saying(["voilà"], at=3600, y=960),
        *([COUNT | {"at": 1000 - early, "until": 4000}] if counts else []), look=look)
    places = {frame: {text.kind == "count": text.y for text in there(things, timeline, frame)}
              for frame in range(timeline.frames)}
    under, between = ({places[frame][False] for frame in frames if False in places[frame]}
                      for frames in ([*range(25), *range(50, 100)], range(25, 50)))
    assert min(under) > 1300 and len(under) <= 2    # one row, or two
    assert len(between) == 1 and (690 < between.pop() < 850 if counts else between == {960})
    assert places[25] and places[50]
    if counts:
        assert [places[frame].get(True) for frame in (24, 25, 49)] == [None, 960, 960]
        assert places[50][True] < 640


@pytest.mark.parametrize("look", DRESSED)
def test_a_word_that_waits_for_a_strong_one_does_not_jump_either(look):
    timeline, things = one_two_one(
        *saying(["fort"], at=560, each=100, strong={0}),
        *saying(["voilà"], at=700, each=800), look=look)
    assert [text.y > 1200 for text in there(things, timeline, 24)] == [True]
    assert [text.y for text in there(things, timeline, 25)] == [960]
    assert len(things) == 2


@pytest.mark.parametrize("look", DRESSED)
def test_a_text_follows_its_picture_unless_what_is_left_is_too_short_to_be_read(look):
    timeline, things = one_two_one(
        *saying(["elle", "rit"], at=400, each=350),
        {"at": 1200, "until": 2600, "text": "il a tout rangé", "y": 960}, look=look)
    places = [[text.y for text in there(things, timeline, frame)] for frame in range(65)]
    assert places[24] and not any(places[25:30])
    assert places[49] == [960] and min(places[50]) > 1300


@pytest.mark.parametrize("kinds", ["title caption", "count caption"])
def test_two_strips_one_under_the_other_are_one(kinds):
    """Between them, a slit of picture reads as a mistake, even one pixel high."""
    timeline, things = dressed(
        "surligne", 2000, [picture(0, 2000, 0, **TWO_FACES)],
        bands=[TITLE] if "title" in kinds else [],
        captions=[*([COUNT] if "count" in kinds else []), *saying(["elle", "rit"], each=1000)])
    papers = on_screen(things, timeline, 20).getchannel("A").crop((5, 0, 6, HEIGHT))
    pair = there(things, timeline, 20)
    top, bottom = (int(edge(at for text in pair for at in box(text)) + 0.5) for edge in (min, max))
    assert len({papers.getpixel((0, y)) for y in range(top, bottom)}) == 1
    assert len(pair) == 2 and bottom - top == sum(text.height for text in pair)


@pytest.mark.parametrize("look", DRESSED)
def test_a_text_stays_from_one_divided_screen_to_the_next(look):
    pictures = [picture(at, at + 1000, 0, **TWO_FACES) for at in (0, 1000)]
    timeline, things = dressed(look, 2000, pictures, captions=saying(["il", "chante"], at=700))
    assert [[text.y for text in there(things, timeline, frame)] for frame in (20, 24, 25, 27)] == [
        [960]] * 4
    assert len(things) == 1


MOVED = {"at": 400, "until": 1000, "y": 1370, "text": "immense", "style": "big",
         "words": [{"at": 400, "text": "immense"}]}


@pytest.mark.parametrize("before", [MOVED, COUNT | {"at": 400, "until": 1000}])
@pytest.mark.parametrize("look", DRESSED)
def test_a_word_moved_by_a_cut_lands_once(look, before):
    """The timeline writes it on both sides of the cut, at two heights. It is one word."""
    after = before | {"at": 1000, "until": 1700, "y": 960}
    if "words" in before:
        after["words"] = [{"at": 1000, "text": before["text"]}]
    timeline, things = one_two_one(before, after, *saying(["il", "chante"], at=2200), look=look)
    (one,), (other,) = (there(things, timeline, frame) for frame in (24, 25))
    assert one.setting.rows == other.setting.rows and one.y != other.y == 960
    assert one.phase(10) != one.phase(24) == other.phase(25) == other.phase(40)


@pytest.mark.parametrize("look", DRESSED)
def test_words_moved_by_a_cut_are_read_once(look):
    words, times = "il a tout rangé".split(), (400, 600, 800, 1200)
    halves = [{"at": at, "until": until, "y": y, "text": " ".join(words), "words": [
        {"at": min(max(time, at), until), "text": word}
        for time, word in zip(times, words, strict=True)]}
        for at, until, y in ((400, 1000, 1370), (1000, 1700, 780))]
    timeline, things = one_two_one(*halves, look=look)
    assert [word for text in things if not text.moved
            for row in text.setting.rows for word in row.split(" ")] == words
    assert not there(things, timeline, 27) and there(things, timeline, 35)


@pytest.mark.parametrize("look", ["etiquettes", "surligne"])
def test_a_caption_of_two_rows_grows_away_from_the_face(look):
    _, things = dressed(look, captions=[
        *saying(["oui."]), *saying("C\u2019est quand on a déménagé".split(), at=1000)])
    one, two = things
    assert [len(one.setting.rows), len(two.setting.rows)] == [1, 2]
    assert box(two)[0] >= box(one)[0] - 0.25 * one.setting.size


# --- how it is written -------------------------------------------------------------------------


def writings(look) -> list[Writing]:
    return [value for field in fields(LOOKS[look])
            if isinstance(value := getattr(LOOKS[look], field.name), Writing)]


@pytest.mark.parametrize("look", LOOKS)
def test_every_look_has_the_letters_of_french(look):
    for writing in writings(look):
        letters = font(writing.face, 80)
        missing = bytes(letters.getmask("\U0010fffd"))
        for letter in "àâçéèêëîïôùûüÿœæÀÂÇÉÈÊËÎÏÔÙÛÜŒÆ«»\u2019€%?!…0123456789*":
            assert bytes(letters.getmask(letter)) != missing, (writing.face, letter)


def test_french_spaces_do_not_end_a_row_and_a_number_is_one_word():
    assert spelled("Il a dit : « 10 000 € ! »", "full").split(" ") == [
        "Il", "a", "dit\u00a0:", "«\u00a010\u00a0000\u00a0€\u00a0!\u00a0»"]
    assert spelled("Non, vas-y : c'est 1,5 fois. D'accord ?", "bare") == (
        "Non vas-y c\u2019est 1,5 fois D\u2019accord\u00a0?")
    assert spelled("  c'est   écrit  ainsi, ", None) == "c'est écrit ainsi,"
    # A clip that counts may count « … » first.
    assert spelled(" … ", "bare") == "…"
    written_so = "15\u00a0000\u00a0€"
    assert {spelled(one, "full") for one in ("15.000€", "15 000€", "15.000 €", "15 000 €")} == {
        written_so}
    assert spelled("3 €, 100% et 1.5 fois le 24.12.2026", "full") == (
        "3\u00a0€, 100\u00a0% et 1.5 fois le 24.12.2026")


def test_a_comma_alone_is_not_a_word():
    for text in ("oui , non", ": oui , non", "oui , non :"):
        assert spelled(text, "bare").split(" ") == ["oui", "non"]
    _, things = dressed("etiquettes", 2000, captions=saying(["oui", ",", ":", "non"], each=500))
    assert [text.setting.rows for text in things] == [("oui",), ("non",)]


def test_a_row_a_little_too_long_gets_smaller_and_a_longer_one_breaks():
    writing = Writing("bold", squeeze=1.3)
    long = width("repeindre Marseille", "bold", 100)
    for share, rows in ((0.8, ("repeindre Marseille",)), (0.7, ("repeindre", "Marseille"))):
        assert set_in(("repeindre Marseille",), writing, 100, long * share).rows == rows


@pytest.mark.usefixtures("typewriter")
@pytest.mark.parametrize(("text", "letters", "rows"), [
    ("elle a répondu, bon, si tu veux,", 22, ("elle a répondu,", "bon, si tu veux,")),
    ("Ensuite, on est monté à 2 400.", 22, ("Ensuite, on est", "monté à 2 400.")),
    ("Parce qu\u2019il y a des vagues", 16, ("Parce qu\u2019il y a", "des vagues")),
    # A name is not cut in two, and a comma alone is no reason to cut.
    ("On a croisé Zoé Marchand sur le port", 26, ("On a croisé Zoé Marchand", "sur le port")),
    ("Bon, si tu veux", 22, ("Bon, si tu veux",)),
    # No row is much longer than there is room, even to be about as long as the other.
    ("depuis 2015 personne ne sort", 18, ("depuis 2015", "personne ne sort")),
    # « pas » closes a « ne ». Without one, it starts something.
    ("ils ne sortent pas on reste au port", 22, ("ils ne sortent pas", "on reste au port")),
    ("ils ne sortent pas en été", 22, ("ils ne sortent pas", "en été")),
    ("du beurre salé pas du beurre doux", 22, ("du beurre salé", "pas du beurre doux")),
])
def test_a_row_is_cut_where_the_sentence_breathes(text, letters, rows):
    writing = Writing("paper", 72, "full", rows=2)
    assert set_in((text,), writing, 72, letters * 36) == Setting(rows, 72)


@pytest.mark.usefixtures("typewriter")
@pytest.mark.parametrize(("look", "rows"), [
    *((look, "attendre / le printemps / en lisant") for look in DRESSED),
    ("etiquettes", "ce sont juste / des pirates"),
    ("etiquettes", "elle a gagné / trois courses / de suite"),
    ("etiquettes", "le train part / dans le noir"),
    ("surligne", "une année / ou deux années"),
    ("surligne", "le facteur / a vendu / une clé"),
])
def test_a_card_weighs_its_letters_its_rows_and_its_cuts(look, rows):
    words = rows.replace("/ ", "").split(" ")
    _, (card,) = dressed(look, 3000, cards=[{"at": 0, "until": 2800, "words": [
        {"at": 100 * n, "text": word} for n, word in enumerate(words)]}])
    assert " / ".join(card.setting.rows) == rows


def test_without_a_look_a_text_takes_the_rows_that_make_it_the_largest():
    text = "on ne lui a jamais dit pourquoi elle est partie ce soir"
    found, *others = (set_in((text,), Writing("bold", rows=rows), 200, 500, 300)
                      for rows in (7, 1, 2, 3, 4, 5, 6))
    assert found.size == max(other.size for other in others) > others[0].size
    assert 1 < len(found.rows) < 7 and " ".join(found.rows) == text


@pytest.mark.parametrize(("title", "lines"), [
    ("Elle raconte à Zoé\nMarchand son été en mer", 1),    # a name starts with a capital too
    ("Il répond toujours\n« on verra bien »", 2), ("Elle a 65 ans.\nIl en a 30", 2),
    ("Il répond :\n\n« on verra bien »", 2),
])
def test_a_title_is_cut_where_its_letters_want_and_a_quote_starts_a_line(title, lines):
    _, (text,) = dressed("surligne", 2000, bands=[TITLE | {"text": title}])
    assert len(text.lines) == lines and " ".join(text.setting.rows) == spelled(title, "full")


@pytest.mark.parametrize("look", LOOKS)
def test_any_colour_of_a_campaign_can_be_read(look):
    steps = (0, 64, 128, 192, 255)
    for colour in product(steps, steps, steps):
        colours = palette(colour)
        assert colours.box == colour
        for writing in writings(look):
            behind = (0, 0, 0)    # its shadow
            if writing.plate:
                behind = colours(writing.plate.colour)
            elif writing.strip and writing.strip.colour == (0, 0, 0):
                behind = (255 - writing.strip.shade,) * 3    # over a white wall
            elif writing.strip:
                behind = colours(writing.strip.colour)
            assert contrast(colours(writing.colour), behind) >= 4.5, (colour, writing)
            if writing.marker:
                assert contrast(INK, colours(writing.marker.colour)) >= 7, colour


def inked(text: Text, layer: Image.Image) -> Image.Image:
    """Where a layer has the letters of a text."""
    ink = Image.new("RGBA", layer.size, (*text.colours(text.writing.colour), 255))
    apart = ImageChops.difference(layer, ink)
    return reduce(ImageChops.lighter, apart.split()).point(lambda v: 0 if v else 255)


def reads(text: Text, ground) -> float:
    """The contrast of its letters with what is right around them, from 2 to 6 pixels away."""
    top, bottom = box(text)
    layer = draw([text], [(0, text.phase(text.last - 1))]).crop(
        (0, round(top) - 9, WIDTH, round(bottom) + 9))
    scene = Image.new("RGBA", layer.size, (*ground, 255))
    scene.alpha_composite(layer)
    ink, letters = text.colours(text.writing.colour), inked(text, layer)
    scene.putalpha(ImageChops.subtract(letters.filter(ImageFilter.MaxFilter(13)),
                                       letters.filter(ImageFilter.MaxFilter(5))))
    around = [(n, contrast(colour, BLACK)) for n, (*colour, seen) in scene.getcolors(1 << 21)
              if seen]
    behind = sum(n * light for n, light in around) / sum(n for n, _ in around)
    return max(behind, contrast(ink, BLACK)) / min(behind, contrast(ink, BLACK))


@pytest.mark.parametrize("ground", [(244, 236, 218), (255, 255, 255), (135, 190, 235)])
@pytest.mark.parametrize("look", DRESSED)
def test_everything_is_read_on_a_cream_jumper_a_white_wall_and_the_sky(look, ground):
    """The raw look and the yellow note have only a shadow: the owner of the product chose them for
    what they are, on clips where some of it is hard to read."""
    # A card has its own ground: black, or the face in the dark.
    texts = {text.kind: text for text in busy(look)[1] if text.kind not in ("card", "note")}
    faint = {kind: light for kind, text in texts.items() if (light := reads(text, ground)) < 4.5}
    assert len(texts) == 4 and not faint


def coloured(image: Image.Image, colour) -> tuple[int, int, int, int] | None:
    """The box around everything painted in a colour."""
    apart = ImageChops.difference(image.convert("RGB"), Image.new("RGB", image.size, colour))
    return apart.convert("L").point(lambda v: 255 if v < 3 else 0).getbbox()


def test_the_marker_is_on_the_last_word_said_that_means_something():
    timeline, things = dressed("surligne", 2000, accent="#FFE23C",
                               captions=saying("tu lis encore ça".split(), each=480))
    marks = [coloured(on_screen(things, timeline, frame), (255, 226, 60)) for frame in range(48)]
    (text,) = things
    (row,) = text.setting.rows
    size, start = text.setting.size, WIDTH / 2 - width(text.setting.rows[0], "paper", 72) / 2
    assert row == "tu lis encore ça" and size == 72
    # « tu » and « ça » change nothing on the screen, so they draw nothing.
    assert len({seen(things, timeline, frame) for frame in range(48)}) == 3
    assert marks[:12] == [None] * 12
    for frames, before, word in ((range(12, 24), "tu ", "lis"),
                                 (range(24, 48), "tu lis ", "encore")):
        assert len({marks[frame] for frame in frames}) == 1
        left, _, right, _ = marks[frames[0]]
        begins = start + width(before, "paper", size)
        assert begins - 0.3 * size < left < begins
        assert 0 < right - begins - width(word, "paper", size) < 0.3 * size


def test_without_the_time_of_each_word_nothing_is_marked():
    captions = [{"at": 0, "until": 1000, "text": "tu manges toujours ça", "y": 1370}]
    timeline, things = dressed("surligne", 1000, captions=captions)
    assert coloured(on_screen(things, timeline, 10), (255, 226, 60)) is None
    assert coloured(on_screen(things, timeline, 10), INK)


def test_a_card_never_shows_a_word_before_it_is_said_and_keeps_its_number_marked():
    words = "il a rendu 12\u00a0500\u00a0€ en trois jours".split(" ")
    timeline, things = dressed("surligne", 3000, cards=[{
        "at": 0, "until": 2800, "words": [
            {"at": 400 * n, "text": word} for n, word in enumerate(words)]}])
    marks = [coloured(on_screen(things, timeline, 10 * n + 5), LOOKS["surligne"].accent)
             for n in range(7)]
    assert marks[:2] == [None, None] and marks[2] and marks[2] != marks[3]
    assert marks[3:] == [marks[3]] * 4
    amounts = [sum(on_screen(things, timeline, 10 * n + 5).convert("L").point(
        lambda v: v < 60).histogram()[1:]) for n in range(7)]
    assert amounts == sorted(amounts) and len(set(amounts)) == 7


@pytest.mark.parametrize("look", LOOKS)
def test_a_card_may_come_before_its_first_word(look):
    timeline, things = dressed(look, 2000, cards=[{
        "at": 0, "until": 1800, "words": [{"at": 400, "text": "voilà"}]}])
    before, after = (on_screen(things, timeline, frame) for frame in (5, 15))
    paper = {(0, 0, 0, 0), (*WHITE, 255)} if look == "surligne" else {(0, 0, 0, 0)}
    assert {colour for _, colour in before.getcolors()} == paper
    assert len(after.getcolors(maxcolors=100_000)) > 2


# --- the whole clip -------------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                    reason="ffmpeg/ffprobe not installed")
async def test_a_look_changes_the_writing_and_nothing_else(tmp_path):
    source = make_source(tmp_path / "numbered.mp4", seconds=3)
    raw = clip(800, picture(0, 800, 1000), captions=saying(["oui", "non"], each=400))
    clips = {}
    for look in (None, "surligne"):
        out = str(tmp_path / f"{look}.mp4")
        done = await render_timeline(raw | {"look": look}, source=source, out_path=out)
        clips[look] = await frames_of(out), done.loudness_lufs
    (plain, loud), (paper, as_loud) = clips[None], clips["surligne"]
    assert len(plain) == len(paper) == 20 and loud == as_loud
    for before, after in zip(plain, paper, strict=True):
        # Above the paper it is the same picture. On it, there was no paper.
        assert max(abs(a - b) for a, b in zip(
            before[:1100 * WIDTH:211], after[:1100 * WIDTH:211], strict=True)) < 12
        assert after[1400 * WIDTH + 20] > 225 and before[1400 * WIDTH + 20] < 130


def test_a_state_is_drawn_once_however_long_it_lasts(tmp_path):
    timeline, _ = busy("etiquettes")
    shown = text_layer(timeline, str(tmp_path))
    assert sum(frames for _, frames in shown) == timeline.frames
    assert len(list(tmp_path.iterdir())) == len({file for file, _ in shown}) < 120
