"""Who the crop holds, decided from measured faces (pipeline/face_map.py).

The reports are written by hand, so every rule is checked without a Mac, a video or
the picture of anybody. The tool that measures them, in Swift, is not covered here.
"""

import asyncio
import json
import random
from types import SimpleNamespace

import pytest
import structlog

from app.models import (
    JobContext,
    MontageCandidate,
    MontageSegment,
    SegmentVision,
    Transcript,
    TranscriptWord,
    VisionResult,
)
from app.pipeline import face_map, runner
from app.pipeline.crop_path import center_at
from app.pipeline.face_map import FaceMap, map_faces

STEP = 1000 / 6
SPOKEN = [TranscriptWord("mot", 0.0, 60.0)]


def face(center, *, height=0.25, mouth=0.02, eye_line=0.35):
    """A square face of a 16:9 picture, as the tool reports it."""
    width = height * 9 / 16
    return {
        "box": [center - width / 2, eye_line - 0.3 * height, width, height],
        "eyes": [[center - 0.2 * width, eye_line], [center + 0.2 * width, eye_line]],
        "mouth": mouth, "yaw": 0, "confidence": 1,
    }


def report(*frames, changes=(), width=1280, height=720):
    """One window: ``frames`` are lists of faces, one per sample."""
    samples = [
        frame if isinstance(frame, dict) else {"ms": index * STEP, "faces": frame}
        for index, frame in enumerate(frames)
    ]
    return {
        "version": 1, "decoder": "test", "width": width, "height": height,
        "windows": [{"start_ms": 0, "end_ms": samples[-1]["ms"], "frames": samples,
                     "changes": list(changes)}],
    }


def cut(index, *, amount=40.0, usual=1.0):
    """The source changes camera between samples ``index - 1`` and ``index``."""
    return {"ms": index * STEP, "before_ms": index * STEP - 40, "amount": amount, "usual": usual}


def built(*frames, words=SPOKEN, **kwargs):
    found = FaceMap.from_report(report(*frames, **kwargs), words)
    return found, found.windows[0][-1].end / 1000


def talking(center, index, **kwargs):
    return face(center, mouth=0.02 if index % 2 else 0.08, **kwargs)


# --- the same face, the same number --------------------------------------------


def test_a_face_keeps_its_number_through_missed_samples():
    seen = [[face(0.40)], [face(0.41)], [], [], [], [face(0.44)], [face(0.45)]]
    found, _ = built(*seen)
    (scene,) = found.windows[0]
    assert [len(track.seen) for track in scene.tracks] == [4]


def test_two_faces_side_by_side_never_swap_numbers():
    # They lean towards each other: the closest pair wins, whatever the order found.
    frames = [[face(0.30 + 0.01 * i), face(0.70 - 0.01 * i)][:: (-1) ** i] for i in range(12)]
    found, _ = built(*frames)
    left, right = found.windows[0][0].tracks if (
        found.windows[0][0].tracks[0].seen[0][1].center_x < 0.5
    ) else reversed(found.windows[0][0].tracks)
    assert [round(f.center_x, 2) for _, f in left.seen] == [
        round(0.30 + 0.01 * i, 2) for i in range(12)]
    assert [round(f.center_x, 2) for _, f in right.seen] == [
        round(0.70 - 0.01 * i, 2) for i in range(12)]


def test_a_number_never_crosses_a_cut_of_the_source():
    # Same place, same size: only the source says it is another picture.
    found, end = built(*[[face(0.5)]] * 12, changes=[cut(6)])
    assert [len(scene.tracks) for scene in found.windows[0]] == [1, 1]
    # Between the last frame of one camera and the first one of the next.
    assert found.cuts(0, end) == [pytest.approx((6 * STEP - 20) / 1000)]


def test_a_pan_a_scroll_or_a_flicker_is_not_a_cut():
    changes = [cut(3, amount=30, usual=9), cut(5, amount=9, usual=0.1)]
    found, end = built(*[[face(0.5)]] * 12, changes=changes)
    assert found.cuts(0, end) == []


def test_faces_that_all_change_place_are_a_cut_even_in_a_dissolve():
    found, end = built(*[[face(0.25)]] * 6, *[[face(0.75)]] * 6)
    assert found.cuts(0, end) == [pytest.approx(5.5 * STEP / 1000)]
    # One of two faces that stays proves the camera is the same.
    found, end = built(*[[face(0.25), face(0.5)]] * 6, *[[face(0.75), face(0.5)]] * 6)
    assert found.cuts(0, end) == []


