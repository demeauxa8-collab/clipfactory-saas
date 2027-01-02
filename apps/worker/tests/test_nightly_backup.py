"""The nightly copy of the database (ops/macos/nightly_backup.py): what counts as a good copy.

Its PostgreSQL tools only pretend here. tests/integration/worker/test_nightly_backup.py makes a real
copy of a real base, and puts it back.
"""

import importlib.util
import os
import stat
import time
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[3] / "ops/macos/nightly_backup.py"
TABLES = ["auth.users", "auth.identities", "public.profiles", "public.plan_definitions",
          "public.subscriptions", "public.credit_ledger", "public.jobs", "public.clips",
          "public.stripe_events"]
URL = "postgresql://postgres.abc:p%40ss%2Fword@pooler.example.com:6543/postgres"

PG_DUMP = """#!/bin/bash
here=$(dirname "$0")
printf '%s\\n' "$@" > "$here/asked"
env | grep '^PG' > "$here/told"
cp "$here/base" "$3"
"""
PG_RESTORE = """#!/bin/bash
cat "${@: -1}"
"""


def base(tables=TABLES, rows=2, end="\\.\n"):
    """What pg_restore says of a copy: each table, its columns, its rows, the mark of its end."""
    return "\n".join(f"COPY {table} (id, \"position\") FROM stdin;\n" + "1\t2\n" * rows + end
                     for table in tables)


@pytest.fixture
def tool(tmp_path, monkeypatch):
    """The script, freshly read: where it looks and what it calls are settled when it starts."""
    settings = tmp_path / "repo/apps/api/.env"
    settings.parent.mkdir(parents=True)
    settings.write_text(f"DATABASE_URL={URL}\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    for name, script in (("pg_dump", PG_DUMP), ("pg_restore", PG_RESTORE)):
        (tools / name).write_text(script)
        (tools / name).chmod(0o755)
    (tools / "base").write_text(base())
    for name, folder in (("CF_REPO", "repo"), ("CF_STATE", "state"), ("CF_PG", "bin")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    spec = importlib.util.spec_from_file_location("nightly_backup", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    mask = os.umask(0o022)
    yield module
    os.umask(mask)


def test_a_copy_is_read_to_its_end_and_only_this_account_can_open_it(tool, capsys):
    tool.backup()
    [copy] = tool.copies()
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600
    assert stat.S_IMODE(tool.COPIES.stat().st_mode) == 0o700
    assert [path.name for path in tool.COPIES.iterdir()] == [copy.name]
    assert "2 comptes, 2 vidéos, 2 clips" in capsys.readouterr().out


def test_the_password_is_never_where_other_programs_can_read_it(tool):
    tool.backup()
    asked, told = (tool.PG / "asked").read_text(), (tool.PG / "told").read_text()
    assert "p@ss/word" not in asked and "pooler.example.com" not in asked
    # The pooler's other port changes connection at each request: a copy keeps the same one.
    for line in ("PGPASSWORD=p@ss/word", "PGUSER=postgres.abc", "PGHOST=pooler.example.com",
                 "PGPORT=5432", "PGDATABASE=postgres", "PGSSLMODE=require"):
        assert line in told.splitlines()


def test_the_open_sessions_are_keys_and_stay_out_of_the_copy(tool):
    tool.backup()
    asked = (tool.PG / "asked").read_text().splitlines()
    for table in ("auth.sessions", "auth.refresh_tokens", "auth.one_time_tokens"):
        assert f"--exclude-table-data={table}" in asked


@pytest.mark.parametrize(("found", "said"), [
    (base([table for table in TABLES if table != "public.clips"]), "il y manque : public.clips"),
    (base(rows=0), "il y manque : auth.users, public.profiles, public.plan_definitions"),
    (base(end=""), "ne se relit pas jusqu'au bout"),
])
def test_a_copy_that_would_give_nothing_back_never_takes_the_place_of_a_good_one(tool, found, said):
    tool.backup()
    kept = tool.copies()
    (tool.PG / "base").write_text(found)
    with pytest.raises(tool.Stop, match=said):
        tool.backup()
    assert tool.copies() == kept


def test_a_copy_goes_after_a_month_but_only_once_a_newer_one_is_good(tool):
    tool.COPIES.mkdir(parents=True)
    ages = {"clipfactory-20261201-043000": 30, "before-restore-20261201-090000": 30,
            "clipfactory-20261205-043000": 26}
    for name, days in ages.items():
        (tool.COPIES / f"{name}.dump").write_text(base())
        os.utime(tool.COPIES / f"{name}.dump", (time.time() - days * 86400,) * 2)
    (tool.PG / "base").write_text(base(end=""))
    with pytest.raises(tool.Stop):
        tool.tonight()
    assert len(list(tool.COPIES.glob("*.dump"))) == 3
    (tool.PG / "base").write_text(base())
    tool.tonight()
    left = sorted(path.stem for path in tool.COPIES.glob("*.dump"))
    assert len(left) == 2 and left[0] == "clipfactory-20261205-043000"


def test_a_night_without_a_copy_is_said(tool, capsys):
    with pytest.raises(tool.Stop, match="AUCUNE COPIE"):
        tool.last()
    tool.backup()
    tool.last()
    assert "il y a 0 h, 2 comptes" in capsys.readouterr().out
    [copy] = tool.copies()
    os.utime(copy, (time.time() - 30 * 3600,) * 2)
    with pytest.raises(tool.Stop, match="N'A PAS EU LIEU"):
        tool.last()


def test_without_the_address_of_the_base_it_says_where_it_looked(tool):
    tool.SETTINGS.write_text("# DATABASE_URL=postgresql://old\nDATABASE_URL=\n")
    with pytest.raises(tool.Stop, match=r"pas de DATABASE_URL dans .*apps/api/\.env"):
        tool.backup()
