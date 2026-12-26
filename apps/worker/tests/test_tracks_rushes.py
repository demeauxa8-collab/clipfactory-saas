"""A clip made again from its rushes, without the episode: the same file, to the last byte."""

import json
import os
import shutil
from array import array
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

import pytest

from app.pipeline.ffmpeg import FFmpegError
from app.pipeline.tracks import TimelineRefused, render_timeline, rushes
from app.pipeline.tracks.pictures import read_source
from app.pipeline.tracks.rushes import _laid_out, pack
from app.pipeline.tracks.voice import decibels, power
from tests.tracks_source import clip, ffmpeg, picture

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)
SECONDS = 90
# No two frames and no two samples of it are alike.
EPISODE = (
    "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=30000/1001:duration={SECONDS}",
    "-f", "lavfi", "-i", "aevalsrc='0.2*sin(2*PI*(200+9*t)*t)+0.03*random(0)|"
    f"0.2*sin(2*PI*(200+9*t)*t)+0.03*random(1)':s=44100:d={SECONDS}",
    "-c:a", "aac", "-b:a", "128k", "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
    "-pix_fmt", "yuv420p")
OUT_OF_ORDER = ("-bf", "3", "-g", "150", "-x264-params", "open-gop=1:scenecut=0")


@pytest.fixture(scope="module")
async def episode(tmp_path_factory) -> str:
    out = tmp_path_factory.mktemp("rushes") / "it's an episode.mp4"
    await ffmpeg(*EPISODE, *OUT_OF_ORDER, "-timecode", "10:00:00:00", str(out))
    return str(out)


def everywhere() -> dict:
    """Every gesture that reads the source, from its first frame to its last second."""
    return clip(
        6000,
        picture(0, 1000, 0, punch=0.06),
        picture(1000, 2000, 71_234, speed=1.5, zoom_to=1.2),
        picture(2000, 2600, 8_020, freeze=True),
        picture(2600, 3600, 87_010, stack=[
            {"from": 87_010, "crop": [0.5, 0.5, 1.4], "share": 0.4},
            {"from": 12_345, "crop": [0.3, 0.5, 1], "share": 0.6, "mirror": True}]),
        picture(3600, 4600, 30_001, speed=0.5, look="bw"),
        picture(4600, 6000, 88_500),
        voice=[{"at": 0, "from": 33_000, "to": 34_900}, {"at": 2000, "from": 9_100, "to": 11_000},
               {"at": 4000, "from": 62_345, "to": 63_600, "tone": "phone"},
               {"at": 5300, "from": 88_000, "to": 88_700}],
        rewinds=[{"at": 3000, "until": 3500, "to": 0}],
        sounds=[{"at": 1000, "kind": "impact", "gain_db": -11}])


def far_apart() -> dict:
    """Places where the sound read before a passage would fall on the end of the one before."""
    places = (81_644, 33_481, 46_993, 85_463)
    return clip(4000, *(picture(1000 * n, 1000 * n + 1000, at) for n, at in enumerate(places)),
                voice=[{"at": 0, "from": 33_481, "to": 34_381}])


async def made(raw, source, out) -> bytes:
    await render_timeline(raw, source=source, out_path=str(out), own_cameras=True)
    return Path(out).read_bytes()


async def voices_apart(*outs) -> tuple[list[int], float]:
    """How many samples late the voice of a second clip is, in five places, and what is left
    between the two at worst, for one of the voice."""
    voice, again = [
        array("h", await ffmpeg("-i", str(out), "-map", "0:a", "-ac", "1", "-f", "s16le", "-"))
        for out in outs]
    assert len(voice) == len(again)

    def left(at: int, late: int) -> float:
        piece = voice[at:at + 4800]
        gap = [a - b for a, b in zip(piece, again[at + late:], strict=False)]
        return power(gap) / power(piece)

    places = [round(48_000 * seconds) for seconds in (0.2, 1.5, 2.3, 4.4, 5.5)]
    late = [min(range(-60, 61), key=lambda k, at=at: left(at, k)) for at in places]
    return late, max(left(at, k) for at, k in zip(places, late, strict=True))


async def test_the_clip_made_from_its_rushes_is_the_same_file(episode, tmp_path):
    raw = everywhere()
    asked = json.dumps(raw)
    kept, moved = await pack(raw, episode, str(tmp_path))
    assert json.dumps(raw) == asked                      # the timeline given is not touched
    first = await made(raw, episode, tmp_path / "from-the-episode.mp4")
    assert await made(moved, kept, tmp_path / "from-the-rushes.mp4") == first
    # Nothing but times moved, and by whole seconds.
    for one, other in zip(raw["voice"], moved["voice"], strict=True):
        assert (one["from"] - other["from"]) % 1000 == 0
        assert one["to"] - one["from"] == other["to"] - other["from"]
    assert len(moved.pop("kept")["voice"]) == 3          # passages that nearly touch are one
    assert {**moved, "voice": 0, "pictures": 0} == {**raw, "voice": 0, "pictures": 0}


