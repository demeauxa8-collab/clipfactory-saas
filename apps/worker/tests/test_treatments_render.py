"""The editing tools on real FFmpeg renders, measured frame by frame.

In the synthetic source every word has its own grey level and its own pitch, so
that a frame or an instant of sound says by itself which word it belongs to.
"""

import asyncio
import math
import re
import shutil
from array import array
from itertools import pairwise

import pytest

from app.models import MontageCandidate, MontageSegment, Transcript, TranscriptWord
from app.pipeline.clip_render import (
    ClipRejected,
    prepare_candidate_edit,
    render_prepared_candidate,
)
from app.pipeline.edl import CropSpan
from app.pipeline.treatments import ShotLabel, ShotSound, ShotTreatment, ZoomKey, scale_at
from app.settings import get_settings

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)

RATE = 48_000
WIDTH, HEIGHT = 360, 640
HELPER_SECONDS = 120  # a source or a measurement takes 1 to 3 s


def grey(word_id: int) -> int:
    return 40 + 4 * word_id


def pitch(word_id: int) -> int:
    return 300 + 17 * word_id  # never the 1 kHz of the bleep


async def ffmpeg(*args: str) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), HELPER_SECONDS)
    except BaseException as stopped:
        proc.kill()
        await proc.wait()
        if isinstance(stopped, TimeoutError):
            pytest.fail(f"ffmpeg {' '.join(args)[:400]} ran for {HELPER_SECONDS} s")
        raise
    assert proc.returncode == 0, err.decode("utf-8", "replace")
    return out


async def make_source(path, picture: str) -> str:
    await ffmpeg(
        "-f", "lavfi", "-i", f"color=c=gray:size={WIDTH}x{HEIGHT}:rate=30:duration=20,{picture}",
        "-f", "lavfi", "-i", "aevalsrc='0.3*sin(2*PI*t*(300+17*floor(t/0.5)))':s=48000:d=20",
        "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(path),
    )
    return str(path)


def transcript(quiet_after: int | None = None) -> Transcript:
    """Forty words, or nothing but silence after one of them until the last."""
    words = [TranscriptWord(f"word{i}", i * 0.5, i * 0.5 + 0.44) for i in range(40)
             if quiet_after is None or i <= quiet_after or i == 39]
    return Transcript(" ".join(word.word for word in words), words)


async def render(source, tmp_path, *treatments, spans, framings=None, tail=0.0, **options):
    # Nobody speaks during the ``tail`` seconds that follow the last word.
    said = transcript(spans[-1][1] if tail else None)
    segments = [MontageSegment("beat", a * 0.5, b * 0.5 + 0.44) for a, b in spans]
    segments[-1].end += tail
    prepared = prepare_candidate_edit(
        MontageCandidate("Edit", None, segments, "why", 80, {}),
        said, source_duration_seconds=20, min_clip_seconds=1, max_clip_seconds=60,
        min_segment_seconds=0.4, width=WIDTH, height=HEIGHT,
        framings=framings or [("face_crop", 0.5)] * len(spans),
        treatments=[t or ShotTreatment() for t in treatments], **options,
    )
    delivered = await render_prepared_candidate(
        prepared=prepared, source=source, transcript=said,
        out_path=str(tmp_path / "clip.mp4"), source_sha256="0" * 64,
    )
    assert delivered.quality.ok, delivered.quality.problems
    return prepared.edl, delivered


async def band_levels(path: str, *, top: float = 0.0, height: float = 0.1) -> list[float]:
    """Mean luma of a horizontal band, one value per output frame."""
    printed = await ffmpeg(
        "-i", path, "-vf", f"crop=iw:ih*{height}:0:ih*{top},signalstats,"
        "metadata=mode=print:key=lavfi.signalstats.YAVG:file=-",
        "-fps_mode", "passthrough", "-f", "null", "-",
    )
    return [float(value) for value in re.findall(r"YAVG=([\d.]+)", printed.decode())]


