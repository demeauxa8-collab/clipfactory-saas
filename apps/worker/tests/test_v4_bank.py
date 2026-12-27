"""Whose silent face may be shown under a voice: somebody who is there and hears it.

Ysolde speaks, Marceau sits in front of her. Firmin was filmed somewhere else: another place,
another moment. Everybody here is made up.
"""

from dataclasses import replace

import pytest
from v4_story import CROP, sound_of

from app.models import Transcript, TranscriptWord
from app.pipeline.clauses import build_clauses
from app.pipeline.v4 import dress as dressing
from app.pipeline.v4.cut import Cut
from app.pipeline.v4.ideas import Idea
from app.pipeline.v4.loudness import Gaps
from app.pipeline.v4.material import SAME_MOMENT, Face, Material, Shot
from app.pipeline.v4.voice import Piece, lay

ROOM, STREET = 1, 2
SECONDS = 200
SIZES = {"medium": CROP, "close": CROP}


def shot(start, end, camera, *who, scene=ROOM, speaks="Ysolde", listeners=None):
    return Shot(start, end, camera, speaks, "", {name: SIZES for name in who}, scene=scene,
                listeners=listeners)


# She speaks from one end to the other. The street is laid twice over her voice.
SHOTS = [
    shot(0, 40, "ysolde", "Ysolde"),
    shot(40, 44, "marceau", "Marceau"),
    shot(44, 60, "ysolde", "Ysolde"),
    shot(60, 80, "rue", "Firmin", scene=STREET),
    shot(80, 100, "ysolde", "Ysolde"),
    shot(100, 104, "marceau", "Marceau"),
    shot(104, 110, "ysolde", "Ysolde"),
    shot(110, SECONDS, "rue", "Firmin", scene=STREET),
]
FACES = [
    Face("M1", "Marceau", 41, 43, "écoute", CROP, stop=2, scene=ROOM),
    Face("M2", "Marceau", 101, 103, "sourit", CROP, stop=4, scene=ROOM),
    Face("F1", "Firmin", 61, 63, "écoute", CROP, stop=2, scene=STREET),
    Face("F2", "Firmin", 71, 73, "sourit", CROP, stop=5, scene=STREET),
]


def told(shots=SHOTS, faces=FACES, voice="Ysolde"):
    words = [TranscriptWord(f"mot{t}", t, t + 0.6) for t in range(SECONDS)]
    talk = Transcript(" ".join(w.word for w in words), words, "fr")
    return Material(talk, build_clauses(talk), {}, Gaps(words, sound_of(talk)), shots=list(shots),
                    faces=list(faces), turns=[(0.0, float(SECONDS), voice)])


def shown_for(m, *spans):
    return {face.who for face in dressing.bank(m, spans)}


def placed(rows, scene):
    return [replace(row, scene=scene) for row in rows]


def blind(rows):
    return placed(rows, None)


def test_somebody_filmed_elsewhere_does_not_listen():
    assert shown_for(told(), (0, 30)) == {"Marceau"}
    # nobody's silences were measured: what a camera shows while she speaks, by the same rule
    listening = dressing.bank(told(faces=()), ((0, 30),))
    assert {(face.who, face.scene) for face in listening} == {("Marceau", ROOM)}


def test_a_picture_laid_over_a_voice_brings_nobody_into_the_room():
    """The street is seen during these words. She is still in the room, and so is he."""
    assert shown_for(told(), (50, 70)) == {"Marceau"}
    assert shown_for(told(), (62, 78)) == {"Marceau"}
    # She has not been seen for too long: nobody knows any more who is with her.
    far = int(110 + SAME_MOMENT)
    assert shown_for(told(), (112, 130)) == {"Marceau"}
    assert shown_for(told(), (far + 1, far + 40)) == set()


def test_around_a_table_nothing_changes():
    around = told(placed(SHOTS, ROOM), placed(FACES, ROOM))
    before = told(blind(SHOTS), blind(FACES))
    for spans in [((0, 30),), ((50, 70),), ((5, 20), (90, 120)), ((150, 190),)]:
        faces = blind(dressing.bank(around, spans))
        assert faces == dressing.bank(before, spans)
        assert {face.who for face in faces} == {"Marceau", "Firmin"}


@pytest.mark.parametrize(
    "m",
    [
        told(blind(SHOTS), blind(FACES)),
        told(SHOTS, blind(FACES)),
        told(blind(SHOTS), FACES),
        *(told(voice=nobody) for nobody in ("", "?", "les deux")),
    ],
)
def test_when_nobody_can_tell_the_place_everybody_is_offered(m):
    assert {face.id for face in dressing.bank(m, ((0, 30),))} >= {"M1", "M2", "F1", "F2"}


def test_the_strong_faces_are_dealt_to_the_clips_of_their_place():
    m = told([*SHOTS[:-1], shot(110, SECONDS, "rue", "Firmin", "Ysolde", scene=STREET)])
    hands = dressing.deal(m, {"room": ((0, 30),), "street": ((150, 190),)})
    assert {name: {face.who for face in hand} for name, hand in hands.items()} == {
        "room": {"Marceau"}, "street": {"Firmin"}}
    assert hands["street"][0].id == "F2" and hands["room"][0].id == "M2"


def test_the_map_says_who_listens_in_a_shot():
    """A camera has a frame for everybody it ever filmed. Firmin walked past it a minute ago."""
    def faces(listeners):
        rows = [shot(t, t + 20, "salle", "Ysolde", "Marceau", "Firmin", listeners=listeners)
                for t in (0, 20)]
        return {face.who for face in dressing.bank(told(rows, ()), ((0, 30),))}

    assert faces(frozenset({"Marceau"})) == {"Marceau"}
    assert faces(frozenset()) == set()
    assert faces(None) == {"Marceau", "Firmin"}, "nobody knows: as before"


def test_two_who_listen_in_one_shot_are_told_apart():
    """They had one name for two faces, and the last one was shown whoever was asked for."""
    three = [shot(t, t + 20, "table", "Ysolde", "Marceau", "Philippine") for t in (0, 20, 40)]
    m = told(three, ())
    faces = dressing.bank(m, ((0, 30),))
    assert len({face.id for face in faces}) == len(faces) == 6
    voice = lay(m, pieces := [Piece(0, 9)])
    cut = Cut(Idea(0, "droit", "", pieces, voice, ((0, 9),)), pieces, voice)
    for face in faces:
        asked = {"pictures": [{"at": "1"}, {"at": "4", "show": face.id}, {"at": "6"}]}
        assert dressing.parse(asked, m, cut, faces).pictures[1].view.who == face.who