async def test_the_clip_can_be_dressed_again_without_the_episode(episode, tmp_path):
    """What is changed weeks later gives what the episode would have given."""
    raw = everywhere()
    kept, moved = await pack(raw, episode, str(tmp_path))
    for line in (raw, moved):
        line["pictures"][0] |= {"crop": [0.2, 0.5, 1.5], "look": "bw", "punch": 0}
        line["pictures"][2] |= {"freeze": False, "from": line["pictures"][2]["from"] - 600}
        del line["pictures"][3]["stack"]            # its first view, alone
        line["bands"] = [{"at": 0, "until": 900, "text": "un autre titre", "y": 430}]
        line["voice"][1]["to"] += 90                # a word that was cut too short
        line["sounds"], line["rewinds"] = [], []
    again = await made(moved, kept, tmp_path / "again.mp4")
    assert again == await made(raw, episode, tmp_path / "from-the-episode.mp4")


async def test_a_still_can_move_again_and_nothing_else_is_made_up(episode, tmp_path):
    """Between two passages of the rushes there is nothing: a picture asked there would stay on
    its last frame, or show another scene. It is refused, and so is a voice."""
    raw = clip(6000, picture(0, 3000, 20_000, freeze=True), picture(3000, 6000, 50_000, speed=0.5),
               voice=[{"at": 0, "from": 8_500, "to": 9_500}, {"at": 1000, "from": 70_000,
                                                              "to": 75_000}])
    kept, moved = await pack(raw, episode, str(tmp_path))
    for line in (raw, moved):
        del line["pictures"][0]["freeze"], line["pictures"][1]["speed"]
    assert await made(moved, kept, tmp_path / "b.mp4") == await made(
        raw, episode, tmp_path / "a.mp4")
    moved["pictures"][0]["from"] += 1200
    moved["voice"][0] |= {"from": moved["voice"][0]["from"] + 1200,
                          "to": moved["voice"][0]["to"] + 1200}
    with pytest.raises(TimelineRefused) as error:
        await made(moved, kept, tmp_path / "c.mp4")
    assert [(fault.code, fault.where) for fault in error.value.faults] == [
        ("not_in_the_rushes", "pictures[0]"), ("not_in_the_rushes", "voice[0]")]


async def test_a_clip_that_ends_with_its_episode_is_the_same_too(episode, tmp_path):
    """Past the end, the last picture is held: the rushes must end where the episode does."""
    end = 1000 * SECONDS
    raw = clip(1000, picture(0, 400, 20_000), picture(400, 1000, end - 400),
               voice=[{"at": 0, "from": end - 800, "to": end + 200}])
    kept, moved = await pack(raw, episode, str(tmp_path))
    assert await made(moved, kept, tmp_path / "b.mp4") == await made(
        raw, episode, tmp_path / "a.mp4")


async def test_a_voice_heard_over_other_pictures_is_the_same_too(episode, tmp_path):
    """To decode a sound, FFmpeg starts from the key frame of the pictures before it, and
    resamples it from there: started from elsewhere, no sample is quite the same."""
    keys = [round(1000 * n * 150 * 1001 / 30_000) for n in range(1, 12)]
    raw = clip(6000, picture(0, 6000, 70_000), voice=[
        {"at": 700 * n, "from": key + 260 + 3 * n, "to": key + 860} for n, key in
        enumerate(keys[:8])])
    kept, moved = await pack(raw, episode, str(tmp_path))
    assert await made(moved, kept, tmp_path / "b.mp4") == await made(
        raw, episode, tmp_path / "a.mp4")


async def test_only_what_the_clip_uses_is_kept(episode, tmp_path):
    raw = clip(1000, picture(0, 1000, 70_000),
               voice=[{"at": 0, "from": 70_000, "to": 71_000}])
    kept, _ = await pack(raw, episode, str(tmp_path))
    assert os.path.getsize(kept) < 0.25 * os.path.getsize(episode)
    # Nor the clock of a camera, which only the first passage would follow.
    tracks = [
        [stream["codec_type"] for stream in
         (await rushes._probe(path, "stream=codec_type", "ffprobe"))["streams"]]
        for path in (episode, kept)]
    assert tracks == [["video", "audio", "data"], ["video", "audio"]]


