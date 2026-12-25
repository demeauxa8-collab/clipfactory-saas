"""Serve local media using short-lived HMAC URLs issued by the clips API."""

from __future__ import annotations

import hmac
import re
import time
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ..services.storage import media_signature
from ..settings import get_settings

router = APIRouter(tags=["media"])

# Names produced by routers.clips.download_filename; anything else is refused.
_DOWNLOAD_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,75}\.mp4")


@router.get("/media/{key:path}")
async def get_media(key: str, exp: str = "", sig: str = "", dl: str = "") -> FileResponse:
    settings = get_settings()
    if settings.storage_backend != "local":
        raise HTTPException(status_code=404)
    try:
        expiry = int(exp)
    except ValueError as exc:
        raise HTTPException(status_code=403) from exc
    expected = media_signature(settings.media_signing_secret, key, expiry, dl)
    # Bytes: compare_digest raises on text that is not ASCII, and sig is whatever was sent.
    if expiry < time.time() or not hmac.compare_digest(sig.encode(), expected.encode()):
        raise HTTPException(status_code=403)
    if dl and not _DOWNLOAD_NAME.fullmatch(dl):
        raise HTTPException(status_code=403)

    relative = PurePosixPath(key)
    if not key or relative.is_absolute() or ".." in relative.parts or "\x00" in key:
        raise HTTPException(status_code=404)
    root = Path(settings.storage_local_dir).resolve()
    path = (root / key).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(status_code=404)
    # Only a signed name (GET /clips/{id}/download) turns the file into an
    # attachment; a preview URL always plays inline.
    return FileResponse(
        path, media_type="image/jpeg" if path.suffix == ".jpg" else "video/mp4",
        filename=dl or None,
        content_disposition_type="attachment",
        headers={"Cache-Control": "private, max-age=600"},
    )
