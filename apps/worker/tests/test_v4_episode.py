"""What the editor is given of a video nobody opened, and who is who in it."""

import asyncio
import copy
from dataclasses import replace

import pytest
from interview_story import made, talk
from v4_story import material, sound_of

from app.models import Transcript, TranscriptWord
from app.pipeline.v4 import episode
from app.pipeline.v4.campaign import GUEST, HOST, Campaign, Person
from app.pipeline.v4.material import named

ONE, TWO = "personne 1", "personne 2"
LAUGH = {"from": 3.1, "to": 3.6, "what": "un rire", "force": 4, "kind": "rire"}
SILENCE = {"from": 1.0, "to": 2.2, "what": "un silence", "force": 3, "kind": "silence"}


@pytest.fixture(scope="module")
def plans(tmp_path_factory):
    return made(talk(), tmp_path_factory.mktemp("eye"))


def test_the_measures_become_what_the_editor_reads(plans):
    words = material().transcript
    m = episode.lay_out(words, sound_of(words).data, [LAUGH, SILENCE], plans, None)
    assert [shot.start for shot in m.shots] == sorted(shot.start for shot in m.shots)
    shot = m.shot_at(5.0)
    assert set(shot.crops) == {ONE} and set(shot.crops[ONE]) == {"wide", "medium", "close"}
    assert m.speaker(5.0, 6.0) == ONE
    assert m.cameras[shot.camera] != shot.camera, "a camera is told by what it shows"
    assert {face.who for face in m.faces} == {ONE, TWO}
    assert {(s.start, s.scene) for s in m.shots} == {
        (raw["from"], raw.get("scene")) for raw in plans["shots"]}
    assert {face.scene for face in m.faces} == {m.shot_at(5.0).scene} != {None}
    assert all(face.crop.most >= face.crop.zoom and face.eyes for face in m.faces)
    assert [(s.what, s.silent) for s in m.sounds] == [("un silence", True), ("un rire", False)]
    assert len(m.seen) == len(plans["faces"]) > 0
    for (face,) in m.seen_between(5.0, 6.0):  # one person, whom the frame is around
        assert 5.0 <= face.at <= 6.0 and face.left < shot.crops[ONE]["close"].x < face.right
        assert face.crown < face.brows < face.mouth < face.chin
    assert m.units and m.gaps.seconds(0) >= 0


def test_who_listens_is_seen_in_the_shot_and_is_no_passer_by(plans):
    """A camera keeps a frame for everybody it ever filmed. In a video that moves about, the frame
    of somebody who left shows a wall; and whoever chats behind the speaker hears nothing."""
    words, alone, together, later = material().transcript, 10, 130, 204

    def told(**changes):
        """TWO is seen three times beside ONE, and their lips are read still the second time."""
        given = copy.deepcopy(plans)
        next(person for person in given["persons"] if person["id"] == TWO).update(changes)
        return episode.lay_out(words, sound_of(words).data, [], given, None)

    def listen(at, **changes):
        return told(**changes).shot_at(at).listeners

    assert listen(alone) == {ONE} and listen(together) == listen(later) == {ONE, TWO}
    seen = next(person for person in plans["persons"] if person["id"] == TWO)["shots"]
    gone = [shot for shot in seen if shot["from"] != told().shot_at(together).start]
    assert listen(together, shots=gone) == {ONE} and listen(later, shots=gone) == {ONE, TWO}
    # Never heard in the whole episode: their lips have to be seen still, and in that very shot.
    assert listen(together, speaks=0) == {ONE, TWO} and listen(later, speaks=0) == {ONE}
    for seconds, who in ((0.7, {ONE}), (0.9, {ONE, TWO})):
        breath = [{"from": 130.0, "to": 130.0 + seconds}, {"from": 182.0, "to": 200.0}]
        assert listen(together, speaks=0, quiet=breath) == who
    assert named(told(), {TWO: "Solenne Kermadec"}).shot_at(together).listeners == {
        ONE, "Solenne Kermadec"}


def test_a_word_is_doubtful_only_when_the_transcription_says_so():
    words = [TranscriptWord("Le", 0, 0.2), TranscriptWord("Kanz", 0.2, 0.6, 0.1)]
    words.append(TranscriptWord("dort", 0.6, 1.0, 0.9))
    assert episode.doubtful(Transcript("", words)) == [1]


