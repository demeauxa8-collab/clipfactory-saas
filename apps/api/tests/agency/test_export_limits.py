"""Exports share one disk with the video pipeline: no account may fill it."""

import os
import time
from collections import namedtuple

import pytest

from app.agency import exports
from app.agency.settings import AgencySettings
from app.services import storage

from .helpers import headers
from .test_exports import seed_files

pytestmark = pytest.mark.asyncio


def limits(monkeypatch, **values):
    monkeypatch.setattr(
        exports,
        "get_agency_settings",
        lambda: AgencySettings(_env_file=None, **{"export_min_free_bytes": 0, **values}),
    )


async def ask(api, accounts, library_data):
    return await api.post(
        "/library/exports",
        headers=headers(accounts),
        json={"clip_ids": [str(library_data["clips"][0])]},
    )


async def test_an_agency_queues_a_few_exports_at_a_time(api, accounts, library_data, monkeypatch):
    limits(monkeypatch, export_max_pending=2)
    assert [(await ask(api, accounts, library_data)).status_code for _ in range(3)] == [
        202,
        202,
        429,
    ]


async def test_only_the_latest_archives_stay_on_disk(
    api, accounts, library_data, pool, tmp_path, monkeypatch
):
    await seed_files(pool, library_data, tmp_path)
    limits(monkeypatch, export_max_kept=2)
    made = []
    for _ in range(4):
        made.append((await ask(api, accounts, library_data)).json()["id"])
        assert await exports.process_next_export(pool)
        await exports.cleanup_exports(pool)
        assert len(list(tmp_path.rglob("*.zip"))) <= 2
    statuses = [
        (await api.get(f"/library/exports/{export}", headers=headers(accounts))).json()["status"]
        for export in made
    ]
    assert statuses == ["expired", "expired", "ready", "ready"]


async def test_a_selection_over_the_size_limit_is_refused_at_once(
    api, accounts, library_data, pool, monkeypatch
):
    limits(monkeypatch, export_max_bytes=2048)
    async with pool.acquire() as conn:
        await conn.execute("update clips set bytes=4096 where id=$1", library_data["clips"][0])
    response = await ask(api, accounts, library_data)
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "export_too_large"


async def test_no_archive_is_built_when_the_disk_is_nearly_full(
    api, accounts, library_data, pool, tmp_path, monkeypatch
):
    await seed_files(pool, library_data, tmp_path)
    limits(monkeypatch, export_min_free_bytes=1000)
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(storage, "disk_usage", lambda _: usage(10_000, 9_001, 999))
    export = (await ask(api, accounts, library_data)).json()["id"]
    assert await exports.process_next_export(pool)
    data = (await api.get(f"/library/exports/{export}", headers=headers(accounts))).json()
    assert (data["status"], data["error_code"]) == ("failed", "export_storage_full")
    assert not list(tmp_path.rglob("*.zip"))


async def test_files_without_an_export_are_swept(tmp_path, api):
    folder = tmp_path / "exports" / "deleted-organization" / "export"
    folder.mkdir(parents=True)
    old, interrupted, recent = folder / "a.zip", folder / ".upload-x", folder / "b.zip"
    clip = tmp_path / "clips" / "kept.mp4"
    clip.parent.mkdir()
    two_days_ago = time.time() - 48 * 3600
    for path in (old, interrupted, recent, clip):
        path.write_bytes(b"data")
        if path is not recent:
            os.utime(path, (two_days_ago, two_days_ago))
    storage.delete_older_than("exports", 25 * 3600)
    assert not old.exists() and not interrupted.exists()
    assert recent.exists() and clip.exists()
