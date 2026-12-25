"""The report on a full disk (ops/macos/disk_report.py): what it dares to advise. It only looks."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "ops/macos/disk_report.py"
_spec = importlib.util.spec_from_file_location("disk_report", SCRIPT)
disk_report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(disk_report)


def put(home: Path, name: str, megabytes: int = 1) -> Path:
    path = home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"0" * megabytes * 1_000_000)
    return path


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A home where a megabyte counts for a gigabyte."""

    def weigh(folders):
        return {folder: sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) / 1e6
                for folder in folders}

    monkeypatch.setattr(disk_report, "weigh", weigh)
    monkeypatch.setattr(disk_report, "WORKER_ENV", tmp_path / "no.env")
    monkeypatch.setattr(disk_report.shutil, "disk_usage",
                        lambda _path: SimpleNamespace(free=9e9, total=500e9))
    return tmp_path


@pytest.mark.parametrize(("made", "proof"), [
    ("shop/node_modules", "shop/package.json"),
    ("shop/web/.next", "shop/web/package.json"),
    ("tools/.venv", "tools/.venv/pyvenv.cfg"),
    ("chat/Mesh/.build", "chat/Mesh/Package.swift"),
    ("engine/target", "engine/target/CACHEDIR.TAG"),
    ("chat/out/sim/Build", "chat/out/sim/Build/Intermediates.noindex/x"),
])
def test_a_name_is_not_a_proof(home, made, proof):
    put(home, f"{made}/big")
    assert list(disk_report.made_by_tools(home, busy="")) == []
    put(home, proof)
    assert list(disk_report.made_by_tools(home, busy="")) == [home / made]


def test_a_project_at_work_and_a_link_are_left_out(home, tmp_path):
    put(home, "server/package.json")
    put(home, "server/node_modules/big")
    put(home, "server/linked/package.json")
    (home / "server/linked/node_modules").symlink_to(home / "server/node_modules")
    assert list(disk_report.made_by_tools(home, busy="")) == [home / "server/node_modules"]
    assert list(disk_report.made_by_tools(home, busy=f"n{home}/server/dist\n")) == []


def test_five_lines_the_biggest_first_and_no_advice_on_what_nobody_can_vouch_for(home):
    put(home, "Library/Developer/CoreSimulator/Devices/a", 34)
    put(home, "Library/Caches/a", 5)
    put(home, ".npm/a", 2)
    put(home, "tools/.venv/pyvenv.cfg", 12)
    put(home, "tools/notes", 3)
    put(home, "films/a", 40)
    put(home, "Library/Application Support/Editor/a", 20)
    put(home, "Documents/a", 60)
    lines, behind = disk_report.report(home, busy="").split("\n\nDerrière ces lignes :\n")
    first, *advice, last = lines.splitlines()
    assert first.startswith("Il reste 9 Go sur 500. Sous 10 Go, les vidéos des clients attendent")
    assert [line.split(" : ")[0] for line in advice] == ["1. 34 Go", "2. 12 Go", "3. 7 Go"]
    assert "iPhone" in advice[0] and "projets" in advice[1] and "caches" in advice[2]
    assert "films (40 Go), Library/Application Support/Editor (20 Go), tools (3 Go)" in last
    seen, not_looked_at = behind.split("Pas regardé : ")
    assert "films" not in seen and "Documents" not in lines + seen and "Documents" in not_looked_at


@pytest.mark.parametrize(("written", "said"), [
    ("", 10),
    ("# WORKER_CONCURRENCY=3\nWORKER_CONCURRENCY=2\n", 20),
    ("MIN_FREE_DISK_GB='15'\nWORKER_CONCURRENCY=2\n", 30),
    ("MIN_FREE_DISK_GB=\nWORKER_CONCURRENCY=\n", 10),
])
def test_it_says_the_room_the_worker_really_keeps(home, monkeypatch, tmp_path, written, said):
    env = tmp_path / "worker.env"
    env.write_text(written)
    monkeypatch.setattr(disk_report, "WORKER_ENV", env)
    assert f"Sous {said} Go, les vidéos" in disk_report.report(home, busy="")


def test_with_nothing_to_advise_it_says_so(home):
    put(home, "films/a", 40)
    lines = disk_report.report(home, busy="").splitlines()
    assert lines[1] == "Je n'ai rien trouvé qui se refasse."


@pytest.mark.skipif(sys.platform != "darwin", reason="the sandbox of macOS")
def test_it_can_neither_write_nor_remove(tmp_path):
    kept = put(tmp_path, "Library/Caches/a")
    before = sorted(tmp_path.rglob("*"))
    told = subprocess.run([sys.executable, str(SCRIPT)], env={**os.environ, "HOME": str(tmp_path)},
                          capture_output=True, text=True, timeout=60)
    assert told.returncode == 0 and told.stdout.startswith("Il reste "), told.stderr
    assert sorted(tmp_path.rglob("*")) == before
    for command in (["rm", str(kept)], ["touch", str(tmp_path / "new")]):
        refused = subprocess.run(["sandbox-exec", "-p", disk_report.SANDBOX, *command],
                                 capture_output=True, text=True, timeout=30)
        assert "Operation not permitted" in refused.stderr
    assert sorted(tmp_path.rglob("*")) == before
