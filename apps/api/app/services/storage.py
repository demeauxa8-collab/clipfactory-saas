from __future__ import annotations

import hashlib
import hmac
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from ..settings import get_settings


@lru_cache(maxsize=1)
def _s3_client():
    settings = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=settings.r2_endpoint_url,
        aws_access_key_id=settings.r2_access_key_id,
        aws_secret_access_key=settings.r2_secret_access_key,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def media_signature(secret: str, key: str, exp: int, download_filename: str = "") -> str:
    """HMAC of a local media URL. A download name is signed too, so it cannot be swapped."""
    message = f"{key}|{exp}|{download_filename}" if download_filename else f"{key}|{exp}"
    return hmac.new(secret.encode("utf-8"), message.encode(), hashlib.sha256).hexdigest()


def presigned_get_url(key: str, expires_in: int = 600, *, download_filename: str = "") -> str:
    """Short-lived URL to a stored clip.

    Without ``download_filename`` the browser plays the file inline. With it,
    the response is an attachment saved under that name (ASCII, see
    ``routers.clips.download_filename``).
    """
    settings = get_settings()
    if settings.storage_backend == "local":
        exp = int(time.time()) + expires_in
        sig = media_signature(settings.media_signing_secret, key, exp, download_filename)
        base = (settings.media_base_url or settings.api_base_url).rstrip("/")
        query = f"exp={exp}&sig={sig}"
        if download_filename:
            query += f"&dl={quote(download_filename)}"
        return f"{base}/media/{quote(key, safe='/')}?{query}"
    client = _s3_client()
    params = {"Bucket": settings.r2_bucket_clips, "Key": key}
    if download_filename:
        params["ResponseContentDisposition"] = f'attachment; filename="{download_filename}"'
    return client.generate_presigned_url("get_object", Params=params, ExpiresIn=expires_in)


def object_exists(key: str) -> bool:
    """Whether a file is stored. Raises when the storage itself cannot answer."""
    settings = get_settings()
    if settings.storage_backend == "local":
        return (Path(settings.storage_local_dir) / key).is_file()
    try:
        _s3_client().head_object(Bucket=settings.r2_bucket_clips, Key=key)
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return False
        raise
    return True


def upload_file(local_path: str, key: str, content_type: str = "video/mp4") -> None:
    settings = get_settings()
    client = _s3_client()
    client.upload_file(
        local_path,
        settings.r2_bucket_clips,
        key,
        ExtraArgs={"ContentType": content_type},
    )