def test_a_jump_cut_is_seen_between_two_neighbouring_frames():
    # The tool looks at both sides of a suspicious change, one frame apart. Nobody
    # moves by a third of their face in one frame.
    def frames(jump):
        return [
            *({"ms": i * STEP, "faces": [face(0.40)]} for i in range(6)),
            {"ms": 6 * STEP, "faces": [face(0.40 + jump)]},
            {"ms": 6 * STEP + 40, "faces": [face(0.40 + jump + 0.05)]},
            *({"ms": i * STEP, "faces": [face(0.45)]} for i in range(7, 12)),
        ]
    found, end = built(*frames(0.0))
    assert found.cuts(0, end) == [pytest.approx((6 * STEP + 20) / 1000)]


def test_somebody_passing_behind_is_neither_a_cut_nor_the_speaker():
    # The speaker turns away for a second, a passer-by is the only face in sight.
    away = [[face(0.80, height=0.09)]] * 6
    found, end = built(*[[face(0.30)]] * 12, *away, *[[face(0.32)]] * 12)
    assert found.cuts(0, end) == []
    framing = found.framing(0, end)
    assert framing.center_x == pytest.approx(0.31, abs=0.02)
    assert framing.people == 1


# --- who speaks ------------------------------------------------------------------


def test_the_moving_mouth_is_held_not_the_largest_face():
    frames = [[face(0.70, height=0.30), talking(0.25, i, height=0.22)] for i in range(18)]
    found, end = built(*frames)
    assert found.framing(0, end).center_x == pytest.approx(0.25, abs=0.01)
    assert found.framing(0, end).people == 2


def test_a_mouth_that_moves_in_silence_proves_nothing():
    # Chewing, laughing: nobody speaks yet, so the largest face is held.
    frames = [[face(0.70, height=0.30), talking(0.25, i, height=0.22)] for i in range(18)]
    found, end = built(*frames, words=[TranscriptWord("loin", 50.0, 51.0)])
    assert found.framing(0, end).center_x == pytest.approx(0.70, abs=0.01)


def test_two_quiet_faces_leave_the_largest_and_most_central_one():
    frames = [[face(0.15, height=0.24), face(0.55, height=0.25)]] * 12
    found, end = built(*frames)
    assert found.framing(0, end).center_x == pytest.approx(0.55, abs=0.01)


def test_the_shaking_lips_of_a_tiny_background_face_are_not_speech():
    frames = [[face(0.40, height=0.30), talking(0.80, i, height=0.10)] for i in range(18)]
    found, end = built(*frames)
    assert found.framing(0, end).center_x == pytest.approx(0.40, abs=0.01)


def test_each_camera_of_the_source_has_its_own_speaker():
    # The one who listens is the largest face of both cameras.
    first = [[talking(0.30, i), face(0.70, height=0.30)] for i in range(12)]
    second = [[talking(0.60, i), face(0.20, height=0.30)] for i in range(12)]
    found, end = built(*first, *second, changes=[cut(12)])
    assert found.framing(0, 11 * STEP / 1000).center_x == pytest.approx(0.30, abs=0.01)
    assert found.framing(12 * STEP / 1000, end).center_x == pytest.approx(0.60, abs=0.01)


def exchange(left, right, *, seconds=8):
    """Two people in one shot of one camera: the left one speaks first, then the other."""
    count = int(seconds * 6)
    return [
        [talking(left, i), face(right)] if i < count / 2 else [face(left), talking(right, i)]
        for i in range(count)
    ]


def test_the_crop_goes_to_whoever_speaks_next_in_the_same_shot():
    found, end = built(*exchange(0.2, 0.8))
    first, second = found.track(0, end)
    assert centers((first, second)) == [
        [pytest.approx(0.2, abs=0.01)], [pytest.approx(0.8, abs=0.01)]]
    assert second.keys[0][0] == pytest.approx(4000, abs=400)
    assert found.cuts(0, end) == []  # the camera did not change