@pytest.mark.parametrize("kind", ["v", "a"])
async def test_nothing_else_is_in_the_rushes(episode, tmp_path, kind):
    """Each packet comes from the episode, whole seconds earlier, and is there once."""
    async def packets(path: str) -> list[tuple[Fraction, Fraction, str]]:
        found = await rushes._probe(path, "packet=pts,dts,size:stream=time_base", "ffprobe",
                                    "-select_streams", f"{kind}:0")
        tick = Fraction(found["streams"][0]["time_base"])
        return [(packet["pts"] * tick, packet["dts"] * tick, packet["size"])
                for packet in found["packets"]]

    kept, _ = await pack(far_apart(), episode, str(tmp_path))
    whole = {(pts % 1, dts - pts, size) for pts, dts, size in await packets(episode)}
    there = await packets(kept)
    assert not [p for p in there if (p[0] % 1, p[1] - p[0], p[2]) not in whole]
    assert len({pts for pts, _, _ in there}) == len(there)
    # Nor does one come from the passage that follows: it would not wait for its turn.
    turn = Fraction(1001, 30_000) if kind == "v" else Fraction(1024, 44_100)
    steps = [after[1] - before[1] for before, after in pairwise(there)]
    assert min(steps) >= turn and max(steps) > 1       # and there is one that follows


@pytest.mark.parametrize("container", ["mp4", "mkv"])
async def test_a_cut_may_go_to_the_very_edge_of_what_is_kept(episode, tmp_path, container):
    """The renderer reads around what it is asked: from the passage before, a decoder shows
    anything until the next key frame, and a voice finds no quiet place to be cut."""
    source = str(tmp_path / f"episode.{container}")
    await ffmpeg("-i", episode, "-c", "copy", source)
    raw = clip(3000, picture(0, 1000, 47_100), picture(1000, 2000, 67_050),
               picture(2000, 3000, 82_010), voice=[
                   {"at": 0, "from": 12_224, "to": 13_224}, {"at": 1000, "from": 20_833,
                                                             "to": 21_833}])
    kept, moved = await pack(raw, source, str(tmp_path))
    edges = {"pictures": [], "voice": []}
    for track, places in edges.items():
        for asked, piece in zip(raw[track], moved[track], strict=True):
            late, here = asked["from"] - piece["from"], piece["from"]
            stretch, = (one for one in moved["kept"][track] if one["from"] <= here <= one["to"])
            assert stretch["from"] <= here - 1000 and here + 2000 <= stretch["to"]
            places += [(at, at + late) for at in (stretch["from"], stretch["to"] - 1000)]
    outs = [tmp_path / "a.mp4", tmp_path / "b.mp4"]
    for n, path in enumerate((source, kept)):
        shots = [picture(1000 * k, 1000 * k + 1000, at[1 - n])
                 for k, at in enumerate(edges["pictures"])]
        said = [{"at": 1000 * k, "from": at[1 - n], "to": at[1 - n] + 1000}
                for k, at in enumerate(edges["voice"] + edges["voice"][:2])]
        await made(clip(6000, *shots, voice=said), path, outs[n])
    assert outs[0].read_bytes() == outs[1].read_bytes()


async def test_the_room_behind_a_voice_stays_the_room_when_a_cut_moves(tmp_path):
    """It is looked for around the longest piece of the voice. Half a second less, and another
    piece is the longest: around that one, the rushes have other scenes."""
    source = str(tmp_path / "speaks.mp4")
    speaks = "if(lt(mod(t,7),6.2),0.3*sin(2*PI*(200+20*floor(t/10))*t),0)+0.004*(random(0)-0.5)"
    await ffmpeg("-f", "lavfi", "-i", "testsrc2=size=64x36:rate=25:duration=160", "-f", "lavfi",
                 "-i", f"aevalsrc='{speaks}':s=16000:d=160", "-c:v", "libx264", "-preset",
                 "ultrafast", "-g", "75", "-c:a", "aac", "-b:a", "96k", source)
    raw = clip(5000, picture(0, 5000, 100_000), voice=[
        {"at": 0, "from": 61_000, "to": 63_100}, {"at": 3000, "from": 141_000, "to": 143_000}])
    kept, moved = await pack(raw, source, str(tmp_path))
    late = raw["voice"][0]["from"] - moved["voice"][0]["from"]
    assert late and moved["kept"]["room"] == {"from": 41_000 - late, "to": 83_100 - late}
    levels = []
    for line, path in ((raw, source), (moved, kept)):
        line["voice"][0]["to"] -= 500
        out = tmp_path / f"{len(levels)}.mp4"
        await made(line, path, out)
        hole = array("h", await ffmpeg("-ss", "1.8", "-t", "1", "-i", str(out), "-map", "0:a",
                                       "-ac", "1", "-f", "s16le", "-"))
        levels.append(decibels(power(hole) / 32768 ** 2))
    assert levels[1] == pytest.approx(levels[0], abs=1.0) and levels[1] < -45