async def samples(path: str) -> array:
    pcm = array("h", await ffmpeg("-i", path, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"))
    return array("f", (value / 32768 for value in pcm))


def level(sound, start_ms: float, end_ms: float, hz: float | None = None) -> float:
    """dBFS of a window, or of one frequency in it."""
    window = sound[round(start_ms * RATE / 1000):round(end_ms * RATE / 1000)]
    if hz is None:
        power = sum(x * x for x in window) / len(window)
    else:
        n = len(window)
        coefficient = 2 * math.cos(2 * math.pi * hz / RATE)
        a = b = 0.0
        for i, x in enumerate(window):
            taper = 0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1))
            a, b = x * taper + coefficient * a - b, a
        power = 8 * (a * a + b * b - coefficient * a * b) / (n * n)
    return 10 * math.log10(max(power, 1e-12))


async def words_source(tmp_path) -> str:
    return await make_source(
        tmp_path / "words.mp4", "geq=lum='40+4*floor(T/0.5)':cb=128:cr=128")


async def test_a_render_that_hangs_is_stopped_and_says_where(tmp_path, monkeypatch):
    source = await words_source(tmp_path)
    stuck = tmp_path / "ffmpeg"
    stuck.write_text("#!/bin/sh\nexec sleep 30\n")
    stuck.chmod(0o755)
    monkeypatch.setattr(get_settings(), "ffmpeg_bin", str(stuck))
    monkeypatch.setattr(get_settings(), "subprocess_timeout_seconds", 0.5)
    with pytest.raises(
        ClipRejected, match=r"render_failed:shot measurement \(ffmpeg\) timed out after 0\.5s"
    ):
        await render(source, tmp_path, ShotTreatment(look="mono"), None, spans=((4, 9), (20, 25)))
    assert not list(tmp_path.glob("shot_*.gray"))  # and leaves nothing behind


async def test_every_tool_at_once_keeps_every_frame(tmp_path):
    source = await words_source(tmp_path)
    edl, delivered = await render(
        source, tmp_path,
        ShotTreatment(look="mono", transition_out="rewind", emphasis_word_ids=(33,)),
        ShotTreatment(zooms=(ZoomKey(4, 1.1, 2000), ZoomKey(9, 1.25, 160)), hold_ms=700,
                      muted_word_ids=(6,), transition_out="flash"),
        ShotTreatment(speed=1.15, labels=(ShotLabel("Trois ans plus tôt", 20),),
                      transition_out="whip"),
        ShotTreatment(look="memory", picture_from_ms=500, transition_out="whip"),
        ShotTreatment(sounds=(ShotSound("riser", 28), ShotSound("shutter", 26)), speed=0.9),
        spans=((30, 33), (4, 9), (20, 25), (10, 13), (26, 29)),
        framings=[("face_crop", 0.5), ("face_crop", 0.4), ("fit_blur", 0.5), ("fit_blur", 0.5),
                  ("face_crop", 0.6)],
    )
    levels = await band_levels(delivered.output_path)
    assert len(levels) == edl.duration_frames
    assert delivered.rendered_duration_seconds == pytest.approx(
        edl.duration_frames / 30, abs=1 / 30 + 0.012)
    sound = await samples(delivered.output_path)
    assert len(sound) / RATE == pytest.approx(edl.duration_frames / 30, abs=0.03)


async def test_picture_and_sound_stay_together_after_a_hold_and_a_speed_change(tmp_path):
    source = await words_source(tmp_path)
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(hold_ms=400), ShotTreatment(speed=1.2), None,
        spans=((4, 9), (20, 25), (10, 15)),
    )
    levels, sound = await band_levels(delivered.output_path), await samples(delivered.output_path)
    for shot in edl.shots:
        for word in shot.word_occurrences:
            seen = levels[word.timeline_in_frame + 2]
            assert round((seen - 40) / 4) == word.word_id
            middle = (word.timeline_in_ms + word.timeline_out_ms) / 2
            heard = max(range(40), key=lambda i: level(sound, middle - 60, middle + 60, pitch(i)))
            assert heard == word.word_id
        # The change of word falls on the frame the captions use, one at most.
        for word in shot.word_occurrences[1:]:
            changed = next(f for f in range(word.timeline_in_frame - 3, word.timeline_in_frame + 4)
                           if levels[f] > grey(word.word_id) - 2)
            assert abs(changed - word.timeline_in_frame) <= 1