def test_the_last_word_of_a_shot_does_not_move_the_crop():
    # The other one starts to speak less than a second before the shot ends.
    found, _ = built(*exchange(0.2, 0.8))
    assert centers(found.track(1.0, 4.5)) == [[pytest.approx(0.2, abs=0.01)]]
    assert found.framing(1.0, 4.5).center_x == pytest.approx(0.2, abs=0.01)
    assert centers(found.track(3.7, 7.0)) == [[pytest.approx(0.8, abs=0.01)]]


def test_two_people_close_to_each_other_are_held_together():
    found, end = built(*exchange(0.45, 0.57))
    assert centers(found.track(0, end)) == [[pytest.approx(0.51, abs=0.01)]]
    framing = found.framing(0, end)
    assert framing.center_x == pytest.approx(0.51, abs=0.01)
    assert framing.fixed_crop_holds


def test_two_people_who_do_not_fit_whole_in_the_crop_are_not_held_together():
    # Their eyes would fit, not the head of the one seen from the side.
    side = {"eyes": [[0.55, 0.35], [0.56, 0.35]], "yaw": -1.571}
    frames = [
        [left, {**right, **side}] for left, right in exchange(0.40, 0.62)
    ]
    found, end = built(*frames)
    assert centers(found.track(0, end)) == [
        [pytest.approx(0.40, abs=0.01)], [pytest.approx(0.62, abs=0.01)]]
    # Close to each other at first only: a crop between them would lose both.
    apart = [[left, right] if i < 30 else [left, {**right, **talking(0.85, i)}]
             for i, (left, right) in enumerate(exchange(0.45, 0.57))]
    found, end = built(*apart)
    assert len(found.track(0, end)) == 2


def test_the_voices_heard_in_close_ups_tell_who_speaks_in_the_wide_shot():
    # One camera on each person, then both of them, too small for their lips to be read.
    # In a close-up the person on the left looks to the right.
    def turned(center, index, yaw):
        return {**talking(center, index), "yaw": yaw}

    frames = [
        *([turned(0.45, i, 0.785)] for i in range(120)),
        *([turned(0.55, i, -0.785)] for i in range(120)),
        *([face(0.2), face(0.8)] for i in range(120)),
    ]
    written = report(*frames, changes=[cut(120), cut(240)])
    rng = random.Random(1)
    left_speaks = [ms < 20_000 or 40_000 <= ms < 50_000 for ms in range(0, 60_000, 100)]
    heard = [[0.0, *(rng.gauss(1 if left else -1, 1) for _ in range(3))] for left in left_speaks]
    end = written["windows"][0]["end_ms"] / 1000
    silent = FaceMap.from_report(written, SPOKEN)
    assert len(silent.track(40.5, end)) == 1  # an older tool, or a video without sound
    written["windows"][0]["voice"], written["voice_step_ms"] = heard, 100
    first, second = FaceMap.from_report(written, SPOKEN).track(40.5, end)
    assert centers((first, second)) == [
        [pytest.approx(0.2, abs=0.01)], [pytest.approx(0.8, abs=0.01)]]
    assert second.keys[0][0] == pytest.approx(50_000, abs=700)


# --- the fixed crop --------------------------------------------------------------


def test_one_fixed_crop_holds_a_face_that_sways():
    frames = [[face(0.40 + 0.04 * (-1) ** i)] for i in range(18)]
    framing = (found := built(*frames))[0].framing(0, found[1])
    assert framing.fixed_crop_holds
    assert framing.center_x == pytest.approx(0.40, abs=0.05)
    assert framing.movement == pytest.approx(0.08)
    assert framing.face_height == pytest.approx(0.25)
    assert framing.eye_y == pytest.approx(0.35)


def test_a_face_that_crosses_the_picture_outruns_any_fixed_crop():
    frames = [[face(0.15 + 0.04 * i)] for i in range(18)]
    found, end = built(*frames)
    framing = found.framing(0, end)
    assert not framing.fixed_crop_holds
    # The best a fixed crop can do: 5 steps of 4 % between its two margins.
    assert framing.held == pytest.approx(5 / 18)


def test_eyes_near_the_edge_of_the_crop_are_not_held():
    # Two postures 0.28 apart: both fit in a crop of 0.316 only with an eye on its edge.
    found, end = built(*[[face(0.30)]] * 10, *[[face(0.44)]] * 1, *[[face(0.58)]] * 10)
    assert not found.framing(0, end).fixed_crop_holds