async def test_rushes_of_rushes_are_the_same_rushes(episode, tmp_path):
    """A clip made again is delivered like any other. Cut a second time, its rushes would promise
    a second around each picture that the first ones may not have."""
    kept, moved = await pack(everywhere(), episode, str(tmp_path))
    (tmp_path / "again").mkdir()
    twice, same = await pack(moved, kept, str(tmp_path / "again"))
    assert same == moved and Path(twice).read_bytes() == Path(kept).read_bytes()
    assert twice != kept


@pytest.mark.parametrize("how", [
    ("-g", "3000", "-bf", "0"),                                # one key frame for the whole file
    ("-bf", "3", "-g", "48", "-vf", "fps=24000/1001", "-ar", "48000",
     "-output_ts_offset", "7.3"),                              # its times do not start at zero
], ids=["one-key-frame", "late-cinema"])
async def test_whatever_the_episode_is_written_like(how, tmp_path):
    source = str(tmp_path / "episode.mp4")
    await ffmpeg(*EPISODE, *how, source)
    raw = everywhere()
    kept, moved = await pack(raw, source, str(tmp_path))
    first = await made(raw, source, tmp_path / "a.mp4")
    os.unlink(source)
    assert await made(moved, kept, tmp_path / "b.mp4") == first


@pytest.mark.parametrize("raw", [everywhere(), far_apart()], ids=["everywhere", "far-apart"])
async def test_a_matroska_is_a_matroska_again(episode, tmp_path, raw):
    """It rounds the time of each packet to a millisecond, and FFmpeg counts the samples from the
    first one it reads: the sound is the same if that one is the same."""
    source = str(tmp_path / "episode.mkv")
    await ffmpeg("-i", episode, "-c", "copy", source)
    kept, moved = await pack(raw, source, str(tmp_path))
    assert await made(moved, kept, tmp_path / "b.mp4") == await made(
        raw, source, tmp_path / "a.mp4")


@pytest.mark.parametrize("sound", [
    ("-c:a", "pcm_s16le"),
    ("-c:a", "pcm_s24le", "-ar", "16000", "-ac", "1", "-output_ts_offset", "7.3"),
], ids=["camera", "small-and-late"])
async def test_a_sound_that_is_not_compressed_is_encoded_once(episode, tmp_path, sound):
    """A camera writes its sound as it is, and FFmpeg never cuts it twice into the same packets:
    nothing could tell that one is missing. It is encoded, and stays in its place to the sample."""
    source = str(tmp_path / "camera.mov")
    await ffmpeg("-i", episode, "-c:v", "copy", *sound, source)
    raw = everywhere()
    kept, moved = await pack(raw, source, str(tmp_path))
    found = await rushes._probe(kept, "stream=codec_name", "ffprobe", "-select_streams", "a:0")
    assert found["streams"] == [{"codec_name": "aac"}]
    outs = [tmp_path / "a.mp4", tmp_path / "b.mp4"]
    await made(raw, source, outs[0])
    os.unlink(source)
    await made(moved, kept, outs[1])
    one, other = [await ffmpeg("-i", str(out), "-map", "0:v", "-f", "md5", "-") for out in outs]
    assert one == other
    late, left = await voices_apart(*outs)
    assert late == [0] * 5 and left < 0.01


@pytest.mark.parametrize("container", ["mov", "mkv"])
async def test_an_encoded_sound_does_not_begin_too_early(episode, tmp_path, container):
    """A passage is read from the key frame before it: the rest must not be encoded."""
    source = str(tmp_path / f"camera.{container}")
    await ffmpeg("-i", episode, "-c:v", "copy", "-c:a", "pcm_s16le", source)
    kept, _ = await pack(far_apart(), source, str(tmp_path))
    found = await rushes._probe(kept, "packet=pts_time", "ffprobe", "-select_streams", "a:0")
    times = [float(packet["pts_time"]) for packet in found["packets"]]
    steps = [after - before for before, after in pairwise(times)]
    assert min(steps) > 0.9 * 1024 / 44_100 and max(steps) > 1