async def test_a_hold_is_silent_and_dims_a_frozen_picture(tmp_path):
    source = await words_source(tmp_path)
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(hold_ms=400), None, spans=((4, 9), (20, 25)))
    shot = edl.shots[0]
    levels, sound = await band_levels(delivered.output_path), await samples(delivered.output_path)
    held = levels[shot.spoken_out_frame:shot.timeline_out_frame]
    assert len(held) == 12
    assert held == sorted(held, reverse=True)
    assert held[0] == pytest.approx(grey(9), abs=3)
    assert held[-1] - 16 == pytest.approx(0.7 * (grey(9) - 16), abs=4)
    assert levels[shot.timeline_out_frame] == pytest.approx(grey(20), abs=2)
    quiet_from = shot.spoken_out_frame * 1000 / 30
    assert level(sound, quiet_from + 25, shot.timeline_out_ms - 25) < -80


async def test_the_source_cutting_near_the_ends_of_a_shot_is_not_seen(tmp_path):
    spans, treatments = ((4, 9), (20, 25)), (ShotTreatment(hold_ms=400), ShotTreatment(speed=1.2))
    plain = await make_source(tmp_path / "plain.mp4", "geq=lum=60:cb=128:cr=128")
    edl, _ = await render(plain, tmp_path, *treatments, spans=spans)
    # The source shows something else until 3 frames after each shot starts, and
    # again from 4 frames before it ends.
    others = "+".join(
        f"between(N,{math.ceil(at * 0.03) + shift},{math.ceil(at * 0.03) + shift + 14})"
        for shot in edl.shots
        for at, shift in ((shot.source_in_ms, 3 - 15), (shot.source_out_ms, -4))
    )
    source = await make_source(
        tmp_path / "cuts.mp4", f"geq=lum='if({others},200,60)':cb=128:cr=128")
    edl, delivered = await render(source, tmp_path, *treatments, spans=spans)
    levels = await band_levels(delivered.output_path)
    assert len(levels) == edl.duration_frames
    held = range(edl.shots[0].spoken_out_frame, edl.shots[0].timeline_out_frame)
    assert max(levels) < 63 and len(held) == 12
    assert all(level == pytest.approx(60, abs=2) for frame, level in enumerate(levels)
               if frame not in held)


@pytest.mark.parametrize("leaving", ["burn", "fade"])
async def test_a_clip_ends_on_its_own_picture_and_the_sound_goes_on(tmp_path, leaving):
    # The last word ends at 12.94 s. Three frames earlier the light leaks into the
    # picture, then the title of the next chapter comes on black. Or it fades to black.
    away = {
        "burn": "if(lt(N,385),60,if(lt(N,392),110+20*(N-385),20))",
        "fade": "clip(60-4*(N-385),16,60)",
    }[leaving]
    source = await make_source(
        tmp_path / "s.mp4", f"geq=lum='{away}+6*sin(X/9)*sin(Y/11+N/7)':cb=128:cr=128")
    edl, delivered = await render(
        source, tmp_path, None, ShotTreatment(zooms=(ZoomKey(20, 1.1, 600),)),
        spans=((4, 9), (20, 25)), tail=0.4)
    last = edl.shots[-1]
    assert last.source_out_ms == 13_340
    levels, sound = await band_levels(delivered.output_path), await samples(delivered.output_path)
    assert len(levels) == edl.duration_frames
    assert all(level == pytest.approx(60, abs=3) for level in levels)
    assert level(sound, last.timeline_out_ms - 180, last.timeline_out_ms - 40) > -30


