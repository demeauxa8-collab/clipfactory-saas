"""The board of the cameras and the names a model gives (pipeline/shot_board.py).

The made-up interview of interview_story.py stands for the video, and a grey picture for what is
in it: what matters is what is drawn over it, and what an answer does to the map.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from interview_story import Interview, made, talk
from PIL import Image
from structlog.testing import capture_logs

from app.pipeline import shot_board
from app.pipeline.shot_reading import BOTH, letter


def undrawn():
    """A board that nobody draws: only its labels matter to the names."""
    async def boards(reading, source, folder):
        labels = {}
        for number in shot_board._worth_showing(reading):
            _, faces = shot_board._shown(reading, number)
            ranked = sorted(faces, key=lambda row: row[1].center_x)
            labels |= {f"{letter(number)}{k + 1}": seat
                       for k, (seat, _) in enumerate(ranked)}
        return [folder / "cameras.jpg"], labels
    return boards


@pytest.mark.parametrize("wrapped", [
    json.dumps, lambda said: f"Voici :\n```json\n{json.dumps(said)}\n```", lambda said: said,
    lambda said: {"json": said, "cost": 0.01}, lambda said: {"text": json.dumps(said)},
])
def test_an_answer_is_read_whatever_is_around_it(wrapped):
    said = {"people": [{"name": "invité", "faces": ["A1"]}], "cameras": {"A": {"usable": True}}}
    assert shot_board._object(wrapped(said)) == said


@pytest.mark.parametrize("waits", [False, True])
def test_a_model_names_the_people_once(tmp_path, monkeypatch, waits):
    monkeypatch.setattr(shot_board, "_boards", undrawn())
    calls = []

    def ask(system, text, images=()):
        calls.append(images)
        return json.dumps({
            "people": [{"name": "Invité", "faces": ["A1", "C2"]},
                       {"name": "animateur", "faces": ["B1", "C1"]}],
            "cameras": {"C": {"what": "les deux dans leurs fauteuils", "usable": True}}})

    async def slow(*asked, **more):
        return ask(*asked, **more)

    plans = made(talk(), tmp_path, ask=slow if waits else ask)
    assert calls == [[str(tmp_path / "cameras.jpg")]]
    assert plans["cameras"]["A"]["who"] == "invité"
    assert plans["cameras"]["C"]["what"] == "les deux dans leurs fauteuils"
    assert {shot["speaks"] for shot in plans["shots"]} <= {"invité", "animateur", "?"}
    assert set(plans["cameras"]["C"]["crops"]) == {"invité", "animateur"}


@pytest.mark.parametrize("answer", ["not json", "{}", '{"people": [{"faces": ["Z9"]}]}'])
def test_a_model_that_answers_badly_does_not_lose_the_map(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(shot_board, "_boards", undrawn())
    plans = made(talk(), tmp_path, ask=lambda *a, **k: answer)
    assert plans["cameras"]["A"]["who"] == "personne 1"
    assert len(plans["shots"]) == 12


def test_an_answer_that_fails_halfway_does_not_lose_the_map(tmp_path, monkeypatch):
    """It takes the guest of the wide camera for the host, which makes a third person, then says
    what the cameras are in a way nobody can read."""
    monkeypatch.setattr(shot_board, "_boards", undrawn())
    plans = made(talk(), tmp_path, ask=lambda *a, **k: {
        "people": [{"name": "invité", "faces": ["A1"]}, {"name": "animateur", "faces": ["C2"]}],
        "cameras": ["C"]})
    assert len(plans["shots"]) == 12
    assert {person["id"] for person in plans["persons"]} == {
        "personne 1", "personne 2", "personne 3"}


def test_a_face_nobody_names_is_a_poster(tmp_path, monkeypatch):
    """Somebody else has a name in the same camera; without one, everybody is somebody."""
    monkeypatch.setattr(shot_board, "_boards", undrawn())
    show = talk()
    poster = made(show, tmp_path, ask=lambda *a, **k: {
        "people": [{"name": "invité", "faces": ["A1", "C2"]}]})
    assert set(poster["cameras"]["C"]["crops"]) == {"wide", "medium", "close"}
    assert poster["cameras"]["C"]["who"] == "invité"
    nobody = made(show, tmp_path, ask=lambda *a, **k: {
        "people": [{"name": "invité", "faces": ["A1"]}]})
    assert len(nobody["cameras"]["C"]["crops"]) == 2


def test_only_a_picture_without_the_people_is_useless(tmp_path, monkeypatch):
    """With more cameras than letters: camera A and camera AA are not the same one."""
    monkeypatch.setattr(shot_board, "_boards", undrawn())
    places = {f"place {n}": {} for n in range(24)}
    show = Interview([("card", 60, 0), *((name, 40 - n, 0) for n, name in enumerate(places)),
                      ("guest", 10, 0), ("host", 9, 1)], cameras={"card": {}, **places})
    plans = made(show, tmp_path, ask=lambda *a, **k: {
        "people": [{"name": "invité", "faces": ["AA1"]}],
        "cameras": {"A": {"what": "un carton", "usable": False},
                    "AA": {"what": "l'invité chez lui", "usable": False}}})
    card, guest = plans["cameras"]["A"], plans["cameras"]["AA"]
    assert (card["what"], card["who"], guest["who"]) == ("un carton", "?", "invité")
    assert next(s for s in plans["shots"] if s["camera"] == "A")["crops"] is None
    assert next(s for s in plans["shots"] if s["camera"] == "AA")["crops"]


@pytest.fixture
def camera(monkeypatch):
    """The tool that takes a picture out of the video, replaced: a grey one, or none at all."""
    taken = []

    async def take(command):
        *_, path = command
        taken.append((Path(path).stem, float(command[command.index("-ss") + 1])))
        if Path(path).stem == "camera-B":
            return 1, "", "end of file"
        Image.new("RGB", (560, 315), (90, 90, 90)).save(path)
        return 0, "", ""

    monkeypatch.setattr(shot_board, "_run", take)
    monkeypatch.setattr(shot_board, "get_settings", lambda: SimpleNamespace(ffmpeg_bin="ffmpeg"))
    return taken


def yellow(picture, box):
    """Is there something written, or a line, in this part of the page?"""
    return any(red - blue > 80 for _, (red, _, blue) in picture.crop(box).getcolors(99_999))


def test_the_board_shows_every_camera_and_a_number_on_every_face(tmp_path, camera):
    show, asked = talk(), []

    def ask(system, text, images):
        for path in images:
            with Image.open(path) as page:
                asked.append(page.convert("RGB"))
        return {"people": [{"name": "invité", "faces": ["A1", "C2"]},
                           {"name": "animatrice", "faces": ["C1"]}]}

    with capture_logs() as said:
        plans = made(show, tmp_path, ask=ask)
    (page,) = asked
    assert page.size == (3 * 560, 315)
    # The letter of the cameras, but for the one whose picture could not be taken.
    assert [yellow(page, (at, 0, at + 40, 40)) for at in (0, 560, 1120)] == [True, False, True]
    assert [row["event"] for row in said] == ["shot_board.no_picture"]
    # The guest is at the right of the wide camera: a frame around the face, its number under it.
    left, top, wide, tall = 1120 + 560 * 0.75 - 19, 315 * 0.24, 38, 38
    assert yellow(page, (left - 4, top + 8, left + 4, top + tall - 8))
    assert not yellow(page, (left + 6, top + 6, left + wide - 6, top + tall - 6))
    assert yellow(page, (left, top + tall + 6, left + 40, top + tall + 34))
    assert plans["cameras"]["C"]["who"] == BOTH
    assert set(plans["cameras"]["C"]["crops"]) == {"invité", "animatrice"}
    # Every picture is of the longest shot of its camera, and only the page stays.
    longest = [max((end - start, start, end) for start, end, name, _ in show.shots if name == of)
               for of in ("guest", "host", "wide")]
    assert [name for name, _ in camera] == ["camera-A", "camera-B", "camera-C"]
    assert all(start < at < end for (_, at), (_, start, end) in zip(camera, longest, strict=True))
    assert {path.name for path in tmp_path.iterdir()} == {"cameras.jpg", "names.json"}


def test_a_film_of_many_places_shows_the_ones_of_the_passages(tmp_path, camera):
    places = {f"place {n}": {} for n in range(50)}
    show = Interview([(name, 30 - n / 2, 0) for n, name in enumerate(places)],
                     cameras=places)
    pages = []
    made(show, tmp_path, ask=lambda *a, images: pages.append(images) or "{}",
         spans=[(show.lasts - 40, show.lasts)])
    assert [Path(path).name for path in pages[0]] == [
        "cameras.jpg", "cameras-2.jpg", "cameras-3.jpg"]
    assert len(camera) == 36
    assert len([at for _, at in camera if at > show.lasts - 40]) == 6  # all of that passage
