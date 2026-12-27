"""The worker does not start without what its editor needs."""

import os

import pytest
from structlog.testing import capture_logs

from app.pipeline.v4.ready import require_tools
from app.settings import Settings, get_settings

TOOLS = {"facemap": "face tool", "wordmap": "word tool"}


@pytest.fixture(params=TOOLS)
def machine(request, tmp_path):
    """A Mac with both tools built after their sources, but the one that is looked at."""
    bad = request.param

    def build(tool=bad, answer="echo ready", age=1):
        path, source = tmp_path / tool, tmp_path / "native" / tool / "main.swift"
        path.write_text(f"#!/bin/sh\n{answer}\n")
        path.chmod(0o755)
        now = source.stat().st_mtime
        os.utime(path, (now + age, now + age))

    for tool in TOOLS:
        (tmp_path / "native" / tool).mkdir(parents=True)
        (tmp_path / "native" / tool / "main.swift").write_text("// the source")
        if tool != bad:
            build(tool)
    settings = get_settings().model_copy(
        update={f"{tool}_bin": str(tmp_path / tool) for tool in TOOLS})

    async def start():
        await require_tools(settings, tmp_path / "native")

    return build, start, TOOLS[bad]


async def test_tools_that_answer_let_the_worker_start(machine):
    build, start, _ = machine
    build()
    await start()


@pytest.mark.parametrize("machine", ["wordmap"], indirect=True)
@pytest.mark.parametrize("heard, told", [("fr (2 of 2 models)", 0), ("no language", 1)])
async def test_a_mac_without_speech_models_starts_and_says_so(machine, heard, told):
    """The cuts are less precise without them; a video that waits for nobody is worse."""
    build, start, _ = machine
    build(answer=f"echo 'ok, hears {heard}'")
    with capture_logs() as said:
        await start()
    assert [line["event"] for line in said].count("worker.no_speech_model") == told


async def test_a_missing_tool_says_how_to_build_it(machine):
    _, start, name = machine
    with pytest.raises(RuntimeError, match=rf"no {name}.*build_native\.sh"):
        await start()


async def test_a_tool_left_from_an_older_version_is_refused(machine):
    build, start, name = machine
    build(age=-60)
    with pytest.raises(RuntimeError, match=rf"{name} is older than its source.*build_native\.sh"):
        await start()


async def test_a_tool_macos_does_not_answer_is_refused(machine):
    build, start, name = machine
    build(answer="echo 'macOS is not there' >&2; exit 1")
    with pytest.raises(RuntimeError, match=f"{name} cannot work.*macOS is not there"):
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