@pytest.mark.parametrize("missing,held", [(0, 0), (2, 0), (3, 1), (6, 4), (20, None), (80, None)])
async def test_a_clip_may_end_with_an_episode_whose_pictures_stop_before_its_sound(
    tmp_path, missing, held,
):
    """The pictures of a file often stop a few frames before its sound: the last one is held.
    When they stop long before, this clip is refused, and not its whole job."""
    source = str(tmp_path / "episode.mp4")
    await ffmpeg(                                   # each picture one level over the last
        "-f", "lavfi", "-i", f"color=black:s={WIDTH}x{HEIGHT}:r=30:d=20,format=yuv420p,"
        f"geq=lum='16+mod(N,200)':cb=128:cr=128,trim=end_frame={600 - missing}",
        "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=20",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-pix_fmt", "yuv420p",
        "-c:a", "aac", source)
    # The last word stops 2 pictures before the end of the sound.
    work = render(source, tmp_path, ShotTreatment(look="mono"), ShotTreatment(),
                  spans=[(10, 13), (36, 39)])
    if held is None:
        with pytest.raises(ClipRejected, match="render_failed"):
            await work
        return
    edl, delivered = await work
    levels, last = await band_levels(delivered.output_path), edl.shots[-1]
    assert len(levels) == last.timeline_out_frame
    steps = [round(b - a) for a, b in pairwise(levels[last.timeline_in_frame:])]
    still = steps[::-1].index(1)
    assert set(steps[:len(steps) - still]) == {1}   # it moves until the first missing picture
    assert held <= still <= held * 1.5


async def test_a_caption_leaves_on_the_cut_and_not_one_frame_later(tmp_path):
    source = await words_source(tmp_path)
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(hold_ms=767), None, spans=((4, 9), (20, 29)))
    cut = edl.shots[0].timeline_out_frame
    # After a concat, libass reads the clock of this frame, 3.7 s, as 3699 ms.
    assert cut == 111 and int(3_700_000 * 1e-6 * 1000) == 3699
    captions = await band_levels(delivered.output_path, top=0.62, height=0.2)
    background = await band_levels(delivered.output_path)
    text = [captions[frame] - background[frame] for frame in (cut - 1, cut, cut + 1)]
    assert text[1] == pytest.approx(text[2], abs=0.15) and abs(text[0] - text[1]) > 1


async def test_a_muted_word_is_gone_and_the_bleep_is_there(tmp_path):
    source = await words_source(tmp_path)
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(muted_word_ids=(6,)), None, spans=((4, 9), (4, 9)))
    sound = await samples(delivered.output_path)
    muted, clear = (shot.word_occurrences for shot in edl.shots)
    bleep = next(item for item in edl.sounds if item.kind == "bleep")
    window = (bleep.timeline_in_ms + 10, bleep.timeline_in_ms + bleep.duration_ms - 10)
    spoken = level(sound, clear[2].timeline_in_ms + 20, clear[2].timeline_out_ms - 20, pitch(6))
    assert level(sound, *window, pitch(6)) < spoken - 55
    # Not one syllable of it: whatever is left in the window is the tone itself.
    assert level(sound, *window, 1000) > level(sound, *window) - 0.5
    # The level of its file, peak at -3 dBFS, 21 dB down, whole on both sides.
    assert level(sound, *window, 1000) == pytest.approx(-27, abs=0.6) and spoken > -21
    for neighbour in (muted[1], muted[3]):
        heard = level(sound, neighbour.timeline_in_ms + 90, neighbour.timeline_out_ms - 90,
                      pitch(neighbour.word_id))
        assert heard == pytest.approx(spoken, abs=2)
    document = (tmp_path / "clip.ass").read_text()
    assert document.count("}word6{") >= 1  # in clear in the second shot
    first_shot = edl.shots[0].timeline_out_ms // 10
    for line in document.splitlines():
        if line.startswith("Dialogue") and "word6" in line:
            _, minutes, seconds = line.split(",")[1].split(":")
            assert round((int(minutes) * 60 + float(seconds)) * 100) >= first_shot


