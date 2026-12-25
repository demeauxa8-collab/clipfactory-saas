"""What the ear points at, on voices made of sine waves: every event is planted, nothing is real."""

import asyncio
import json
import math
import shutil
import wave
from types import SimpleNamespace

import pytest

from app.models import Transcript, TranscriptWord
from app.pipeline import sound_marks
from app.pipeline.ffmpeg import FFmpegError
from app.pipeline.v4.loudness import Loudness

np = pytest.importorskip("numpy")
RATE = 16_000
ALTO, BASS = (750, 1700), (400, 1000)  # where two throats resonate
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")


def spoken(seconds, db, hz, throat):
    """Harmonics shaped by a throat, in syllables, on a pitch that is never held: a voice."""
    t = np.arange(round(seconds * RATE)) / RATE
    turn = 2 * np.pi * np.cumsum(hz * (1 + 0.05 * np.sin(2 * np.pi * 1.3 * t))) / RATE
    out = np.zeros(len(t))
    for k in range(1, int(4000 / hz)):
        near = sum(math.exp(-(((k * hz - f) / 300) ** 2)) for f in throat)
        out += (near + 0.2) / k * np.sin(k * turn + k)
    out *= 0.7 + 0.3 * np.sin(2 * np.pi * 5 * t)
    return out * 10 ** (db / 20) / np.sqrt(np.mean(out**2))


