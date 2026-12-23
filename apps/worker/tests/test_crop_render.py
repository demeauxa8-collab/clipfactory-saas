"""The crop that follows a face, on real FFmpeg renders, measured frame by frame.

Two white lines cross where the eyes of the speaker would be. One frame framed a
moment too early or too late, and they are not where they should be, or not there.
"""

import math
import shutil

import pytest
from test_treatments_render import ffmpeg, render, transcript

from app.pipeline.clip_render import ClipRejected, prepare_candidate_edit
from app.pipeline.edl import CropSpan
from app.pipeline.edl_render import compile_ffmpeg_render_plan
from app.pipeline.treatments import ShotTreatment, ZoomKey

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)

FPS = 25  # never the 30 of the clips: some frames are shown twice
CROP = 9 / 16 / (16 / 9)
SHOT = ((4, 9),)  # words 4 to 9: from 2.0 to 4.94 s of the source
CUT = 87  # frame of the source, at 3.48 s
BETWEEN = round((CUT - 0.5) * 1000 / FPS)


async def crossed(
    path, x: str, y: str, *, ground: str = "color=c=black:size=960x540:rate=25:duration=20"
) -> str:
    """A 16:9 source with a line at ``x`` and one at ``y`` (shares; N is the frame)."""
    # Not the ``n`` of the overlay filter: it has read one frame ahead.
    x, y = (place.replace("N", "round(t*25)") for place in (x, y))
    lines = "color=c=white:size={}:rate=25:duration=20"
    await ffmpeg(
        "-f", "lavfi", "-i", ground,
        "-f", "lavfi", "-i", lines.format("6x540"), "-f", "lavfi", "-i", lines.format("960x6"),
        "-f", "lavfi", "-i", "sine=frequency=300:duration=20",
        "-filter_complex",
        f"[0:v][1:v]overlay=x='({x})*W-w/2':y=0:eval=frame[a];"
        f"[a][2:v]overlay=x=0:y='({y})*H-h/2':eval=frame[v]",
        "-map", "[v]", "-map", "3:a", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
        "-crf", "8", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
    )
    return str(path)


async def crossing(path: str) -> list[tuple[float | None, float | None]]:
    """Where the lines cross in each frame of a clip, as shares of it; None when out."""
    seen = []
    # The first row only meets the upright line, the first column only the other one.
    for strip, length in (("crop=iw:2:0:0,scale=360:1", 360), ("crop=2:ih:0:0,scale=1:640", 640)):
        raw = await ffmpeg("-i", path, "-vf", f"format=gray,{strip}:flags=area", "-fps_mode",
                           "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-")
        places = []
        for start in range(0, len(raw), length):
            light = [max(0, value - 60) for value in raw[start:start + length]]
            total = sum(light)
            places.append(None if max(light) < 60 else sum(
                (index + 0.5) * value for index, value in enumerate(light)) / total / length)
        seen.append(places)
    return list(zip(*seen, strict=True))


def track(*spans):
    return tuple(CropSpan(tuple(keys), eyes) for keys, eyes in spans)


@pytest.mark.parametrize("speed", [1.0, 1.15, 0.9])
async def test_the_crop_jumps_on_the_very_frame_where_the_source_cuts(tmp_path, speed):
    source = await crossed(tmp_path / "s.mp4", f"if(lt(N,{CUT}),0.2,0.8)", "0.4")
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(speed=speed), spans=SHOT, tracks=[track(
            ([(0, 0.2)], (0.5, 0.4)), ([(BETWEEN, 0.8)], (0.5, 0.4)),
        )],
    )
    assert edl.shots[0].source_in_ms < BETWEEN < edl.shots[0].source_out_ms
    seen = await crossing(delivered.output_path)
    assert len(seen) == edl.duration_frames
    # A crop late or early by one frame shows a part of the picture without the line.
    assert [x for x, _ in seen] == [pytest.approx(0.5, abs=0.01)] * len(seen)


async def test_the_crop_goes_along_with_a_face_that_moves(tmp_path):
    # Still, then a fifth of the picture per second: a crop one frame late would be
    # 2.5 % of its width off.
    source = await crossed(tmp_path / "s.mp4", "0.2+0.2*max(0,N/25-2.6)", "0.4")
    keys = [(ms, 0.2 + 0.2 * (ms / 1000 - 2.6)) for ms in range(2600, 5500, 160)]
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(speed=1.1), spans=SHOT,
        tracks=[track((keys, (0.5, 0.4)))],
    )
    seen = await crossing(delivered.output_path)
    assert len(seen) == edl.duration_frames
    assert [x for x, _ in seen] == [pytest.approx(0.5, abs=0.01)] * len(seen)


async def test_a_move_ends_where_the_source_cuts_and_the_next_one_starts_there(tmp_path):
    source = await crossed(tmp_path / "s.mp4", f"if(lt(N,{CUT}),0.2+0.1*(N/25-1.9),0.8)", "0.4")
    keys = [(ms, 0.2 + 0.1 * (ms / 1000 - 1.9)) for ms in range(1900, BETWEEN, 160)]
    keys.append((BETWEEN, 0.2 + 0.1 * (BETWEEN / 1000 - 1.9)))
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(), spans=SHOT,
        tracks=[track((keys, (0.5, 0.4)), ([(BETWEEN, 0.8)], (0.5, 0.4)))],
    )
    seen = await crossing(delivered.output_path)
    assert len(seen) == edl.duration_frames
    assert [x for x, _ in seen] == [pytest.approx(0.5, abs=0.012)] * len(seen)