async def test_the_face_stays_put_while_the_camera_moves(tmp_path):
    # A white square where the face is, another one level with it near the edge.
    x, y = WIDTH // 2, round(HEIGHT * 0.40)
    source = await make_source(
        tmp_path / "marks.mp4",
        f"drawbox=x={x - 6}:y={y - 6}:w=12:h=12:color=white:t=fill,"
        f"drawbox=x={64 - 6}:y={y - 6}:w=12:h=12:color=white:t=fill",
    )
    edl, delivered = await render(
        source, tmp_path,
        ShotTreatment(zooms=(ZoomKey(4, 1.12, 1500), ZoomKey(8, 1.3, 160))),
        spans=((4, 9),),
    )
    raw = await ffmpeg(
        "-i", delivered.output_path, "-vf", f"crop=iw:48:0:{y - 24},extractplanes=y",
        "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-",
    )
    frame_bytes = WIDTH * 48
    zooms = edl.shots[0].treatment.zooms

    def centre(frame: bytes, left: int, right: int) -> tuple[float, float]:
        total = across = down = 0.0
        for row in range(48):
            for column in range(left, right):
                weight = max(0, frame[row * WIDTH + column] - 150)
                total += weight
                across += weight * (column + 0.5)
                down += weight * (row + 0.5)
        return across / total, down / total

    for index in range(0, edl.duration_frames, 3):
        frame = raw[index * frame_bytes:(index + 1) * frame_bytes]
        scale = scale_at(zooms, index, fps=30)
        face_x, face_y = centre(frame, x - 24, x + 24)
        assert abs(face_x - x) < 0.35 and abs(face_y - 24) < 0.35, index
        # The other mark moves away by exactly the scale the compiler announced.
        expected = x - (x - 64) * scale
        side_x, _ = centre(frame, max(0, round(expected) - 14), round(expected) + 14)
        assert side_x == pytest.approx(expected, abs=0.7), index


async def test_cuts_are_drawn_on_their_own_frames(tmp_path):
    source = await words_source(tmp_path)
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(transition_out="flash"),
        ShotTreatment(transition_out="rewind"), None,
        spans=((4, 9), (20, 27), (10, 15)),
    )
    levels = await band_levels(delivered.output_path)
    flash = edl.shots[0].timeline_out_frame
    around = levels[flash - 2:flash + 4]
    assert around[0] == pytest.approx(grey(9), abs=2)
    assert min(around[1:3]) > 225  # one white frame on each side of the cut
    assert around[2] > around[3] > around[4] > around[5]
    assert around[5] == pytest.approx(grey(20), abs=2)
    # The tape runs from the last word back to the first, then the cut.
    shot = edl.shots[1]
    middle = await band_levels(delivered.output_path, top=0.3, height=0.3)
    tape = middle[shot.spoken_out_frame:shot.timeline_out_frame]
    assert len(tape) == 12
    assert min(tape[:3]) > max(tape[-3:])  # and never replays the white flash
    assert levels[shot.timeline_out_frame] == pytest.approx(grey(10), abs=2)


async def patch(path: str, frame: int, x: float, y: float) -> tuple[float, float, float]:
    """Mean Y, U and V of a small square of one frame."""
    printed = (await ffmpeg(
        "-i", path, "-vf", f"select=eq(n\\,{frame}),crop=40:40:iw*{x}-20:ih*{y}-20,signalstats,"
        "metadata=mode=print:file=-", "-f", "null", "-",
    )).decode()
    return tuple(float(re.search(rf"\.{plane}AVG=([\d.]+)", printed)[1]) for plane in "YUV")


async def test_a_look_grades_its_shot_and_no_other(tmp_path):
    # Skin beside a blue wall of the same grey, a white band, then black.
    top = "lt(Y,0.4*H)"
    source = await make_source(
        tmp_path / "scene.mp4",
        f"geq=lum='if({top},120,if(lt(Y,0.6*H),235,16))':"
        f"cb='if({top},if(lt(X,W/2),112,150),128)':cr='if({top},if(lt(X,W/2),148,112),128)'",
    )
    looks = (None, ShotTreatment(look="mono"), ShotTreatment(look="memory"), None)
    edl, delivered = await render(
        source, tmp_path, *looks, spans=((4, 7), (10, 13), (16, 19), (22, 25)))
    seen = {}
    for name, (x, y) in {
        "skin": (0.35, 0.3), "wall": (0.65, 0.3), "white": (0.5, 0.5), "black": (0.5, 0.9),
    }.items():
        seen[name] = [await patch(delivered.output_path, shot.timeline_in_frame + 20, x, y)
                      for shot in edl.shots]
    for name, original in (("white", (235, 128, 128)), ("skin", (120, 112, 148)),
                           ("wall", (120, 150, 112)), ("black", (16, 128, 128))):
        for plain in (seen[name][0], seen[name][3]):
            assert plain == pytest.approx(original, abs=2)
        assert seen[name][1][1:] == pytest.approx((128, 128), abs=1)  # not a colour left
    _, mono, memory, _ = range(4)
    # Same grey in the source; the last digits change with the version of FFmpeg.
    assert seen["skin"][mono][0] > seen["wall"][mono][0] + 15
    assert seen["black"][mono][0] < 24 and seen["white"][mono][0] > 205
    # A memory fades: lifted blacks, half the colour, and whites that stay white.
    assert seen["black"][memory][0] > 30 and seen["white"][memory][0] > 205
    assert 6 < seen["skin"][memory][2] - seen["wall"][memory][2] < 0.65 * 36