@pytest.mark.parametrize(
    ("seen", "names"),
    [
        # nothing speaks for a name: the reader of the page is believed
        ({ONE: {"name": ""}, TWO: {"name": ""}}, {ONE: "Idriss Valcourt", TWO: "Solenne Kermadec"}),
        # the video has its proof: it wins, and the name leaves the voice it was guessed on
        (
            {ONE: {"name": "Solenne Kermadec"}, TWO: {"name": ""}},
            {ONE: "Solenne Kermadec"},
        ),
        # half a proof for the same name agrees with the reader; for another one, nobody is named
        (
            {
                ONE: {"name": "", "maybe": "Idriss Valcourt"},
                TWO: {"name": "", "maybe": "Idriss Valcourt"},
            },
            {ONE: "Idriss Valcourt"},
        ),
        (
            {ONE: {"name": "", "against": [{"kind": "banner"}]}, TWO: {"name": ""}},
            {TWO: "Solenne Kermadec"},
        ),
    ],
)
def test_the_wrong_name_under_a_face_is_worse_than_none(monkeypatch, seen, names):
    monkeypatch.setattr(episode, "name_them", lambda *_: seen)
    guessed = Campaign(
        people=(Person("Idriss Valcourt", GUEST, ONE), Person("Solenne Kermadec", HOST, TWO))
    )
    assert episode.recognised(guessed, [], Transcript("", [])).names == names


def test_everything_rests_on_the_time_the_words_are_really_said(monkeypatch, tmp_path, plans):
    true, done, given = material().transcript, [], {}
    heard = replace(true, words=[replace(w, start=w.start + 4, end=w.end + 4) for w in true.words])

    async def clock(source, transcript, *, workdir):
        given["clock"] = (source, transcript, workdir)
        await asyncio.sleep(0.01)
        done.append("clock")
        return true

    async def envelope(source, workdir):
        done.append("envelope")
        return sound_of(true).data

    async def marks(source, transcript, *, workdir):
        done.append("marks")
        given["marks"] = transcript
        return []

    async def look(source, *, workdir):
        done.append("eye")
        return plans

    for name, step in (("true_clock", clock), ("read_envelope", envelope), ("read_marks", marks),
                       ("read_plans", look)):
        monkeypatch.setattr(episode, name, step)
    m, _ = asyncio.run(
        episode.read_episode("source.mp4", heard, heatmap=None, workdir=tmp_path / "memory"))
    assert given["clock"] == ("source.mp4", heard, str(tmp_path / "memory"))
    assert done[0] == "clock" and set(done) == {"clock", "envelope", "marks", "eye"}
    assert given["marks"] is m.transcript is true and m.gaps.words is true.words


def test_the_ear_and_the_eye_work_together_and_stop_together(monkeypatch, tmp_path, plans):
    words = material().transcript
    where, stopped = [], []

    async def clock(source, transcript, *, workdir):
        return transcript

    async def envelope(source, workdir):
        return sound_of(words).data

    async def marks(source, transcript, *, workdir):
        return [LAUGH]

    async def look(source, *, workdir):
        where.append((source, workdir))
        return plans

    monkeypatch.setattr(episode, "true_clock", clock)
    monkeypatch.setattr(episode, "read_envelope", envelope)
    monkeypatch.setattr(episode, "read_marks", marks)
    monkeypatch.setattr(episode, "read_plans", look)
    folder = tmp_path / "job" / "memory"

    def read():
        return asyncio.run(episode.read_episode("source.mp4", words, heatmap=None, workdir=folder))

    m, persons = read()
    assert [person["id"] for person in persons] == [ONE, TWO] and m.faces
    kept = ("source.mp4", str(folder / "eye"))
    assert where == [kept], "what takes minutes is kept with the job"

    async def begun_before_the_words():
        seen = asyncio.create_task(episode.look_ahead("source.mp4", workdir=folder))
        return await episode.read_episode(
            "source.mp4", words, heatmap=None, workdir=folder, seen=seen
        )

    assert asyncio.run(begun_before_the_words())[1] == persons
    assert where == [kept, kept], "the picture is looked at once"

    async def slow(source, transcript, *, workdir):
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            stopped.append("ear")
            raise

    async def blind(source, *, workdir):
        raise RuntimeError("the face tool failed")

    monkeypatch.setattr(episode, "read_marks", slow)
    monkeypatch.setattr(episode, "read_plans", blind)
    with pytest.raises(RuntimeError):
        read()
    assert stopped == ["ear"]
