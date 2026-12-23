"""The shot map of a source nobody opened (pipeline/shot_plans.py and shot_cameras.py).

A made-up interview stands for the video: two people, three cameras, lips, voices, eyelids
and a lamp whose light changes during the afternoon. The tool that measures a real one is in
Swift and is not covered here.
"""

import asyncio
import json
import random
from itertools import pairwise
from types import SimpleNamespace

import pytest

from app.pipeline import shot_plans
from app.pipeline.shot_plans import BOTH, plans_from, read_plans

STEP = 1000 / 6
VOICES = ((1.0, -0.5, 0.3, 0.0), (-0.2, 0.7, -0.6, 0.5))
CLOTHES = (((60, 128, 128), (140, 118, 146), (200, 126, 130)),
           ((25, 128, 128), (110, 118, 142), (40, 128, 128)))
# Who each camera shows, where, how large: a face for each, and two of them in the wide one.
CAMERAS = {"guest": {0: (0.55, 0.30)}, "host": {1: (0.42, 0.30)},
           "wide": {1: (0.25, 0.12), 0: (0.75, 0.12)}}


class Interview:
    """``shots``: camera, seconds, who speaks."""

    def __init__(self, shots, *, seed=4, sun=0.0):
        self.draw = random.Random(seed)
        self.decors = {name: [self.draw.uniform(40, 200) for _ in range(144)]
                       for name in CAMERAS}
        self.tints = {name: [self.draw.uniform(120, 136) for _ in range(24)] for name in CAMERAS}
        self.shots, at = [], 0.0
        for camera, lasts, speaks in shots:
            self.shots.append((at, at + lasts, camera, speaks))
            at += lasts
        self.lasts, self.sun = at, sun
        self.closed = ()  # seconds: when the guest's eyes are closed
        self.shift = lambda ms: 0.0  # how far the guest moved
        self.writing = {}  # camera -> the lines read in it
        self.portrait = False  # a printed face beside the guest

    def speaker(self, seconds):
        return next(who for start, end, _, who in self.shots if start <= seconds < end)

    def face(self, who, ms, x, tall, speaks, both):
        x += self.shift(ms) if who == 0 else 0.0
        x += self.draw.gauss(0, 0.002)
        wide, top = tall * 9 / 16, 0.24 + self.draw.gauss(0, 0.002)
        shut = who == 0 and any(a <= ms / 1000 < b for a, b in self.closed)
        lid = 0.01 if shut else 0.045 + self.draw.gauss(0, 0.002)
        eyes = top + 0.3 * tall
        return {
            "box": [x - wide / 2, top, wide, tall], "confidence": 1, "yaw": 0,
            "eyes": [[x - 0.2 * wide, eyes], [x + 0.2 * wide, eyes]],
            "mouth": self.draw.uniform(0.02, 0.12) if speaks else 0.02,
            "marks": {"lids": [lid, lid], "chin": [x, top + 1.1 * tall]},
            "head": [x - 0.6 * wide, top - 0.45 * tall, x + 0.6 * wide],
            "colours": [list(part) for part in CLOTHES[who]],
            **({"stir": [6.0 if speaks else 0.6, 0.6]} if both else {}),
        }

    def report(self, windows=None, pace=6.0):
        windows = windows or [(0.0, self.lasts)]
        out = []
        for start, end in windows:
            frames, ms = [], start * 1000
            while ms < end * 1000 - 1:
                _, _, camera, speaks = next(
                    shot for shot in self.shots if shot[0] <= ms / 1000 < shot[1])
                people = CAMERAS[camera]
                sun = self.sun * ms / 1000 / self.lasts
                faces = [self.face(who, ms, x, tall, who == speaks, len(people) > 1)
                         for who, (x, tall) in people.items()]
                if self.portrait and camera == "guest":
                    printed = self.face(0, ms, 0.85, 0.12, False, False)
                    printed["box"] = [0.82, 0.3, 0.0675, 0.12]
                    printed["marks"]["lids"] = [0.04, 0.04]
                    faces.append(printed)
                frames.append({
                    "ms": round(ms, 1), "faces": faces,
                    "tones": [*(value + sun + self.draw.gauss(0, 2)
                                for value in self.decors[camera]), *self.tints[camera]],
                    "text": self.writing.get(camera, []),
                })
                ms += 1000 / pace
            changes = [
                {"ms": begins * 1000, "before_ms": begins * 1000 - 40, "amount": 40.0,
                 "usual": 1.0} for begins, *_ in self.shots if start < begins < end]
            voice = []
            for step in range(round((end - start) * 10)):
                who = self.speaker(min(self.lasts - 0.01, start + (step + 0.5) / 10))
                voice.append([10.0, *(v + self.draw.gauss(0, 0.6) for v in VOICES[who])])
            out.append({"start_ms": start * 1000, "end_ms": end * 1000, "frames": frames,
                        "changes": changes, "voice": voice})
        return {"version": 3, "decoder": "test", "width": 1280, "height": 720, "windows": out}


def talk():
    """Three minutes and a half: the wide camera comes back, always with somebody to hear."""
    return Interview([
        ("guest", 30, 0), ("host", 6, 1), ("guest", 40, 0), ("wide", 8, 1), ("wide", 0.2, 0),
        ("guest", 35, 0), ("host", 8, 1), ("wide", 9, 0), ("guest", 45, 0), ("host", 20, 1),
        ("wide", 7, 1), ("guest", 20, 0),
    ])


def made(show, tmp_path, *, report=None, **kwargs):
    return asyncio.run(plans_from(report or show.report(), workdir=tmp_path, **kwargs))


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


# --- the board and the names ----------------------------------------------------


def undrawn():
    """A board that nobody draws: only its labels matter to the names."""
    async def boards(reading, source, folder):
        labels = {}
        for number in shot_plans._worth_showing(reading):
            _, faces = shot_plans._shown(reading, number)
            ranked = sorted(faces, key=lambda row: row[1].center_x)
            labels |= {f"{shot_plans._letter(number)}{k + 1}": seat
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
