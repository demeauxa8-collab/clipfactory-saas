"""The worker does not start without what its editor needs."""

import os

import pytest

from app.pipeline.v4.ready import require_face_tool
from app.settings import Settings, get_settings


@pytest.fixture
def machine(tmp_path):
    """A face tool built after its source, and what it answers to --check."""
    source, tool = tmp_path / "main.swift", tmp_path / "facemap"
    source.write_text("// the source")
    settings = get_settings().model_copy(update={"facemap_bin": str(tool)})

    def build(answer="echo ready", age=1):
        tool.write_text(f"#!/bin/sh\n{answer}\n")
        tool.chmod(0o755)
        now = source.stat().st_mtime
        os.utime(tool, (now + age, now + age))

    async def start():
        await require_face_tool(settings, source)

    return build, start


async def test_a_tool_that_answers_lets_the_worker_start(machine):
    build, start = machine
    build()
    await start()


async def test_a_missing_tool_says_how_to_build_it(machine):
    _, start = machine
    with pytest.raises(RuntimeError, match=r"no face tool.*build_native\.sh"):
        await start()


async def test_a_tool_left_from_an_older_version_is_refused(machine):
    build, start = machine
    build(age=-60)
    with pytest.raises(RuntimeError, match="older than its source"):
        await start()


async def test_a_tool_macos_does_not_answer_is_refused(machine):
    build, start = machine
    build("echo 'facemap: Vision is not there' >&2; exit 1")
    with pytest.raises(RuntimeError, match="Vision is not there"):
        await start()


def test_real_pairs_that_do_not_exist_are_refused_before_the_first_video(tmp_path):
    base = get_settings().model_dump()
    with pytest.raises(ValueError, match="EDITOR_PAIRS_FILE"):
        Settings(**base | {"editor_pairs_file": str(tmp_path / "nowhere.txt")})
    pairs = tmp_path / "pairs.txt"
    pairs.write_text("two clips")
    assert Settings(**base | {"editor_pairs_file": str(pairs)}).editor_pairs_file == str(pairs)


def test_a_refused_setting_is_named_and_its_value_never_shown():
    base = get_settings().model_dump() | {"database_url": "postgresql://worker:hunter2@db"}
    for wrong in ({"editor_pairs_file": "/nowhere"}, {"min_free_disk_gb": "hunter2"}):
        with pytest.raises(ValueError) as refused:
            Settings(**base | wrong)
        assert next(iter(wrong)) in str(refused.value).lower()
        assert "hunter2" not in str(refused.value) and "postgresql" not in str(refused.value)
