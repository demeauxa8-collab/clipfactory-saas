"""The shot map of a source nobody opened (pipeline/shot_plans.py and shot_cameras.py).

The made-up interview of interview_story.py stands for the video. The tool that measures a real
one is in Swift and is not covered here.
"""

import asyncio
import json
from itertools import pairwise
from types import SimpleNamespace

import pytest
from interview_story import made, talk

from app.pipeline import shot_plans
from app.pipeline.shot_plans import BOTH, read_plans
from app.pipeline.shot_reading import letter


def test_the_map_of_an_interview_nobody_named(tmp_path):
    show = talk()
    plans = made(show, tmp_path)
    # Every shot follows the one before, from the first picture to the last one.
    shots = plans["shots"]
    assert shots[0]["from"] == 0 and shots[-1]["to"] == pytest.approx(show.lasts, abs=0.01)
    assert all(a["to"] == b["from"] for a, b in pairwise(shots))
    # The cameras come by the time they are on screen; the flash belongs to none of them.
    letter = {"guest": "A", "host": "B", "wide": "C"}
    assert [s["camera"] for s in shots] == [
        "T" if end - start < 0.4 else letter[camera] for start, end, camera, _ in show.shots]
    cameras = plans["cameras"]
    assert (cameras["A"]["who"], cameras["B"]["who"]) == ("personne 1", "personne 2")
    assert cameras["C"]["who"] == BOTH and set(cameras["C"]["crops"]) == {
        "personne 1", "personne 2"}
    # Who speaks, also in front of the wide camera where the faces are small.
    for shot, (start, end, _, who) in zip(shots, show.shots, strict=True):
        if end - start > 0.4:
            assert shot["speaks"] == f"personne {who + 1}", start
    said = sum(b - a for a, b, who in plans["turns"] if who == "personne 2")
    assert said == pytest.approx(sum(e - s for s, e, _, who in show.shots if who), abs=2)


def test_a_frame_looks_at_the_right_person(tmp_path):
    plans = made(talk(), tmp_path)
    wide = next(shot for shot in plans["shots"] if shot["camera"] == "C")
    left, right = (wide["crops"][f"personne {n}"]["close"][0] for n in (2, 1))
    assert left == pytest.approx(0.25, abs=0.03) and right == pytest.approx(0.75, abs=0.03)
    for shot in plans["shots"]:
        if shot["camera"] == "T":
            continue
        for crops in ([shot["crops"]] if "wide" in shot["crops"] else shot["crops"].values()):
            for cx, cy, zoom in crops.values():
                assert zoom >= 1 and 81 / 512 / zoom <= cx + 1e-3 <= 1 - 81 / 512 / zoom + 2e-3
                assert 0.5 / zoom <= cy + 1e-3 <= 1 - 0.5 / zoom + 2e-3


def test_the_sun_that_moves_does_not_make_a_new_camera(tmp_path):
    show = talk()
    show.sun = 35.0
    assert set(made(show, tmp_path)["cameras"]) == {"A", "B", "C", "T"}


def test_closed_eyes_are_said_with_their_moment(tmp_path):
    show = talk()
    show.closed = ((9.99, 10.5), (49.99, 51.0))
    closed = made(show, tmp_path)["closed"]
    assert set(closed) == {"personne 1"}
    assert [pytest.approx(span, abs=0.2) for span in show.closed] == closed["personne 1"]
    # Never late: an editor may open right before.
    assert all(got[0] <= real[0] + 0.01 for got, real in zip(
        closed["personne 1"], show.closed, strict=True))


def test_somebody_who_moves_gets_new_frames(tmp_path):
    show = talk()
    show.shift = lambda ms: 0.18 * min(1.0, max(0.0, (ms - 55_000) / 1500))
    shot = made(show, tmp_path)["shots"][2]
    first, second = shot["parts"][0], shot["parts"][-1]
    assert second["crops"]["wide"][0] - first["crops"]["wide"][0] == pytest.approx(0.18, abs=0.04)
    assert first["from"] == shot["from"] and second["to"] == shot["to"]
    # Between the two, no frame holds a face that crosses it: the map says when.
    gone = [edge for spans in shot.get("sort", {}).values() for span in spans for edge in span]
    assert all(55 <= edge <= 57 for edge in gone)


def test_a_portrait_on_a_card_is_not_a_person(tmp_path):
    show = talk()
    show.portrait = True
    cameras = made(show, tmp_path)["cameras"]
    assert cameras["A"]["who"] == "personne 1" and "wide" in cameras["A"]["crops"]


def test_writing_is_said_shot_by_shot(tmp_path):
    show = talk()
    show.writing = {"wide": [{"string": "ANTENNE", "box": [0.42, 0.1, 0.2, 0.08],
                              "confidence": 1}]}
    shots = made(show, tmp_path)["shots"]
    assert {shot["camera"] for shot in shots if shot.get("ecrit")} >= {"C"}
    assert all(shot["ecrit"] is False for shot in shots if shot["camera"] in "AB")
    (words,) = next(shot for shot in shots if shot["camera"] == "C")["ecritures"]
    assert (words["texte"], words["genre"]) == ("ANTENNE", "décor")
    assert words["ou"] == pytest.approx([0.42, 0.1, 0.62, 0.18])


