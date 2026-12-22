import asyncio
import csv
import io
import json
from zipfile import ZipFile

import pytest

from app.agency import exports
from app.agency.export_files import ascii_name, caption_srt
from app.agency.settings import AgencySettings
from app.services import storage

from .helpers import headers

pytestmark = pytest.mark.asyncio


async def seed_files(pool, library_data, root):
    async with pool.acquire() as conn:
        keys = await conn.fetch(
            "select r2_key from clips where id=any($1::uuid[])", library_data["clips"]
        )
    for row in keys:
        path = root / row["r2_key"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"video" * 100)
        path.with_suffix(".manifest.json").write_text(
            json.dumps(
                {
                    "captions": {
                        "cues": [
                            {
                                "timeline_in_ms": 0,
                                "timeline_out_ms": 1000,
                                "words": [{"text": "Bonjour"}],
                            }
                        ]
                    }
                }
            )
        )


async def test_archive_roundtrip_signed_link_and_cleanup(
    api, accounts, library_data, pool, tmp_path
):
    await seed_files(pool, library_data, tmp_path)
    h = headers(accounts)
    rules = {
        "max_duration_seconds": 60,
        "required_mentions": ["@marque"],
        "required_hashtags": ["#été"],
    }
    await api.put(f"/campaigns/{library_data['campaign']}/brief", headers=h, json={"rules": rules})
    async with pool.acquire() as conn:
        await conn.execute("update clips set title=null,hook_text=null where idx=2")
    r = await api.post(
        "/library/exports", headers=h, json={"clip_ids": [str(x) for x in library_data["clips"]]}
    )
    assert r.status_code == 202, r.text
    eid = r.json()["id"]
    assert (await api.get("/library/exports/" + eid, headers=h)).json()["status"] == "queued"
    assert await exports.process_next_export(pool)
    assert not await exports.process_next_export(pool)
    data = (await api.get("/library/exports/" + eid, headers=h)).json()
    assert data["status"] == "ready" and data["expires_in_seconds"] <= 300
    response = await api.get(data["url"])
    assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == 'attachment; filename="clips.zip"'
    with ZipFile(io.BytesIO(response.content)) as zipped:
        assert len([n for n in zipped.namelist() if n.endswith(".mp4")]) == 3
        assert len([n for n in zipped.namelist() if n.endswith(".srt")]) == 3
        assert all(n.isascii() for n in zipped.namelist())
        rows = list(csv.DictReader(io.StringIO(zipped.read("clips.csv").decode("utf-8-sig"))))
        assert (
            len(rows) == 3
            and rows[0]["subtitle_text"] == "Bonjour"
            and rows[0]["srt_status"] == "available"
            and "t=10" in rows[0]["source_url"]
        )
        # One text to copy next to each video, exactly as it must be published.
        texts = {
            row["file"]: zipped.read(row["file"].removesuffix(".mp4") + ".txt").decode("utf-8-sig")
            for row in rows
        }
        assert sorted(texts.values()) == [
            "@marque\n#été",
            "Clip 0\n@marque\n#été",
            "Clip 1\n@marque\n#été",
        ]
        for row in rows:
            assert row["compliance"] == "to_complete"
            assert row["compliance_notes"] == (
                "Add to the publication text: #été. Add to the publication text: @marque."
            )
            # A spreadsheet takes a cell that starts with @ for a formula.
            text = texts[row["file"]]
            assert row["publication_text"] == ("'" + text if text.startswith("@") else text)
    assert (await api.get(data["url"] + "0")).status_code == 403
    async with pool.acquire() as conn:
        await conn.execute(
            "update library_exports set expires_at=now()-interval '1 second' where id=$1", eid
        )
    assert (await api.get("/library/exports/" + eid, headers=h)).json()["status"] == "expired"
    assert await exports.cleanup_exports(pool) == 1
    assert not list(tmp_path.rglob("*.zip"))


@pytest.mark.parametrize("role", ["owner", "admin", "editor", "viewer", "foreign"])
async def test_export_roles_and_isolation(api, accounts, library_data, role):
    r = await api.post(
        "/library/exports",
        headers=headers(accounts, role),
        json={"clip_ids": [str(library_data["clips"][0])]},
    )
    assert r.status_code == (404 if role == "foreign" else 403 if role == "viewer" else 202)
    if r.status_code == 202:
        assert (
            await api.get(
                "/library/exports/" + r.json()["id"], headers=headers(accounts, "foreign")
            )
        ).status_code == 404
    assert (
        await api.post(
            "/library/exports",
            headers=headers(accounts),
            json={"clip_ids": [str(library_data["foreign_clip"])]},
        )
    ).status_code == 404


