"""What a video keeps from one attempt to the next."""

import pytest
from structlog.testing import capture_logs

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline.job_memory import JobMemory

HEARD = Transcript(
    text="Le chien dort.",
    words=[
        TranscriptWord("Le", 0.0, 0.2, 0.9),
        TranscriptWord("chien", 0.2, 0.6),
        TranscriptWord("dort.", 0.6, 1.0),
    ],
    language="fr",
    sentences=[TranscriptSentence("Le chien dort.", 0.0, 1.0)],
    asr_backend="openrouter",
)


def test_a_transcript_is_read_back_as_it_was(tmp_path):
    memory = JobMemory(tmp_path / "memory")
    assert memory.read_transcript(61.0) is None
    memory.write_transcript(HEARD, 61.0)
    assert memory.read_transcript(61.04) == HEARD


def test_the_transcript_of_another_length_is_not_the_one_of_this_video(tmp_path):
    memory = JobMemory(tmp_path / "memory")
    memory.write_transcript(HEARD, 61.0)
    assert memory.read_transcript(75.0) is None


def test_what_a_video_keeps_is_private_and_goes_with_it(tmp_path):
    memory = JobMemory(tmp_path / "job" / "memory")
    memory.write("page", {"titre": "Le chien"})
    assert memory.folder.stat().st_mode & 0o077 == 0
    assert memory.read("page") == {"titre": "Le chien"}
    memory.forget()
    assert not memory.folder.exists()
    memory.forget()


def test_a_disk_that_fails_is_no_reason_to_stop(tmp_path):
    (tmp_path / "memory").write_text("not a folder")
    memory = JobMemory(tmp_path / "memory")
    memory.write("page", {"titre": "Le chien"})
    assert memory.read("page") is None


def test_a_page_cut_in_half_was_never_written(tmp_path):
    memory = JobMemory(tmp_path / "memory")
    memory.write("page", {"titre": "Le chien"})
    (memory.folder / "page.json").write_text('{"titre": "Le ch')
    assert memory.read("page") is None


@pytest.mark.parametrize(
    "damage",
    [
        lambda kept: kept["transcript"]["words"][0].update(speaker="A"),
        lambda kept: kept["transcript"]["words"][1].pop("end"),
        lambda kept: kept["transcript"].pop("sentences"),
        lambda kept: kept.pop("duration"),
        lambda kept: kept.update(duration="61"),
        lambda kept: kept.update(transcript=[]),
    ],
)
def test_a_transcript_kept_in_another_shape_is_made_again(tmp_path, damage):
    """Another version of this code wrote it, or the disk damaged it: the video goes on."""
    memory = JobMemory(tmp_path / "memory")
    memory.write_transcript(HEARD, 61.0)
    kept = memory.read("transcript")
    damage(kept)
    memory.write("transcript", kept)
    with capture_logs() as said:
        assert memory.read_transcript(61.0) is None
    assert [line["event"] for line in said] == ["pipeline.memory_not_read"]


def test_a_page_that_is_there_and_cannot_be_read_is_said(tmp_path):
    memory = JobMemory(tmp_path / "memory")
    with capture_logs() as said:
        assert memory.read("page") is None, "never written: nothing to say"
    assert said == []
    memory.write("page", {"titre": "Le chien"})
    (memory.folder / "page.json").write_text('{"titre": "Le ch')
    with capture_logs() as said:
        assert memory.read("page") is None
    assert [line["event"] for line in said] == ["pipeline.memory_not_read"]