@pytest.mark.parametrize("look", ["mono", "memory"])
async def test_a_look_keeps_a_face_readable_whatever_is_behind_it(tmp_path, look):
    # A dark face before a white wall, then a bright one in a black studio. The chin is
    # in the shade: if one cannot tell it from the cheeks, the face is crushed or burnt.
    face = "lt(hypot(X-0.5*W,Y-0.4*H),0.2*H)"
    cheeks = "lt(Y,0.42*H)"
    source = await make_source(
        tmp_path / "faces.mp4",
        f"geq=lum='if(lt(T,10),if({face},if({cheeks},72,52),225),"
        f"if({face},if({cheeks},182,150),17))':cb=128:cr=128",
    )
    seen = (CropSpan(((0, 0.5),), (0.5, 0.36)),)
    edl, delivered = await render(
        source, tmp_path, *[ShotTreatment(look=look)] * 2, spans=((4, 7), (24, 27)),
        tracks=[seen, seen])
    places = {"cheek": (0.5, 0.36), "chin": (0.5, 0.48), "behind": (0.5, 0.66)}
    dark, bright = [{
        name: (await patch(delivered.output_path, shot.timeline_in_frame + 20, x, y))[0]
        for name, (x, y) in places.items()
    } for shot in edl.shots]
    for seen_face in (dark, bright):
        assert 85 < seen_face["cheek"] < 205
        assert seen_face["cheek"] - seen_face["chin"] > 20
    assert dark["behind"] > 190 and bright["behind"] < 60


async def test_a_cutaway_changes_the_picture_and_not_the_voice(tmp_path):
    source = await words_source(tmp_path)
    edl, delivered = await render(
        source, tmp_path, None, ShotTreatment(picture_from_ms=1_000, speed=1.1),
        spans=((10, 15), (20, 25)),
    )
    shot = edl.shots[1]
    levels, sound = await band_levels(delivered.output_path), await samples(delivered.output_path)
    for word in shot.word_occurrences:
        middle = (word.timeline_in_ms + word.timeline_out_ms) / 2
        assert level(sound, middle - 60, middle + 60, pitch(word.word_id)) > -30
        elapsed = (word.timeline_in_frame + 5 - shot.timeline_in_frame) / 30
        assert levels[word.timeline_in_frame + 5] == pytest.approx(
            grey(math.floor((1 + elapsed) / 0.5)), abs=2)
    assert len(levels) == edl.duration_frames


@pytest.mark.parametrize("cuts,shown", [
    ((2.6,), 100),  # it goes back inside its picture
    ((1.15,), 60),  # asked a moment before its picture starts
    ((0.6, 2.4), 60),  # shorter than the cutaway: it slows down
    ((0.9, 1.6, 1.8), 60),  # far shorter: its last frame stays
])
async def test_a_cutaway_shows_its_own_picture_only(tmp_path, cuts, shown):
    # Around 1 s, where the cutaway is asked, the source cuts: 100, then 60, then 180...
    grey_at = "100" if len(cuts) == 1 else "180"
    for at, value in zip(cuts, (60, 180, 220), strict=False):
        grey_at = f"if(lt(T,{at}),{grey_at},{value})"
    source = await make_source(
        tmp_path / "s.mp4", f"geq=lum='{grey_at}+6*sin(X/9)*sin(Y/11+N/7)':cb=128:cr=128")
    edl, delivered = await render(
        source, tmp_path, ShotTreatment(picture_from_ms=1_000), None, spans=((20, 23), (30, 33)))
    shot = edl.shots[0]
    levels = (await band_levels(delivered.output_path))[:shot.timeline_out_frame]
    assert shot.timeline_out_frame > 55
    assert all(level == pytest.approx(shown, abs=3) for level in levels)
    sound = await samples(delivered.output_path)
    assert level(sound, 200, 400, pitch(20)) > -30