def test_a_vertical_source_is_never_cropped():
    found, end = built(*[[face(0.2, height=0.1)]] * 6, *[[face(0.8, height=0.1)]] * 6,
                       width=720, height=1280)
    assert found.crop_width == 1.0
    assert found.framing(0, end).fixed_crop_holds


def test_only_the_time_asked_for_counts():
    found, _ = built(*[[face(0.25)]] * 12, *[[face(0.75)]] * 12, changes=[cut(12)])
    assert found.framing(0.2, 1.5).center_x == pytest.approx(0.25, abs=0.01)
    assert found.framing(2.5, 3.5).center_x == pytest.approx(0.75, abs=0.01)
    assert not found.covers(3.0, 9.0)
    assert found.framing(3.0, 9.0) is None


# --- the crop that follows --------------------------------------------------------


def centers(track):
    return [[center for _, center in span.keys] for span in track]


def test_a_face_that_stays_gives_one_still_crop_around_its_eyes():
    found, end = built(*[[face(0.40, eye_line=0.30)]] * 18)
    (span,) = found.track(0.5, end - 0.5)
    assert span.keys == ((0, pytest.approx(0.40, abs=0.005)),)
    assert span.eyes == (pytest.approx(0.5, abs=0.02), pytest.approx(0.30))
    assert 0 < span.face_height < 1


def test_a_head_seen_from_the_side_is_held_whole():
    # Eyes at the very front of the face: a crop around them would cut the back of the head.
    side = {**face(0.60), "eyes": [[0.55, 0.35], [0.56, 0.35]], "yaw": -1.571}
    found, end = built(*[[side]] * 18)
    (span,) = found.track(0, end)
    assert span.keys == ((0, pytest.approx(0.60, abs=0.005)),)
    # A zoom still turns around the eyes.
    assert span.eyes[0] == pytest.approx(0.5 - 0.045 / found.crop_width, abs=0.01)


def test_the_crop_jumps_between_the_last_picture_of_a_camera_and_the_first_of_the_next():
    first, second = [[face(0.25, eye_line=0.30)]] * 12, [[face(0.75, eye_line=0.45)]] * 12
    found, end = built(*first, *second, changes=[cut(12)])
    before, after = found.track(0.5, end)
    assert after.keys[0][0] == round(12 * STEP - 20)
    assert centers((before, after)) == [
        [pytest.approx(0.25, abs=0.01)], [pytest.approx(0.75, abs=0.01)]]
    # A zoom turns around the eyes of the picture it is in.
    assert (before.eyes[1], after.eyes[1]) == (0.30, 0.45)


def test_a_face_that_crosses_the_picture_is_followed():
    frames = [[face(0.15 + 0.01 * i)] for i in range(60)]
    found, end = built(*frames)
    assert not found.framing(0, end).fixed_crop_holds
    (span,) = found.track(0, end)
    for index in range(60):
        seen = found.windows[0][0].tracks[0].seen[index][1]
        low, high = found._holding([seen])
        # The crop itself stops at the edge of the picture.
        center = max(found.crop_width / 2, center_at(span.keys, index * STEP))
        assert low - 1e-6 <= center <= high + 1e-6


def test_the_crop_does_not_jump_for_a_flash():
    # One picture of 40 ms between two cuts, as many transitions have.
    frames = [
        *({"ms": i * STEP, "faces": [face(0.40)]} for i in range(12)),
        {"ms": 12 * STEP, "faces": [face(0.80)]},
        *({"ms": i * STEP, "faces": [face(0.40)]} for i in range(13, 24)),
    ]
    flash = [{"ms": 12 * STEP, "before_ms": 12 * STEP - 40, "amount": 90, "usual": 1},
             {"ms": 12 * STEP + 40, "before_ms": 12 * STEP, "amount": 90, "usual": 1}]
    found, end = built(*frames, changes=flash)
    assert len(found.cuts(0, end)) == 2
    assert centers(found.track(0, end)) == [[pytest.approx(0.40, abs=0.01)]]


def test_a_crowd_or_an_empty_place_before_the_speaker_is_framed_in_its_middle():
    found, end = built(*[[]] * 18, *[[face(0.75)]] * 18, changes=[cut(18)])
    assert centers(found.track(0, end)) == [[0.5], [pytest.approx(0.75, abs=0.01)]]
    # But the crop does not move for it when the speaker is not far.
    found, end = built(*[[]] * 18, *[[face(0.52)]] * 18, changes=[cut(18)])
    assert centers(found.track(0, end)) == [[pytest.approx(0.52, abs=0.01)]]


