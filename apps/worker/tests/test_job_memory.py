"""What a video keeps from one attempt to the next."""

import os
import time

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline.job_memory import LEFT_BEHIND_SECONDS, JobMemory, sweep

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


def test_only_the_videos_nobody_tries_any_more_are_swept(tmp_path):
    """A worker that is killed never comes back to forget its video."""
    old, fresh = (JobMemory.beside(str(tmp_path / job / "attempt")) for job in ("old", "fresh"))
    for memory in (old, fresh):
        memory.write("page", {"title": "x"})
    kept = tmp_path / "kept-sources" / "old" / "source.mp4"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"a source its owner asked to keep")
    long_ago = time.time() - LEFT_BEHIND_SECONDS - 60
    os.utime(old.folder, (long_ago, long_ago))
    os.utime(kept.parent, (long_ago, long_ago))
    sweep(str(tmp_path))
    assert not (tmp_path / "old").exists()
    assert fresh.read("page") == {"title": "x"} and kept.exists()


def test_a_sweep_leaves_the_folder_of_an_attempt_at_work(tmp_path):
    memory = JobMemory.beside(str(tmp_path / "job" / "attempt"))
    memory.write("page", {})
    source = tmp_path / "job" / "attempt" / "source.mp4"
    source.parent.mkdir()
    source.write_bytes(b"downloading")
    os.utime(memory.folder, (0, 0))
    sweep(str(tmp_path))
    assert source.exists() and not memory.folder.exists()
