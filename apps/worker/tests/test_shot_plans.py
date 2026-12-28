"""The shot map of a source nobody opened (pipeline/shot_plans.py and shot_cameras.py).

The made-up interview of interview_story.py stands for the video. The tool that measures a real
one is in Swift and is not covered here.
"""

import asyncio
import gzip
import json
import os
from itertools import chain, groupby, pairwise
from types import SimpleNamespace

import pytest
from interview_story import CAMERAS, HOST, STRANGER, Interview, made, talk
from structlog.testing import capture_logs

from app.pipeline import shot_plans
from app.pipeline.face_map import Face
from app.pipeline.shot_plans import read_plans
from app.pipeline.shot_reading import BOTH, edges_of, letter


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


def test_a_camera_answers_the_same_way_in_all_its_shots(tmp_path):
    """By name when it films several people, even while one of them is away. With the values
    themselves when it films one person, or strangers that have no name to be told by."""
    show = Interview([
        ("guest", 30, 0), ("wide", 8, 1), ("crowd", 1.4, 0), ("host", 20, 1), ("wide", 9, 0),
        ("crowd, one away", 1.4, 0), ("guest", 45, 0), ("wide, guest away", 8, 1),
        ("guest", 60, 0), ("host", 6, 1),
    ], cameras={
        "wide, guest away": {HOST: CAMERAS["wide"][HOST]},
        "crowd": {3: (0.3, 0.3), 4: (0.7, 0.3)}, "crowd, one away": {3: (0.3, 0.3)},
    }, clothes={
        3: ((90, 110, 150), (90, 112, 150), (90, 160, 100)),
        4: ((160, 140, 110), (170, 140, 120), (110, 100, 170)),
    })
    plans = made(show, tmp_path)
    shots = {row[2]: shot for row, shot in zip(show.shots, plans["shots"], strict=True)}
    both, away = shots["wide"], shots["wide, guest away"]
    assert away["camera"] == both["camera"]
    for key in ("crops", "eyes_y", "face_y", "zoom_max"):
        assert set(away[key]) == set(both[key]) == {"personne 1", "personne 2"}
    # A title needs to know where they are, and nobody saw the guest during that shot.
    assert (set(both["titled"]), set(away["titled"])) == (set(both["crops"]), {"personne 2"})
    assert shots["crowd"]["camera"] == shots["crowd, one away"]["camera"]
    for name in ("guest", "crowd", "crowd, one away"):
        assert set(shots[name]["crops"]) == {"wide", "medium", "close"}
        assert set(shots[name]["titled"]) == {"crop", "eyes_y", "face_y", "zoom_max"}


def test_the_sun_that_moves_does_not_make_a_new_camera(tmp_path):
    show = talk()
    show.sun = 35.0
    assert set(made(show, tmp_path)["cameras"]) == {"A", "B", "C", "T"}


def test_every_face_is_said_each_time_somebody_looked(tmp_path):
    """Two in front of the wide camera, whoever speaks, from the hair down to the chin."""
    show = talk()
    plans = made(show, tmp_path)
    instants = {at: [row[1:] for row in rows]
                for at, rows in groupby(plans["faces"], lambda row: row[0])}
    assert len(instants) > 5 * show.lasts, "several times a second"
    for shot in plans["shots"]:
        for at in (at for at in instants if shot["from"] + 0.1 < at < shot["to"] - 0.1):
            if shot["camera"] != "T":
                assert len(instants[at]) == (2 if shot["camera"] == "C" else 1)
    for left, right, crown, brows, mouth, chin in chain(*instants.values()):
        assert 0 < left < right < 1 and 0 < crown < brows < mouth < chin < 1
    host, guest = sorted(instants[80.0])
    assert host[0] < 0.25 < host[1] and guest[0] < 0.75 < guest[1]


@pytest.mark.parametrize("measured", [
    {},
    {"brows": ((0.42, 0.33), (0.55, 0.32)), "lips": ((0.45, 0.62), (0.5, 0.66)), "chin": 0.72},
    {"brows": ((0.42, 0.33),), "lips": ((0.45, 0.62), (0.5, 0.76)), "chin": 0.72},  # it yawns
    {"brows": ((0.42, 0.68),), "lips": ((0.45, 0.35), (0.5, 0.31)), "chin": 0.3},  # head down
])
def test_a_face_goes_from_the_eyebrows_to_the_chin_whatever_was_measured(measured):
    left, right, crown, brows, mouth, chin = edges_of(Face(0.4, 0.3, 0.2, 0.4, **measured))
    points = [y for name in ("brows", "lips") for _, y in measured.get(name, ())]
    assert (left, right) == pytest.approx((0.4, 0.6))
    assert crown <= brows < mouth <= chin and brows < 0.35 and mouth > 0.6
    assert all(brows < y <= mouth for y in points)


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