def test_voices_told_apart_by_somebody_else_are_kept(tmp_path):
    show = talk()
    turns = [(start, end, "XY"[who]) for start, end, _, who in show.shots]
    plans = made(show, tmp_path, turns=turns)
    assert [who for _, _, who in plans["turns"]] == [
        f"personne {who + 1}" for *_, who in show.shots]


def test_a_film_of_a_thousand_places_has_a_letter_for_each():
    names = [letter(number) for number in range(20_000)]
    assert names[:2] + names[24:27] + names[649:651] == ["A", "B", "Z", "AA", "AB", "ZZ", "AAA"]
    assert len(set(names)) == len(names) and "T" not in "".join(names)


# --- the board and the names ----------------------------------------------------


def undrawn():
    """A board that nobody draws: only its labels matter to the names."""
    async def boards(reading, source, folder):
        labels = {}
        for number in shot_plans._worth_showing(reading):
            _, faces = shot_plans._shown(reading, number)
            ranked = sorted(faces, key=lambda row: row[1].center_x)
            labels |= {f"{shot_plans.letter(number)}{k + 1}": seat
                       for k, (seat, _) in enumerate(ranked)}
        return [folder / "cameras.jpg"], labels
    return boards


def test_a_model_names_the_people_once(tmp_path, monkeypatch):
    monkeypatch.setattr(shot_plans, "_boards", undrawn())
    calls = []

    def ask(system, text, images=()):
        calls.append(images)
        return json.dumps({
            "people": [{"name": "Invité", "faces": ["A1", "C2"]},
                       {"name": "animateur", "faces": ["B1", "C1"]}],
            "cameras": {"C": {"what": "les deux dans leurs fauteuils", "usable": True}}})

    plans = made(talk(), tmp_path, ask=ask)
    assert len(calls) == 1
    assert plans["cameras"]["A"]["who"] == "invité"
    assert plans["cameras"]["C"]["what"] == "les deux dans leurs fauteuils"
    assert {shot["speaks"] for shot in plans["shots"]} <= {"invité", "animateur", "?"}
    assert set(plans["cameras"]["C"]["crops"]) == {"invité", "animateur"}


@pytest.mark.parametrize("answer", ["not json", "{}", '{"people": [{"faces": ["Z9"]}]}'])
def test_a_model_that_answers_badly_does_not_lose_the_map(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(shot_plans, "_boards", undrawn())
    plans = made(talk(), tmp_path, ask=lambda *a, **k: answer)
    assert plans["cameras"]["A"]["who"] == "personne 1"
    assert len(plans["shots"]) == 12


# --- measuring only what matters ------------------------------------------------


@pytest.fixture
def tool(tmp_path, monkeypatch):
    """The tool, replaced: it answers from the made-up interview and counts its calls."""
    show, calls = talk(), []

    async def run(command, timeout_seconds):
        windows = [tuple(float(edge) / 1000 for edge in command[i + 1].split(":"))
                   for i, word in enumerate(command) if word == "--window"]
        pace = float(command[command.index("--fps") + 1])
        calls.append((pace, windows))
        return 0, json.dumps(show.report(windows, pace)), ""

    async def probe(source):
        return SimpleNamespace(duration_seconds=show.lasts, height=720)

    monkeypatch.setattr(shot_plans, "_run", run)
    monkeypatch.setattr(shot_plans, "probe_media", probe)
    monkeypatch.setattr(shot_plans, "get_settings", lambda: SimpleNamespace(
        facemap_bin="facemap", ffmpeg_bin="ffmpeg"))
    source = tmp_path / "source.mp4"
    source.write_bytes(b"0")
    return SimpleNamespace(show=show, calls=calls, source=str(source),
                           workdir=str(tmp_path / "work"))


def test_only_the_passages_are_measured(tool):
    plans = asyncio.run(read_plans(tool.source, workdir=tool.workdir, spans=[(32, 34), (80, 90)]))
    assert tool.calls == [(25, [(30.0, 36.0), (78.0, 92.0)])]
    covered = [(shot["from"], shot["to"]) for shot in plans["shots"]]
    assert covered[0][0] == 30.0 and covered[-1][1] == 92.0
    assert not any(a < 60 < b for a, b in covered)


def test_a_whole_source_already_measured_stays_whole_and_gets_finer(tool):
    whole = asyncio.run(read_plans(tool.source, workdir=tool.workdir))
    finer = asyncio.run(read_plans(tool.source, workdir=tool.workdir, spans=[(80, 90)]))
    again = asyncio.run(read_plans(tool.source, workdir=tool.workdir, spans=[(80, 90)]))
    assert [pace for pace, _ in tool.calls] == [6, 25]  # nothing is measured twice
    assert again == finer
    assert [s["camera"] for s in finer["shots"]] == [s["camera"] for s in whole["shots"]]
    assert finer["shots"][-1]["to"] == whole["shots"][-1]["to"]


def test_a_tool_that_fails_says_why(tool, monkeypatch):
    async def broken(command, timeout_seconds):
        return 1, "", "facemap: cannot read the video file\n"

    monkeypatch.setattr(shot_plans, "_run", broken)
    with pytest.raises(RuntimeError, match="cannot read the video file"):
        asyncio.run(read_plans(tool.source, workdir=tool.workdir))