def test_the_shot_can_still_grow_by_its_rolls():
    # Measured half a second around the shot: the crop there is known too.
    found, _ = built(*[[face(0.25)]] * 12, *[[face(0.75)]] * 12, changes=[cut(12)])
    assert len(found.track(0.2, 1.7)) == 2  # the cut is at 1.98 s
    assert len(found.track(0.2, 1.2)) == 1


def test_no_face_no_track():
    found, end = built(*[[]] * 12)
    assert found.track(0, end) == ()
    assert found.track(3.0, 9.0) == ()


# --- the words for the editor ----------------------------------------------------


@pytest.mark.parametrize("faces, said", [
    ([], "no face"),
    ([face(0.5)], "face"),
    ([face(0.5, height=0.08)], "face small"),
    ([face(0.3), face(0.7)], "face, two people"),
    ([face(0.2), face(0.5), face(0.8)], "face, group"),
    ([face(0.3), face(0.7, height=0.08)], "face"),  # somebody in the background
])
def test_describe_says_what_the_picture_shows_in_closed_words(faces, said):
    found, end = built(*[faces] * 8)
    assert found.describe(0, end) == said


def test_describe_tells_a_building_from_a_face_that_comes_late():
    found, end = built(*[[]] * 12, *[[face(0.5)]] * 6, changes=[cut(12)])
    assert found.describe(0, 1.8) == "no face"
    assert found.describe(0, end) == "no face"  # mostly
    assert found.describe(2.1, end) == "face"
    assert found.describe(0, 40) == "not looked at"


# --- running the tool ------------------------------------------------------------


def _tool(tmp_path, monkeypatch, script, **settings):
    path = tmp_path / "facemap"
    path.write_text("#!/bin/sh\n" + script)
    path.chmod(0o755)
    monkeypatch.setattr(face_map, "get_settings", lambda: SimpleNamespace(
        **{"facemap_bin": str(path), "ffmpeg_bin": "ffmpeg", **settings}))


def _map(windows=((1.0, 2.0),), duration=60.0):
    return asyncio.run(map_faces("/v.mp4", windows, words=SPOKEN, duration=duration))


def test_the_tool_looks_once_at_each_window_a_little_wider(tmp_path, monkeypatch):
    answer = json.dumps(report(*[[face(0.4)]] * 12))
    _tool(tmp_path, monkeypatch, f'echo "$@" > "{tmp_path}/asked"\necho \'{answer}\'\n')
    found = _map([(9.0, 10.0), (0.2, 2.0), (2.6, 4.0), (59.0, 60.0)])
    assert found.framing(0, 1.8).center_x == pytest.approx(0.4)
    asked = (tmp_path / "asked").read_text().split()
    windows = [asked[i + 1] for i, word in enumerate(asked) if word == "--window"]
    # Two shots half a second apart are decoded together; the file ends at 60 s.
    assert windows == ["0:4500", "8500:10500", "58500:60000"]
    assert asked[-1] == "/v.mp4"


@pytest.mark.parametrize("script", [
    "echo 'facemap: cannot read the video file' >&2\nexit 1\n",
    "echo 'not json'\n",
    "echo '{}'\n",
    "echo '{\"width\": 0, \"height\": 0, \"windows\": []}'\n",
    'echo \'{"width": 1280, "height": 720, "windows": [{"start_ms": 0}]}\'\n',
    'echo \'{"width": 1280, "height": 720, "windows": [{"start_ms": 0, "end_ms": 9, '
    '"changes": [], "frames": [{"ms": 0, "faces": [{"box": [0.1, 0.1, 0, 0]}]}]}]}\'\n',
])
def test_a_tool_that_fails_or_talks_nonsense_gives_no_map(tmp_path, monkeypatch, script):
    _tool(tmp_path, monkeypatch, script)
    assert _map() is None


def test_a_tool_that_hangs_is_stopped(tmp_path, monkeypatch):
    _tool(tmp_path, monkeypatch, "sleep 60\n")
    monkeypatch.setattr(face_map, "_LIMIT_BASE", 0.3)
    monkeypatch.setattr(face_map, "_LIMIT_PER_SECOND", 0.0)
    assert asyncio.run(asyncio.wait_for(
        map_faces("/v.mp4", [(1, 2)], words=SPOKEN, duration=60), timeout=10)) is None