async def test_size_failure_missing_and_missing_srt(
    api, accounts, library_data, pool, tmp_path, monkeypatch
):
    h = headers(accounts)
    ids = {"clip_ids": [str(library_data["clips"][0])]}
    r = await api.post("/library/exports", headers=h, json=ids)
    await exports.process_next_export(pool)
    assert (await api.get("/library/exports/" + r.json()["id"], headers=h)).json()[
        "error_code"
    ] == "media_missing"
    await seed_files(pool, library_data, tmp_path)
    monkeypatch.setattr(
        exports,
        "get_agency_settings",
        lambda: AgencySettings(_env_file=None, export_max_bytes=1024),
    )
    async with pool.acquire() as conn:
        key = await conn.fetchval("select r2_key from clips where id=$1", library_data["clips"][0])
    (tmp_path / key).write_bytes(b"x" * 2048)
    r = await api.post("/library/exports", headers=h, json=ids)
    await exports.process_next_export(pool)
    assert (await api.get("/library/exports/" + r.json()["id"], headers=h)).json()[
        "error_code"
    ] == "export_too_large"
    (tmp_path / key).write_bytes(b"video")
    (tmp_path / key).with_suffix(".manifest.json").unlink()
    r = await api.post("/library/exports", headers=h, json=ids)
    await exports.process_next_export(pool)
    data = (await api.get("/library/exports/" + r.json()["id"], headers=h)).json()
    assert data["status"] == "ready"
    with ZipFile(io.BytesIO((await api.get(data["url"])).content)) as zipped:
        assert not any(n.endswith(".srt") for n in zipped.namelist())
        assert "stored_timed_words_unavailable" in zipped.read("clips.csv").decode()


async def test_worker_lifespan_processes_queue(
    api, accounts, library_data, pool, tmp_path, monkeypatch
):
    await seed_files(pool, library_data, tmp_path)
    monkeypatch.setattr(
        exports,
        "get_agency_settings",
        lambda: AgencySettings(_env_file=None, export_poll_seconds=0.01),
    )
    r = await api.post(
        "/library/exports",
        headers=headers(accounts),
        json={"clip_ids": [str(library_data["clips"][0])]},
    )
    from app import main

    async def initialized():
        return pool

    async def closed():
        return None

    monkeypatch.setattr(main, "init_pool", initialized)
    monkeypatch.setattr(main, "close_pool", closed)
    monkeypatch.setattr(main, "_configure_logging", lambda _: None)
    app = api._transport.app
    async with app.router.lifespan_context(app):
        for _ in range(100):
            result = (
                await api.get("/library/exports/" + r.json()["id"], headers=headers(accounts))
            ).json()
            if result["status"] == "ready":
                break
            await asyncio.sleep(0.01)
        assert result["status"] == "ready"


async def test_caption_and_storage_error_boundaries(tmp_path, api):
    assert ascii_name('Été / "test"') == "Ete_test"
    assert caption_srt({}) == (None, "stored_timed_words_unavailable")
    assert (
        caption_srt(
            {
                "captions": {
                    "cues": [{"timeline_in_ms": 10, "timeline_out_ms": 1, "words": [{"text": "a"}]}]
                }
            }
        )[1]
        == "invalid_stored_caption_timing"
    )
    source = tmp_path / "source"
    source.write_bytes(b"hello")
    storage.upload_file(str(source), "exports/test.zip", "application/zip")
    target = tmp_path / "copy"
    assert storage.download_file("exports/test.zip", str(target), 5) == 5
    assert target.read_bytes() == b"hello"
    with pytest.raises(ValueError):
        storage.download_file("exports/test.zip", str(target), 4)
    for key in ("../outside", "/absolute"):
        with pytest.raises(ValueError):
            storage.upload_file(str(source), key)
    storage.delete_file("exports/test.zip")
    storage.delete_file("exports/test.zip")


async def test_two_export_consumers_and_lease_recovery(api, accounts, library_data, pool, tmp_path):
    await seed_files(pool, library_data, tmp_path)
    h = headers(accounts)
    created = (
        await api.post(
            "/library/exports", headers=h, json={"clip_ids": [str(library_data["clips"][0])]}
        )
    ).json()
    results = await asyncio.gather(
        exports.process_next_export(pool), exports.process_next_export(pool)
    )
    assert sorted(results) == [False, True]
    async with pool.acquire() as conn:
        old_key = await conn.fetchval(
            "select storage_key from library_exports where id=$1", created["id"]
        )
        await conn.execute(
            """
            update library_exports set status='processing',started_at=now()-interval '2 hours'
            where id=$1
            """,
            created["id"],
        )
    assert await exports.process_next_export(pool)
    assert not (tmp_path / old_key).exists()
    assert (await api.get("/library/exports/" + created["id"], headers=h)).json()[
        "status"
    ] == "ready"


async def test_srt_boundary_evidence_and_filename_fallbacks():
    assert ascii_name("...") == "untitled"
    for value in ([], {"captions": []}, {"captions": {"cues": [None]}}):
        assert caption_srt(value)[1] == "invalid_stored_caption_document"
    result = caption_srt(
        {
            "captions": {
                "cues": [
                    {"timeline_in_ms": 0, "timeline_out_ms": 1500, "words": [{"text": "First"}]},
                    {
                        "timeline_in_ms": 1000,
                        "timeline_out_ms": 2000,
                        "words": [{"text": "Second"}],
                    },
                ]
            }
        }
    )
    assert "00:00:00,000 --> 00:00:01,000" in result[0]
    assert result[1] == "available"