def slides():
    """Pictures that melt into one another in the middle of a sentence: a photo of somebody else, a
    building, then the guest again."""
    show = Interview([
        ("guest", 20, 0), ("photo", 5, 0), ("building", 4, 0), ("guest", 21, 0),
    ], cameras={"photo": {STRANGER: (0.25, 0.4)}, "building": {}})
    show.melts = {20: 1.0, 25: 1.0, 29: 0.6}
    return show


def test_a_picture_that_melts_into_another_is_another_shot(tmp_path):
    plans = made(slides(), tmp_path)
    assert [shot["from"] for shot in plans["shots"]] == [0, 20, 25, 29]
    guest, photo, building, back = plans["shots"]
    assert guest["camera"] == back["camera"]
    # The photo has frames of its own. Nobody is in the building, though a face showed through when
    # it came, and another one when it went.
    assert [crop[0] for crop in photo["crops"].values()] == pytest.approx([0.25] * 3, abs=0.03)
    assert [plans["cameras"][shot["camera"]]["who"] for shot in (guest, photo, building)] == [
        "personne 1", "personne 2", "?"]
    assert building["crops"] is None


def test_a_dissolve_beside_a_cut_is_the_same_change(tmp_path):
    cut = made(talk(), tmp_path)["shots"]
    show = talk()
    report = show.report()
    for window in report["windows"]:
        window["melts"] = [
            {"ms": change["ms"] + 160, "start_ms": change["ms"] - 40,
             "end_ms": change["ms"] + 360, "amount": 40.0} for change in window["changes"]]
    assert [s["from"] for s in made(show, tmp_path, report=report)["shots"]] == [
        s["from"] for s in cut]


def test_a_report_of_a_tool_that_saw_no_dissolve_is_still_read(tmp_path):
    report = talk().report()
    for window in report["windows"]:
        del window["melts"]
    assert made(talk(), tmp_path, report=report)["shots"] == made(talk(), tmp_path)["shots"]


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
        return SimpleNamespace(duration_seconds=show.lasts, height=720, has_audio=True)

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
    assert [pace for pace, _ in tool.calls] == [6, 6, 6, 25]  # nothing is measured twice
    assert again == finer
    assert [s["camera"] for s in finer["shots"]] == [s["camera"] for s in whole["shots"]]
    assert finer["shots"][-1]["to"] == whole["shots"][-1]["to"]


def test_a_passage_after_the_end_is_refused(tool):
    with pytest.raises(RuntimeError, match="a passage at 500"):
        asyncio.run(read_plans(tool.source, workdir=tool.workdir, spans=[(80, 90), (500, 510)]))
    assert tool.calls == []


def test_no_passage_is_the_whole_source(tool):
    asyncio.run(read_plans(tool.source, workdir=tool.workdir, spans=[]))
    assert tool.calls == [(6, [(0.0, 91.0)]), (6, [(74.0, 167.0)]),
                          (6, [(150.0, pytest.approx(tool.show.lasts))])]


def test_three_looks_at_once_say_what_a_single_one_would(tool, tmp_path, monkeypatch):
    tool.show.melts = {136.2: 1.0}
    whole = tool.show.report()

    def alone(windows, pace):
        """One look at a part. It knows nothing of what came before: the writing it had no reason
        to read yet is read again, until a cut where every look starts afresh."""
        [(start, end)], [seen] = windows, whole["windows"]
        changes = [cut for cut in seen["changes"] if start < cut["ms"] / 1000 < end]
        afresh = changes[0]["ms"] if start else 0
        frames = [frame | ({"text": ["again"]} if frame["ms"] < afresh else {})
                  for frame in seen["frames"] if start <= frame["ms"] / 1000 < end]
        return whole | {"windows": [{
            "start_ms": start * 1000, "end_ms": end * 1000, "frames": frames, "changes": changes,
            "melts": [melt for melt in seen["melts"] if start < melt["ms"] / 1000 < end],
            "voice": seen["voice"][round(start * 10):round(end * 10)]}]}

    monkeypatch.setattr(tool.show, "report", alone)
    joined = asyncio.run(
        shot_plans._look(tool.source, [(0.0, tool.show.lasts)], tmp_path, "whole", 6))
    assert len(tool.calls) == 3
    [window], [single] = joined["windows"], whole["windows"]
    again = [frame["ms"] / 1000 for frame in window["frames"] if frame["text"] == ["again"]]
    # The first hands over on the cut at 76 s. Nobody cuts for a while after 152 s: right there.
    assert (min(again), max(again)) == (152, pytest.approx(181.2, abs=0.2))
    assert [{**frame, "text": []} for frame in window["frames"]] == single["frames"]
    assert {**window, "frames": []} == {**single, "frames": []} and window["melts"]