def test_no_tool_no_map(tmp_path, monkeypatch):
    monkeypatch.setattr(face_map, "get_settings", lambda: SimpleNamespace(
        facemap_bin=str(tmp_path / "nowhere"), ffmpeg_bin="ffmpeg"))
    assert _map() is None


# --- in the pipeline -------------------------------------------------------------

log = structlog.get_logger()


def _context(found=None):
    return JobContext(job_id="j", user_id="u", campaign={}, source_url="x", target_clip_count=1,
                      workdir="/tmp", source_path="/v.mp4", transcript=Transcript("", SPOKEN),
                      face_map=found)


def _candidate(*visions):
    return MontageCandidate(
        title="t", hook=None, rationale="r", score_total=60, score_breakdown={},
        segments=[MontageSegment("single", 0.0, 1.5) for _ in visions],
        vision_per_segment=[
            SegmentVision(segment_idx=i, frames_used=4, vision=v) for i, v in enumerate(visions)
        ],
    )


def _vision(**changes):
    return VisionResult(**{
        "decor": "street", "person_visible": True, "energy": 60, "action": "talks",
        "proof_objects": [], "problems": [], "visual_score": 75, "face_center_x": 0.5, **changes,
    })


def _framings(found, *visions):
    return runner._framing_for_candidate(
        _context(found), _candidate(*visions), candidate_idx=0, log_ctx=log)


def test_the_measured_face_replaces_the_guess_of_the_model():
    found, _ = built(*[[face(0.2)]] * 12)
    ((mode, center),) = _framings(found, _vision(face_center_x=0.6))
    assert mode == "face_crop"
    assert center == pytest.approx(0.2)


def test_without_a_face_or_a_map_the_shot_is_framed_as_before():
    empty, _ = built(*[[]] * 12)
    for found in (None, empty):
        assert _framings(found, _vision(face_center_x=0.6)) == [("face_crop", 0.6)]
        assert _framings(found, None) == [("fit_blur", 0.5)]


def test_a_clear_face_makes_up_for_a_missing_vision_only():
    found, _ = built(*[[face(0.3)]] * 12)
    screen = _vision(decor="desktop screen", person_visible=True)
    captioned = _vision(burned_captions=True)
    missing, *rest = _framings(found, None, screen, captioned)
    assert missing[0] == "face_crop" and missing[1] == pytest.approx(0.3)
    # A screen must stay readable, and captions of the source must stay whole.
    assert rest == [("fit_blur", 0.5), ("fit_blur", 0.5)]
    webcam, _ = built(*[[face(0.1, height=0.09)]] * 12)
    assert _framings(webcam, None) == [("fit_blur", 0.5)]


@pytest.fixture
def looks(monkeypatch):
    """Records what the tool is asked, and answers ``looks.answer``."""
    asked = SimpleNamespace(windows=[], answer=built(*[[face(0.3)]] * 12)[0], enabled=True)

    async def fake(source, windows, *, words, duration):
        asked.windows.append(list(windows))
        return asked.answer

    monkeypatch.setattr(runner, "map_faces", fake)
    monkeypatch.setattr(
        runner, "get_settings", lambda: SimpleNamespace(face_map_enabled=asked.enabled))
    return asked


def _measure(ctx, cand):
    asyncio.run(runner._measure_faces(ctx, cand, source_duration=60.0))


def test_a_shot_is_looked_at_once_per_job(looks):
    ctx, candidate = _context(), _candidate(_vision())
    _measure(ctx, candidate)
    _measure(ctx, candidate)  # a second edit of the same moment
    assert looks.windows == [[(0.0, 1.5)]]
    candidate.segments.append(MontageSegment("payoff", 20.0, 25.0))
    _measure(ctx, candidate)
    assert looks.windows[1:] == [[(20.0, 25.0)]]
    assert ctx.face_map.covers(0.0, 1.5)


def test_a_failed_tool_is_not_paid_for_twice(looks):
    looks.answer = None
    ctx, candidate = _context(), _candidate(_vision())
    _measure(ctx, candidate)
    _measure(ctx, candidate)
    assert len(looks.windows) == 1
    assert ctx.face_map is None


def test_the_setting_switches_it_off(looks):
    looks.enabled = False
    _measure(_context(), _candidate(_vision()))
    assert looks.windows == []