async def test_a_wide_cutaway_fills_the_frame_around_its_centre(tmp_path):
    # A landscape picture, brighter from left to right.
    path = str(tmp_path / "wide.mp4")
    await ffmpeg(
        "-f", "lavfi", "-i", "color=c=gray:size=960x540:rate=30:duration=20,"
        "geq=lum='40+160*X/W':cb=128:cr=128",
        "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=20",
        "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8",
        "-pix_fmt", "yuv420p", "-c:a", "aac", path)
    edl, delivered = await render(
        path, tmp_path, None, ShotTreatment(picture_from_ms=15_000),
        spans=((4, 9), (10, 13)), framings=[("face_crop", 0.3), ("face_crop", 0.7)])
    assert edl.shots[1].carries_on
    for shot, centre in zip(edl.shots, (0.3, 0.7), strict=True):
        for y in (0.02, 0.5, 0.98):  # no blurred bar above nor below
            for x in (0.1, 0.5, 0.9):
                seen = (await patch(delivered.output_path, shot.timeline_in_frame + 9, x, y))[0]
                at = centre + (x - 0.5) * 9 / 16 * 540 / 960
                assert seen == pytest.approx(40 + 160 * at, abs=4)


async def test_the_voice_crosses_a_cut_of_the_picture_untouched(tmp_path):
    source = await words_source(tmp_path)
    (tmp_path / "whole").mkdir()
    fast = ShotTreatment(speed=1.1)
    whole, uncut = await render(source, tmp_path / "whole", fast, spans=((4, 15),))
    edl, cut = await render(
        source, tmp_path, fast, ShotTreatment(speed=1.1, picture_from_ms=15_000),
        ShotTreatment(speed=1.1, picture_from_ms=500), fast,
        spans=((4, 7), (8, 9), (10, 11), (12, 15)))
    assert edl.duration_frames == whole.duration_frames
    before, after = await samples(uncut.output_path), await samples(cut.output_path)
    assert max(abs(a - b) for a, b in zip(before, after, strict=True)) < 0.001
    levels = await band_levels(cut.output_path)
    for shot in (edl.shots[0], edl.shots[3]):
        for word in shot.word_occurrences:
            assert levels[word.timeline_in_frame + 3] == pytest.approx(grey(word.word_id), abs=2)
    for shot, elsewhere in zip(edl.shots[1:3], (30, 1), strict=True):
        assert levels[shot.timeline_in_frame + 3] == pytest.approx(grey(elsewhere), abs=2)


async def test_a_word_is_muted_wherever_its_sentence_is_cut(tmp_path):
    source = await words_source(tmp_path)
    edl, delivered = await render(
        source, tmp_path, None, ShotTreatment(muted_word_ids=(9,)), spans=((4, 7), (8, 13)))
    assert edl.shots[1].carries_on
    sound = await samples(delivered.output_path)
    heard = {
        word.word_id: level(sound, word.timeline_in_ms + 90, word.timeline_out_ms - 90,
                            pitch(word.word_id))
        for shot in edl.shots for word in shot.word_occurrences
    }
    assert heard.pop(9) < min(heard.values()) - 50


async def test_sounds_never_push_the_voice_or_the_peak(tmp_path):
    source = await words_source(tmp_path)
    spans = ((4, 9), (20, 25), (10, 15))
    (tmp_path / "plain").mkdir()
    _, plain = await render(source, tmp_path / "plain", None, None, None, spans=spans)
    edl, loud = await render(
        source, tmp_path,
        ShotTreatment(sounds=(ShotSound("impact", 6),)),
        ShotTreatment(sounds=(ShotSound("riser", 24),)), None, spans=spans,
    )
    assert loud.quality.true_peak_dbfs <= -1.0
    before, after = await samples(plain.output_path), await samples(loud.output_path)
    for shot in edl.shots:
        word = shot.word_occurrences[4 if shot is edl.shots[0] else 1]
        window = (word.timeline_in_ms + 60, word.timeline_out_ms - 60, pitch(word.word_id))
        assert level(after, *window) == pytest.approx(level(before, *window), abs=0.7)
