"""Preview versus download: inline playback for everyone, named files for paid plans."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.routers import clips, media
from app.services import storage


@pytest.fixture
def local_media(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = SimpleNamespace(
        storage_backend="local", storage_local_dir=str(tmp_path),
        media_signing_secret="x" * 32, api_base_url="http://testserver", media_base_url="",
    )
    monkeypatch.setattr(media, "get_settings", lambda: settings)
    monkeypatch.setattr(storage, "get_settings", lambda: settings)
    (tmp_path / "clips").mkdir()
    (tmp_path / "clips" / "0.mp4").write_bytes(b"rendered clip")
    (tmp_path / "clips" / "0.preview.mp4").write_bytes(b"marked preview")
    (tmp_path / "clips" / "0.jpg").write_bytes(b"its still")
    app = FastAPI()
    app.include_router(media.router)
    return TestClient(app)


def owned_row(**overrides):
    return {
        "r2_key": "clips/0.mp4", "preview_r2_key": "clips/0.preview.mp4",
        "idx": 0, "title": "Le jour où tout a basculé",
        "campaign_name": "Podcast Été 2027", "trial_locked": False, **overrides,
    }


@pytest.fixture
def clip_row(monkeypatch: pytest.MonkeyPatch):
    """Serve one owned clip row and record analytics calls."""
    state = {"row": owned_row(), "tracked": []}

    class Connection:
        async def fetchrow(self, sql, clip_id, user_id, version):
            assert "c.user_id = $2" in sql
            assert "trial_entitlements" in sql
            return state["row"]

    class Acquired:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *_):
            return False

    monkeypatch.setattr(clips, "get_pool", lambda: SimpleNamespace(acquire=Acquired))
    monkeypatch.setattr(
        clips.analytics, "track_with_pool",
        lambda _pool, **kwargs: state["tracked"].append(kwargs["event_name"]),
    )
    monkeypatch.setattr(clips.analytics, "fire_and_forget", lambda _call: None)
    return state


USER = SimpleNamespace(user_id="user-1")


@pytest.mark.parametrize(
    ("campaign", "idx", "title", "expected"),
    [
        ("Podcast Été 2027", 0, "Le jour où tout a basculé",
         "clipsfactory-podcast-ete-2027-01-le-jour-ou-tout-a-bascule.mp4"),
        (None, 2, None, "clipsfactory-03.mp4"),
        ("🎙️", 9, "Пример", "clipsfactory-10.mp4"),
        ("Agence", 1, "L'été — 100 % « vrai » !", "clipsfactory-agence-02-l-ete-100-vrai.mp4"),
    ],
)
def test_download_filename(campaign, idx, title, expected):
    assert clips.download_filename(campaign, idx, title) == expected


def test_download_filename_stays_within_eighty_ascii_characters():
    name = clips.download_filename("C" * 200, 0, "Titre très long " * 20)
    assert len(name) <= 80 and name.isascii() and name.endswith(".mp4")
    assert name.startswith("clipsfactory-" + "c" * 24 + "-01-")
    assert "--" not in name and not name.removesuffix(".mp4").endswith("-")


@pytest.mark.asyncio
async def test_preview_plays_inline_and_is_not_a_download(local_media, clip_row):
    # A trial account watches its marked copy, a paying one the clip itself.
    for locked, content in ((False, b"rendered clip"), (True, b"marked preview")):
        clip_row["row"] = owned_row(trial_locked=locked)
        preview = await clips.preview_clip("clip-1", USER)
        assert "dl=" not in preview.url
        response = local_media.get(preview.url)
        assert response.status_code == 200
        assert response.content == content
        assert "content-disposition" not in response.headers
        # The still stands there while the film loads, on every plan.
        assert local_media.get(preview.poster_url).content == b"its still"
    assert clip_row["tracked"] == []


@pytest.mark.asyncio
async def test_a_trial_link_never_leads_to_the_original(local_media, clip_row):
    clip_row["row"] = owned_row(trial_locked=True)
    preview = await clips.preview_clip("clip-1", USER)
    assert local_media.get(preview.url.replace("0.preview.mp4", "0.mp4")).status_code == 403
    # Made on a plan whose payment went back: no copy to watch, and still not the original.
    clip_row["row"] = owned_row(trial_locked=True, preview_r2_key=None)
    with pytest.raises(HTTPException) as refused:
        await clips.preview_clip("clip-1", USER)
    assert refused.value.status_code == 402
    assert refused.value.detail["code"] == "upgrade_required"


@pytest.mark.asyncio
async def test_trial_download_requires_a_plan(local_media, clip_row):
    clip_row["row"] = owned_row(trial_locked=True)
    with pytest.raises(HTTPException) as refused:
        await clips.download_clip("clip-1", USER)
    assert refused.value.status_code == 402
    assert refused.value.detail["code"] == "upgrade_required"
    assert clip_row["tracked"] == []


@pytest.mark.asyncio
async def test_paid_download_is_a_named_attachment(local_media, clip_row):
    download = await clips.download_clip("clip-1", USER)
    response = local_media.get(download.url)
    assert response.status_code == 200
    assert response.headers["content-disposition"] == (
        'attachment; filename="clipsfactory-podcast-ete-2027-01-le-jour-ou-tout-a-bascule.mp4"'
    )
    assert clip_row["tracked"] == ["clip_download"]


@pytest.mark.asyncio
async def test_download_name_is_signed(local_media, clip_row):
    url = (await clips.download_clip("clip-1", USER)).url
    swapped = url.replace("dl=clipsfactory-", "dl=renamed-")
    assert local_media.get(swapped).status_code == 403
    # An inline signature cannot be turned into a named download either.
    inline = storage.presigned_get_url("clips/0.mp4")
    assert local_media.get(inline + "&dl=clipsfactory-01.mp4").status_code == 403


def test_unexpected_download_names_are_refused_even_if_signed(local_media):
    url = storage.presigned_get_url("clips/0.mp4", download_filename="../evil.mp4")
    query = {key: value[0] for key, value in parse_qs(urlparse(url).query).items()}
    assert local_media.get("/media/clips/0.mp4", params=query).status_code == 403


def test_a_signature_that_is_not_ascii_is_refused_like_any_wrong_one(local_media):
    query = {"exp": "9999999999", "sig": "é"}
    assert local_media.get("/media/clips/0.mp4", params=query).status_code == 403


@pytest.mark.asyncio
async def test_r2_download_asks_for_an_attachment_and_preview_does_not(monkeypatch, clip_row):
    calls = []

    class FakeS3:
        def generate_presigned_url(self, _operation, Params, ExpiresIn):
            calls.append(Params)
            return "https://r2.example/0.mp4"

    monkeypatch.setattr(storage, "_s3_client", lambda: FakeS3())
    monkeypatch.setattr(storage, "get_settings", lambda: SimpleNamespace(
        storage_backend="r2", r2_bucket_clips="clips",
    ))
    await clips.preview_clip("clip-1", USER)
    assert not any("ResponseContentDisposition" in asked for asked in calls)
    await clips.download_clip("clip-1", USER)
    assert calls[-1]["ResponseContentDisposition"] == (
        'attachment; filename="clipsfactory-podcast-ete-2027-01-le-jour-ou-tout-a-bascule.mp4"'
    )


def test_a_malformed_clip_id_is_refused_before_the_database(monkeypatch: pytest.MonkeyPatch):
    """Review F22: a 422, not a 500 from Postgres casting the id to uuid."""
    app = FastAPI()
    app.include_router(clips.router)
    app.dependency_overrides[clips.current_user] = lambda: USER

    def no_database():
        raise AssertionError("a malformed id must not reach the database")

    monkeypatch.setattr(clips, "get_pool", no_database)
    client = TestClient(app)
    for path in ("/clips/not-a-uuid/preview", "/clips/1%27%20or%201=1/download"):
        response = client.get(path)
        assert response.status_code == 422, path


def test_a_poster_is_served_as_an_image(local_media, tmp_path):
    (tmp_path / "clips" / "0.jpg").write_bytes(b"still")
    response = local_media.get(storage.presigned_get_url("clips/0.jpg"))
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"


class FakeHead:
    def __init__(self, status: int | None):
        self.status = status

    def head_object(self, **_):
        if self.status:
            raise ClientError({"ResponseMetadata": {"HTTPStatusCode": self.status}}, "HeadObject")


def poster_rows(monkeypatch, status: int | None):
    class Connection:
        async def fetch(self, sql, ids, user_id):
            assert "user_id = $2" in sql and user_id == "user-1"
            return [
                {"id": clip_id, "r2_key": "clips/0.mp4", "other_key": "clips/0b.mp4"}
                for clip_id in ids
            ]

    class Acquired:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *_):
            return False

    monkeypatch.setattr(clips, "get_pool", lambda: SimpleNamespace(acquire=Acquired))
    monkeypatch.setattr(storage, "_s3_client", lambda: FakeHead(status))
    monkeypatch.setattr(storage, "get_settings", lambda: SimpleNamespace(
        storage_backend="r2", r2_bucket_clips="clips"))
    monkeypatch.setattr(clips, "presigned_get_url", lambda key, expires_in: f"signed:{key}")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "stills"),
    [
        (None, ("signed:clips/0.jpg", "signed:clips/0b.jpg")),
        (404, (None, None)),
        (403, (None, None)),
        (500, (None, None)),
    ],
)
async def test_a_missing_poster_or_a_storage_outage_gives_null(monkeypatch, status, stills):
    poster_rows(monkeypatch, status)
    answer = await clips.clip_posters([uuid4()], USER)
    assert [(poster.poster_url, poster.other_url) for poster in answer.posters] == [stills]