async def test_a_zoom_turns_around_the_eyes_in_every_camera(tmp_path):
    # The eyes are not in the middle of the crop, and not at the same height either.
    source = await crossed(
        tmp_path / "s.mp4", f"if(lt(N,{CUT}),0.25,0.75)", f"if(lt(N,{CUT}),0.30,0.45)")
    eyes = [(0.5 + 0.05 / CROP, 0.30), (0.5 - 0.05 / CROP, 0.45)]
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(zooms=(ZoomKey(4, 1.3, 2500),)), spans=SHOT,
        tracks=[track(([(0, 0.20)], eyes[0]), ([(BETWEEN, 0.80)], eyes[1]))],
    )
    seen = await crossing(delivered.output_path)
    jump = next(index for index, (_, y) in enumerate(seen) if y > 0.40)
    assert abs(jump - (BETWEEN - edl.shots[0].source_in_ms) * 30 / 1000) <= 1.5
    for (x, y), frames in zip(eyes, (seen[:jump - 1], seen[jump + 1:]), strict=True):
        assert len(frames) > 30
        assert [place[0] for place in frames] == [pytest.approx(x, abs=0.01)] * len(frames)
        assert [place[1] for place in frames] == [pytest.approx(y, abs=0.01)] * len(frames)


async def test_a_cut_just_before_the_end_leaves_no_trace_of_the_next_face(tmp_path):
    # The source cuts to another camera 0.14 s before the last frame of the shot: its
    # pictures are covered, and the zoom must not turn around the eyes it would show.
    cut = 120
    source = await crossed(
        tmp_path / "s.mp4", f"if(lt(N,{cut}),0.3,0.7)", f"if(lt(N,{cut}),0.3,0.6)",
        ground=f"color=c=black:size=960x540:rate=25:duration={cut / FPS}[a];"
               "color=c=0x303030:size=960x540:rate=25:duration=20[b];[a][b]concat")
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(zooms=(ZoomKey(4, 1.3, 0),)), spans=SHOT,
        tracks=[track(([(0, 0.3)], (0.5, 0.3)),
                      ([(round((cut - 0.5) * 1000 / FPS), 0.55)], (0.8, 0.6)))],
    )
    seen = await crossing(delivered.output_path)
    assert len(seen) == edl.duration_frames
    assert seen == [(pytest.approx(0.5, abs=0.01), pytest.approx(0.3, abs=0.01))] * len(seen)


async def test_a_shot_full_of_cuts_still_renders(tmp_path):
    # FFmpeg refuses an expression nested a hundred times: a cut every other frame.
    source = await crossed(tmp_path / "s.mp4", "if(mod(floor(N/2),2),0.8,0.2)", "0.4")
    spans = track(*(
        ([(max(0, index * 80 - 20), 0.8 if index % 2 else 0.2)], (0.5, 0.4))
        for index in range(120)
    ))
    _, delivered = await render(
        source, tmp_path, ShotTreatment(zooms=(ZoomKey(5, 1.2, 1500),)), spans=SHOT, tracks=[spans],
    )
    seen = await crossing(delivered.output_path)
    assert [x for x, _ in seen] == [pytest.approx(0.5, abs=0.01)] * len(seen)


# --- the contract ----------------------------------------------------------------


def prepared(*tracks, framings=(("face_crop", 0.4),), treatments=None):
    from app.models import MontageCandidate, MontageSegment

    return prepare_candidate_edit(
        MontageCandidate("Edit", None, [MontageSegment("beat", 2.0, 4.94)], "why", 80, {}),
        transcript(), source_duration_seconds=20, min_clip_seconds=1, max_clip_seconds=60,
        min_segment_seconds=0.4, framings=list(framings), tracks=list(tracks) or None,
        treatments=treatments,
    )


STILL = track(([(0, 0.4)], (0.5, 0.4)))


def test_a_still_track_is_the_plain_crop_of_before():
    with_track, without = prepared(STILL), prepared()
    assert with_track.edl.shots[0].framing.mode == "follow_primary_face"
    assert without.edl.shots[0].framing.mode == "locked_face"
    graphs = [compile_ffmpeg_render_plan(p.edl, transcript()).filter_complex
              for p in (with_track, without)]
    assert graphs[0] == graphs[1]


def test_only_a_crop_of_the_shot_itself_is_moved():
    letterboxed = prepared(STILL, framings=[("fit_blur", 0.5)]).edl.shots[0].framing
    assert (letterboxed.mode, letterboxed.track) == ("fit_blur", ())
    # Faces were measured where the voice is, not in the pictures shown over it.
    cutaway = prepared(STILL, treatments=[ShotTreatment(picture_from_ms=12_000)])
    assert cutaway.edl.shots[0].framing.track == ()


@pytest.mark.parametrize("bad", [
    track(([], (0.5, 0.4))),
    track(([(0, 1.2)], (0.5, 0.4))),
    track(([(0, math.nan)], (0.5, 0.4))),
    track(([(0, 0.4)], (0.5, -0.1))),
    track(([(500, 0.4), (400, 0.5)], (0.5, 0.4))),
    track(([(900, 0.4)], (0.5, 0.4)), ([(900, 0.5)], (0.5, 0.4))),
    track(([(0, 0.4), (900, 0.5)], (0.5, 0.4)), ([(890, 0.5)], (0.5, 0.4))),
    track(([(ms, 0.4) for ms in range(1001)], (0.5, 0.4))),
])
def test_a_track_that_makes_no_sense_is_refused(bad):
    with pytest.raises(ClipRejected, match="track"):
        prepared(bad)


def test_one_track_per_shot():
    with pytest.raises(ClipRejected, match="track_count_mismatch"):
        prepared(STILL, STILL)