@pytest.fixture(scope="module")
async def uneven(tmp_path_factory) -> str:
    """Pictures that come when they can."""
    out = str(tmp_path_factory.mktemp("phone") / "film.mp4")
    await ffmpeg(*EPISODE, "-vf", "select='gt(random(1),0.25)'", "-fps_mode", "vfr",
                 "-bf", "2", "-g", "60", out)
    return out


@pytest.mark.parametrize("turn", [
    ("-display_rotation", "90"), ("-display_rotation", "90", "-display_hflip")],
    ids=["upright", "in-a-mirror"])
async def test_the_film_of_a_phone(uneven, tmp_path, turn):
    """Filmed upright, written lying down. By the camera of the screen, it may be written as in
    a mirror."""
    turned = str(tmp_path / "phone.mp4")
    await ffmpeg(*turn, "-i", uneven, "-c", "copy", turned)
    raw = everywhere()
    kept, moved = await pack(raw, turned, str(tmp_path))
    seen = await read_source(kept, ffprobe_bin="ffprobe")
    assert (seen.width, seen.height) == (360, 640)
    assert await made(moved, kept, tmp_path / "b.mp4") == await made(
        raw, turned, tmp_path / "a.mp4")


@pytest.mark.parametrize(("what", "sound"), [
    ("picture", "copy"), ("sound", "copy"), ("sound", "pcm_s16le")])
async def test_what_is_missing_is_told_while_the_episode_is_still_there(
    episode, tmp_path, monkeypatch, what, sound,
):
    copy, source = rushes._copy, str(tmp_path / "episode.mov")
    await ffmpeg("-i", episode, "-c", "copy", "-c:a", sound, source)

    async def forgets(film, out, seen, heard, *others):
        spans = {"picture": seen, "sound": heard}
        *before, (first, last) = spans[what]
        spans[what] = [*before, (first, last - 2)]
        await copy(film, out, *spans.values(), *others)

    monkeypatch.setattr(rushes, "_copy", forgets)
    with pytest.raises(FFmpegError, match=f"the {what} at .* is not in the rushes"):
        await pack(everywhere(), source, str(tmp_path))


async def test_rushes_that_do_not_begin_like_the_episode_are_told(episode, tmp_path, monkeypatch):
    """FFmpeg counts from the first packet of a file: every picture would be another one."""
    begins = rushes._begins

    async def sooner(path, ffprobe_bin):
        return await begins(path, ffprobe_bin) - (0 if path == episode else 0.064)

    monkeypatch.setattr(rushes, "_begins", sooner)
    with pytest.raises(FFmpegError, match=r"begin at -0\.064 s and not at 0\.000 s"):
        await pack(everywhere(), episode, str(tmp_path))


async def test_a_film_without_the_time_of_its_key_frames_is_told(monkeypatch):
    async def probe(*_):
        return {"packets": [{"dts_time": "12.5"}, {}]}

    monkeypatch.setattr(rushes, "_probe", probe)
    with pytest.raises(FFmpegError, match=r"for 2 passages: \['12\.5', None\]"):
        await rushes._keyframes([13.0, 40.0], 0.0, "film.avi", "ffprobe")


async def test_a_clip_may_come_from_very_many_places(tmp_path):
    """FFmpeg does not add up more than a hundred terms in a row."""
    source = str(tmp_path / "long.mp4")
    await ffmpeg("-f", "lavfi", "-i", "testsrc2=size=64x36:rate=5:duration=660",
                 "-f", "lavfi", "-i", "sine=sample_rate=8000:duration=660",
                 "-c:v", "libx264", "-preset", "ultrafast", "-g", "5", "-c:a", "aac", source)
    raw = clip(22_000, *(picture(200 * n, 200 * n + 200, 6_000 * n) for n in range(110)),
               voice=[{"at": 0, "from": 0, "to": 1000}])
    _, moved = await pack(raw, source, str(tmp_path))
    assert len(moved["kept"]["pictures"]) == 110


def test_passages_move_by_whole_seconds_and_never_meet():
    spans = [(0.7, 3.2), (4.1, 6.0), (60.48, 71.3), (300.1001, 310.0), (311.0, 312.0)]
    passages = _laid_out(spans)
    assert [(p.first, p.last) for p in passages] == [(0.0, 6.0), (60.48, 71.3), (300.1001, 312.0)]
    assert passages[0].shift == 0 and all(isinstance(p.shift, int) for p in passages)
    for one, after in pairwise(passages):
        assert 2.0 <= (after.first - after.shift) - (one.last - one.shift) < 3.0