def test_a_short_video_is_looked_at_once(tool, tmp_path):
    asyncio.run(shot_plans._look(tool.source, [(0.0, 119.0)], tmp_path, "whole", 6))
    assert tool.calls == [(6, [(0.0, 119.0)])]


@pytest.mark.parametrize("damage", [
    lambda kept: kept[:-20],  # the machine stopped while it was written
    lambda kept: b"",
    lambda kept: b"something else",
    lambda kept: kept[:60] + bytes(40) + kept[100:],
    lambda kept: gzip.compress(b'{"asked": '),
])
def test_a_measure_that_was_damaged_is_made_again(tool, tmp_path, damage):
    def look():
        return asyncio.run(shot_plans._look(tool.source, [(0.0, 9.0)], tmp_path, "whole", 6))

    first, kept = look(), tmp_path / "whole.json.gz"
    assert look() == first and len(tool.calls) == 1
    kept.write_bytes(damage(kept.read_bytes()))
    with capture_logs() as said:
        again = look()
    assert [row["event"] for row in said] == ["shot_plans.kept_file_unreadable"]
    assert look() == again and len(tool.calls) == 2  # and the new one is kept


def test_a_write_that_stops_in_the_middle_leaves_what_was_there(tmp_path, monkeypatch):
    """The worker is killed while it writes: the next one must not trip over half a file."""
    def killed(_, file):
        file.write('{"asked": 1, "rep')
        file.flush()
        raise KeyboardInterrupt

    kept = tmp_path / "whole.json.gz"
    shot_plans._keep(kept, {"asked": 1, "report": "the first"})
    monkeypatch.setattr(json, "dump", killed)
    for path in (kept, tmp_path / "never.json.gz"):
        with pytest.raises(KeyboardInterrupt):
            shot_plans._keep(path, {"asked": 1, "report": "the second"})
    assert shot_plans._kept(kept, 1) == "the first"
    assert os.listdir(tmp_path) == ["whole.json.gz"]


def test_a_full_disk_does_not_lose_the_map(tool, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(json, "dump", full)
    with capture_logs() as said:
        assert asyncio.run(read_plans(tool.source, workdir=tool.workdir))["shots"]
    assert [row["event"] for row in said] == ["shot_plans.not_kept"]
    assert os.listdir(tool.workdir) == []  # not even half a file


def test_a_sound_nobody_could_read_is_said(tool, monkeypatch):
    report = tool.show.report

    def mute(*asked):
        found = report(*asked)
        return found | {"windows": [window | {"voice": []} for window in found["windows"]]}

    monkeypatch.setattr(tool.show, "report", mute)
    with capture_logs() as said:
        plans = asyncio.run(read_plans(tool.source, workdir=tool.workdir))
    assert {shot["speaks"] for shot in plans["shots"]} == {"?"} and plans["turns"] == []
    assert [row["event"] for row in said] == ["shot_plans.no_sound"]


def test_pictures_macos_gave_up_reading_are_said_and_the_rest_is_kept(tool, monkeypatch):
    minute = [(0.0, 60.0)]
    report = json.loads(json.dumps(tool.show.report(minute)))
    monkeypatch.setattr(tool.show, "report", lambda *_: report | {"unread": 3})
    with capture_logs() as said:
        assert asyncio.run(shot_plans._measured(tool.source, minute, 6, 20)) == report
    assert [(row["event"], row["pictures"]) for row in said] == [("shot_plans.unread", 3)]


def test_a_tool_that_fails_says_why(tool, monkeypatch):
    async def broken(command, timeout_seconds):
        return 1, "", "facemap: cannot read the video file\n"

    monkeypatch.setattr(shot_plans, "_run", broken)
    with pytest.raises(RuntimeError, match="cannot read the video file"):
        asyncio.run(read_plans(tool.source, workdir=tool.workdir))
