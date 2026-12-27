#!/usr/bin/env python3
"""The disk is filling up: what takes the room, and what can go. Five lines for whoever decides.

    python3 ops/macos/disk_report.py        the five lines, then the folders behind them

It looks, it writes its five lines, and nothing else: it runs inside a macOS sandbox that refuses
every write and the network. No model is asked. The day it is needed an account may be out of
quota, and a wrong guess costs files that nobody can make again.

A folder is advised only when something in it proves that a tool made it and can make it again:
a name proves nothing. A project at work (a running program, a login item) is left out. The
biggest of the rest is named in the last line, without advice.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

SANDBOX = "(version 1)(allow default)(deny network*)(deny file-write*)"
WORKER_ENV = Path(__file__).resolve().parents[2] / "apps/worker/.env"
WORTH_SAYING_GB = 1.0
DEEPEST = 5  # folders between the home and what a tool made

# macOS asks the person at the screen before a program reads these. Never looked at.
PRIVATE = {
    "Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures",
    "Library/Containers", "Library/Group Containers", "Library/Mobile Documents",
    "Library/CloudStorage", "Library/Mail", "Library/Messages", "Library/Photos",
}
# Only drawers: what counts is what they hold.
DRAWERS = ("", "Library", "Library/Application Support", "Library/Developer")
CACHES = ("Library/Caches", ".cache", ".npm")
SIMULATORS = "Library/Developer/CoreSimulator"
# The name a tool gives, and what must be there to prove that the tool made it.
MADE_BY_A_TOOL = {
    "node_modules": "../package.json",
    ".next": "../package.json",
    ".venv": "pyvenv.cfg",
    ".build": "../Package.swift",
    "target": "CACHEDIR.TAG",
    "Build": "Intermediates.noindex",
}
SIMULATED = "les simulateurs d'iPhone. Xcode en refait ; ce qui était installé dedans part avec"
BUILT = "ce que des projets ont compilé ou installé. Ça se refait en relançant chaque projet"
CACHED = "les caches des applications. Ils se refont tout seuls"


def run(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True, errors="replace").stdout


def weigh(folders: list[Path]) -> dict[Path, float]:
    """The gigabytes each one really takes, counted as the Finder counts them."""
    told = run("du", "-xsk", "--", *map(str, folders)) if folders else ""
    lines = (line.split("\t", 1) for line in told.splitlines() if "\t" in line)
    return {Path(path): int(size) * 1024 / 1e9 for size, path in lines}


def floor_gb() -> float:
    """The room the worker keeps, for each video it makes at once: under it, the others wait."""
    lines = WORKER_ENV.read_text().splitlines() if WORKER_ENV.is_file() else []
    said = {name.strip(): value.strip().strip("\"'")
            for name, _, value in (line.partition("=") for line in lines)}
    return (float(said.get("MIN_FREE_DISK_GB") or 10)
            * int(said.get("WORKER_CONCURRENCY") or 1))


def folders_of(home: Path) -> list[Path]:
    """Every folder the report may name, without the private ones nor the links."""
    drawers = [home / drawer for drawer in DRAWERS if (home / drawer).is_dir()]
    found = sorted(
        Path(entry.path) for drawer in drawers for entry in os.scandir(drawer)
        if entry.is_dir(follow_symlinks=False)
    )
    return [folder for folder in found if folder not in drawers
            and folder.relative_to(home).as_posix() not in PRIVATE]


def at_work(home: Path) -> str:
    """Every folder a program runs in or loads code from, every login item: one text to search."""
    items = [item.read_bytes().decode("utf-8", "replace")
             for item in (home / "Library/LaunchAgents").glob("*.plist")]
    return "\n".join([run("lsof", "-d", "cwd,txt", "-Fn"), *items])


def made_by_tools(home: Path, busy: str) -> Iterator[Path]:
    """What a tool made in the projects of the home, when the project is not at work."""
    for project in folders_of(home):
        if project.parent != home or project.name.startswith(".") or str(project) in busy:
            continue
        for parent, inside, _files in os.walk(project):
            here = Path(parent)
            for name in [name for name in inside if name in MADE_BY_A_TOOL]:
                inside.remove(name)
                folder = here / name
                proof = os.path.normpath(folder / MADE_BY_A_TOOL[name])
                if not folder.is_symlink() and os.path.exists(proof):
                    yield folder
            if len(here.relative_to(home).parts) >= DEEPEST:
                inside.clear()


def report(home: Path, busy: str) -> str:
    disk = shutil.disk_usage(home)
    sizes = weigh(folders_of(home))
    built = weigh(list(made_by_tools(home, busy)))
    simulated = {f: gb for f, gb in sizes.items() if f == home / SIMULATORS}
    cached = {f: gb for f, gb in sizes.items() if f.relative_to(home).as_posix() in CACHES}
    offers = [(sum(found.values()), says, found) for says, found in
              ((SIMULATED, simulated), (BUILT, built), (CACHED, cached))]
    offers = sorted((o for o in offers if o[0] >= WORTH_SAYING_GB), key=lambda o: -o[0])
    advised = {folder: gb for _, _, found in offers for folder, gb in found.items()}
    rest = sorted(
        ((gb - sum(size for f, size in advised.items() if folder in (f, *f.parents)),
          folder.relative_to(home).as_posix()) for folder, gb in sizes.items()), reverse=True)

    free = disk.free / 1e9
    lines = [f"Il reste {free:.0f} Go sur {disk.total / 1e9:.0f}. Sous {floor_gb():.0f} Go, les vidéos "
             "des clients attendent, et repartent seules quand la place revient."]
    lines += [f"{n}. {gb:.0f} Go : {says}." for n, (gb, says, _) in enumerate(offers, 1)]
    lines += ["Je n'ai rien trouvé qui se refasse."] if not offers else []
    biggest = ", ".join(f"{name} ({gb:.0f} Go)" for gb, name in rest[:3])
    lines += [f"Le plus gros du reste : {biggest}. Rien ne dit que ça se refait : à toi de voir."]
    behind = [f"  {gb:6.1f} Go  {folder}" for _, _, found in offers
              for folder, gb in sorted(found.items(), key=lambda f: -f[1]) if gb >= 0.1]
    return "\n".join([*lines, "", "Derrière ces lignes :", *behind, "",
                      f"Pas regardé : {', '.join(sorted(PRIVATE))}"])


if __name__ == "__main__":
    if "--inside" not in sys.argv:
        os.execv("/usr/bin/sandbox-exec", ["sandbox-exec", "-p", SANDBOX, sys.executable, "-B",
                                           str(Path(__file__).resolve()), "--inside"])
    print(report(Path.home(), at_work(Path.home())))