def episode(phrases, path):
    """[(seconds, silence after it, dB, Hz, throat)] as a file, with one word every quarter second.

    Returns the transcript and where each phrase starts and ends.
    """
    rng = np.random.default_rng(7)
    sound, words, spans, at = [np.zeros(RATE // 2)], [], [], 0.5
    for seconds, after, db, hz, throat in phrases:
        sound += [spoken(seconds, db, hz, throat), np.zeros(round(after * RATE))]
        count = round(seconds * 4)
        for i in range(count):
            end = "." if i == count - 1 else ""
            start = at + i * seconds / count
            words.append(TranscriptWord(f"mot{i}{end}", start, start + seconds / count))
        spans.append((at, at + seconds))
        at += seconds + after
    audio = np.concatenate(sound)
    audio = audio + rng.normal(0, 10 ** (-72 / 20), len(audio))
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        out.writeframes(np.clip(audio * 32768, -32768, 32767).astype("<i2").tobytes())
    return Transcript("", words), spans


def calm(count, db=-26, hz=120, throat=ALTO, seed=0):
    """A person who tells something without raising or lowering the voice."""
    rng = np.random.default_rng(seed)
    return [
        (2.0, 0.4, db + rng.uniform(-0.6, 0.6), hz * 2 ** (rng.uniform(-0.6, 0.6) / 12), throat)
        for _ in range(count)
    ]


def marks(path, transcript, limit=80, heard=None):
    return sound_marks._marks(str(path), transcript, heard or sound_marks._Heard(), limit)


def test_a_silence_a_cry_and_a_murmur_are_found_where_they_happen(tmp_path):
    phrases = calm(60)
    phrases[15] = (2.0, 2.4, -26, 120, ALTO)
    phrases[30] = (2.0, 0.4, -15, 170, ALTO)
    phrases[45] = (2.0, 0.4, -39, 95, ALTO)
    transcript, spans = episode(phrases, tmp_path / "e.wav")
    found = marks(tmp_path / "e.wav", transcript)
    assert [m["kind"] for m in found] == ["silence", "monte", "tombe"]
    silence, cry, murmur = found
    assert (silence["from"], silence["to"]) == pytest.approx((spans[15][1], spans[16][0]), abs=0.04)
    assert silence["at"] == silence["from"] and silence["what"] == "silence lourd de 2,4 s"
    assert silence["seconds"] == pytest.approx(2.4, abs=0.05)
    assert (cry["from"], cry["to"]) == pytest.approx(spans[30], abs=0.04)
    assert cry["what"] == "la voix explose" and cry["db"] == pytest.approx(11, abs=1.5)
    assert cry["from"] <= cry["at"] <= cry["from"] + 0.3
    assert (murmur["from"], murmur["to"]) == pytest.approx(spans[45], abs=0.04)
    assert murmur["what"] == "la voix tombe, presque un murmure"
    assert {m["who"] for m in found} == {None}  # one voice only: nobody to name


def test_the_marks_keep_the_format_of_the_card(tmp_path):
    phrases = calm(50)
    phrases[20] = (2.0, 1.9, -15, 170, ALTO)
    transcript, _ = episode(phrases, tmp_path / "e.wav")
    found = marks(tmp_path / "e.wav", transcript)
    assert json.loads(json.dumps(found, ensure_ascii=False)) == found
    for m in found:
        assert type(m["from"]) is type(m["to"]) is type(m["at"]) is float
        assert m["from"] <= m["at"] <= m["to"]
        assert m["force"] in range(1, 6) and type(m["force"]) is int
    assert sorted(m["rank"] for m in found) == list(range(1, len(found) + 1))
    assert found == sorted(found, key=lambda m: m["from"])


def test_nothing_stands_out_of_a_flat_episode(tmp_path):
    transcript, _ = episode(calm(50), tmp_path / "e.wav")
    assert marks(tmp_path / "e.wav", transcript) == []


def test_each_voice_is_compared_with_itself(tmp_path):
    # The guest is 9 dB quieter than the host. When the guest speaks as loud as the host usually
    # does, the guest is shouting; the host, at the same level, is not.
    phrases = []
    for block in range(12):
        phrases += calm(5, -24, 190, ALTO, block) if block % 2 else calm(7, -33, 105, BASS, block)
    phrases[38] = (2.0, 0.4, -22, 130, BASS)
    transcript, spans = episode(phrases, tmp_path / "e.wav")
    found = marks(tmp_path / "e.wav", transcript)
    assert [(m["kind"], m["who"], m["what"]) for m in found] == [
        ("monte", "voix principale", "la voix explose")
    ]
    assert found[0]["from"] == pytest.approx(spans[38][0], abs=0.04)


def test_a_jingle_is_not_a_voice(tmp_path):
    phrases = calm(60)
    phrases[30] = (2.0, 0.4, -15, 170, ALTO)
    transcript, spans = episode(phrases, tmp_path / "e.wav")
    assert len(marks(tmp_path / "e.wav", transcript)) == 1
    music = sound_marks._Heard(music=np.array([spans[30][0] + 0.2, spans[30][0] + 0.7]))
    assert marks(tmp_path / "e.wav", transcript, heard=music) == []


def test_silence_or_no_sound_at_all(tmp_path):
    for seconds in (0, 3):
        with wave.open(str(tmp_path / "e.wav"), "wb") as out:
            out.setparams((1, 2, RATE, 0, "NONE", ""))
            out.writeframes(bytes(2 * RATE * seconds))
        assert marks(tmp_path / "e.wav", Transcript("", [])) == []


def test_a_voice_without_a_transcript_still_has_its_silences(tmp_path):
    phrases = calm(50)
    phrases[20] = (2.0, 2.4, -26, 120, ALTO)
    episode(phrases, tmp_path / "e.wav")
    assert [m["kind"] for m in marks(tmp_path / "e.wav", Transcript("", []))] == ["silence"]


def test_the_blank_after_the_goodbye_is_not_a_silence(tmp_path):
    phrases = calm(50)
    phrases[20] = (2.0, 1.9, -26, 120, ALTO)
    phrases[-2] = (2.0, 4.0, -26, 120, ALTO)
    transcript, spans = episode(phrases, tmp_path / "e.wav")
    found = marks(tmp_path / "e.wav", transcript)
    assert [m["seconds"] for m in found] == pytest.approx([1.9, 4.0], abs=0.05)
    transcript.words = [w for w in transcript.words if w.start < spans[-1][0]]  # a sound, no word
    found = marks(tmp_path / "e.wav", transcript)
    assert [m["seconds"] for m in found] == pytest.approx([1.9], abs=0.05)


# --- which moments are kept -------------------------------------------------------


def moment(kind, start, strength, seconds=1.0, who=1.0):
    return sound_marks._Moment(kind, start, start + seconds, start, strength, who)


def test_the_rarest_come_first_whatever_their_kind():
    ordinary = [moment("monte", 60.0 * i, 1.2) for i in range(1, 50)]
    kept = sound_marks._choose([*ordinary, moment("silence", 30, 3.4)], 1.0, 10)
    assert kept[0][0].kind == "silence" and len(kept) == 10
    assert kept[0][1] > kept[1][1] + 1


def test_a_flat_hour_is_not_filled_up_with_weak_moments():
    weak = [moment("tombe", 20.0 * i, 0.6) for i in range(150)]
    assert len(sound_marks._choose(weak, 1.0, 80)) < 50


def test_one_instant_gives_one_mark():
    laugh, rise = moment("rire", 10, 3.0, 3.0), moment("monte", 12.5, 1.5, 3.0)
    again = moment("rire", 13.1, 2.0)  # the same laugh, after a breath
    other = moment("rire", 13.1, 2.0, who=-1.0)  # somebody else laughs next
    kept = [m for m, _ in sound_marks._choose([laugh, rise, again], 1.0, 80)]
    assert kept == [laugh]
    assert len(sound_marks._choose([laugh, other], 1.0, 80)) == 2


def test_a_silence_weighs_more_before_a_voice_that_falls():
    alone, before = moment("silence", 100, 2.0), moment("silence", 500, 2.0)
    fall = moment("tombe", 501, 2.2)
    weight = sound_marks._weigh([alone, before, fall], 1.0)
    assert weight[1] > weight[0]


def test_a_stop_on_a_word_nobody_stops_on_is_a_search_for_words():
    words = [TranscriptWord(w, i, i + 1) for i, w in enumerate("si tu veux. ".split() * 20)]
    paused = {i for i, w in enumerate(words) if w.word == "veux."}
    assert sound_marks._hanging(words, paused) == {"si", "tu"}


# --- the tool that hears laughs ---------------------------------------------------


def _tool(tmp_path, monkeypatch, script):
    path = tmp_path / "soundmap"
    if script is not None:
        path.write_text("#!/bin/sh\n" + script)
        path.chmod(0o755)
    monkeypatch.setattr(sound_marks, "get_settings", lambda: SimpleNamespace(
        soundmap_bin=str(path), ffmpeg_bin="ffmpeg"))


def _heard(starts, **likely):
    quiet = [0.0] * len(starts)
    return json.dumps({"window": 1, "starts": starts, "values": {
        "laugh": quiet, "speech": quiet, "music": quiet, **likely}})


def test_a_laugh_is_found_then_timed_every_50_ms(tmp_path, monkeypatch):
    episode(calm(20), tmp_path / "e.wav")
    starts = [i / 2 for i in range(60)]
    coarse = _heard(starts, laugh=[0.8 if 20 <= t < 22 else 0.1 for t in starts])
    # The laugh starts 0.9 s into the excerpt, which itself starts 0.6 s before 20 s.
    fine = [i / 20 for i in range(70)]
    close = _heard(fine, laugh=[0.9 if 0.7 <= t < 2 else 0.0 for t in fine])
    script = f"case $1 in --window) echo '{close}';; *) echo '{coarse}';; esac\n"
    _tool(tmp_path, monkeypatch, script)
    work = tmp_path / "work"
    work.mkdir()
    heard = asyncio.run(sound_marks._hear(str(tmp_path / "e.wav"), str(work), 10))
    (start, end, strength), = heard.laughs
    assert (start, end) == pytest.approx((20.3, 21.65), abs=0.06)
    assert strength > 2.4  # enough for "éclat de rire"
    assert list(work.iterdir()) == []


def test_two_bursts_a_second_apart_are_one_laugh():
    starts = np.arange(20) / 2
    likely = np.zeros(20)
    likely[[4, 5, 8, 9, 15]] = 0.6
    spans = [(start, end) for start, end, _ in sound_marks._laughter(starts, likely)]
    assert spans == [(2.0, 5.5), (7.5, 8.5)]


@pytest.mark.parametrize("script", [
    None,
    "echo 'soundmap: cannot open the file' >&2\nexit 1\n",
    "echo 'not json'\n",
    "echo '{}'\n",
    'echo \'{"starts": [0, 0.5], "values": {"laugh": [1], "speech": [0], "music": [0]}}\'\n',
])
def test_without_the_tool_the_other_marks_are_there(tmp_path, monkeypatch, script):
    _tool(tmp_path, monkeypatch, script)
    heard = asyncio.run(sound_marks._hear(str(tmp_path / "e.wav"), str(tmp_path), 10))
    assert heard.laughs == [] and len(heard.music) == 0


# --- from a file ------------------------------------------------------------------


@needs_ffmpeg
def test_the_envelope_reads_as_the_editor_expects(tmp_path, monkeypatch):
    _tool(tmp_path, monkeypatch, None)
    t = np.arange(2 * RATE) / RATE
    tone = 0.1 * np.sqrt(2) * np.sin(2 * np.pi * 1000 * t)  # -20 dB
    sound = np.concatenate([tone, np.zeros(RATE), tone])
    with wave.open(str(tmp_path / "e.wav"), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        out.writeframes((sound * 32768).astype("<i2").tobytes())
    work = tmp_path / "work"
    work.mkdir()
    data = asyncio.run(sound_marks.read_envelope(str(tmp_path / "e.wav"), str(work)))
    assert len(data) == 500
    assert set(data[10:190]) <= {159, 160, 161} and max(data[210:290]) < 40
    (start, end), = Loudness(data).silences(0.5, 4.5)
    assert (start, end) == pytest.approx((2, 3), abs=0.03)
    assert list(work.iterdir()) == []


@needs_ffmpeg
def test_an_episode_from_its_file_and_nothing_left_behind(tmp_path, monkeypatch):
    _tool(tmp_path, monkeypatch, None)
    phrases = calm(50)
    phrases[20] = (2.0, 2.4, -26, 120, ALTO)
    transcript, spans = episode(phrases, tmp_path / "e.wav")
    work = tmp_path / "work"
    work.mkdir()
    read = sound_marks.read_marks(str(tmp_path / "e.wav"), transcript, workdir=str(work))
    mark, = asyncio.run(read)
    assert mark["kind"] == "silence" and mark["from"] == pytest.approx(spans[20][1], abs=0.04)
    assert list(work.iterdir()) == []


@needs_ffmpeg
def test_a_source_without_sound(tmp_path, monkeypatch):
    _tool(tmp_path, monkeypatch, None)
    (tmp_path / "e.mp4").write_bytes(b"not a video")
    work = tmp_path / "work"
    work.mkdir()
    source = str(tmp_path / "e.mp4")
    # The editor cannot work without the envelope, and says so. It can without the marks.
    with pytest.raises(FFmpegError):
        asyncio.run(sound_marks.read_envelope(source, str(work)))
    assert asyncio.run(sound_marks.read_marks(source, Transcript("", []), workdir=str(work))) == []
    assert list(work.iterdir()) == []


def test_without_numpy_there_are_no_marks_and_no_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(sound_marks, "np", None)
    read = sound_marks.read_marks("nowhere.mp4", Transcript("", []), workdir=str(tmp_path))
    assert asyncio.run(read) == []
