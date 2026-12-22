from __future__ import annotations

import hashlib
import hmac
import time
from functools import lru_cache
from pathlib import Path, PurePosixPath
from shutil import copyfile, disk_usage
from tempfile import NamedTemporaryFile
from urllib.parse import quote

import boto3
from botocore.config import Config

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


def presigned_get_url(key: str, expires_in: int = 600) -> str:
    settings = get_settings()
    if settings.storage_backend == "local":
        exp = int(time.time()) + expires_in
        sig = hmac.new(settings.media_signing_secret.encode("utf-8"),
                       f"{key}|{exp}".encode(), hashlib.sha256).hexdigest()
        base = (settings.media_base_url or settings.api_base_url).rstrip("/")
        return f"{base}/media/{quote(key, safe='/')}?exp={exp}&sig={sig}"
    client = _s3_client()
    return client.generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.r2_bucket_clips, "Key": key},
        ExpiresIn=expires_in,
    )


def upload_file(local_path: str, key: str, content_type: str = "video/mp4") -> None:
    settings = get_settings()
    if settings.storage_backend == "local":
        target = local_file(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, prefix=".upload-", delete=False) as temporary:
            temporary_path = Path(temporary.name)
        try:
            copyfile(local_path, temporary_path)
            temporary_path.replace(target)
        finally:
            temporary_path.unlink(missing_ok=True)
        return
    client = _s3_client()
    client.upload_file(
        local_path,
        settings.r2_bucket_clips,
        key,
        ExtraArgs={"ContentType": content_type},
    )


def local_file(key: str) -> Path:
    relative = PurePosixPath(key)
    if not key or relative.is_absolute() or ".." in relative.parts or "\x00" in key:
        raise ValueError("Invalid storage key")
    root = Path(get_settings().storage_local_dir).resolve()
    target = (root / key).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Storage key escapes the configured root")
    return target


def download_file(key: str, local_path: str, max_bytes: int) -> int:
    """Copy an object within a byte budget without buffering it in memory."""
    if max_bytes < 0:
        raise ValueError("Byte budget must not be negative")
    settings = get_settings()
    if settings.storage_backend == "local":
        source = local_file(key).open("rb")
    else:
        from botocore.exceptions import ClientError

        try:
            source = _s3_client().get_object(Bucket=settings.r2_bucket_clips, Key=key)["Body"]
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "404"}:
                raise FileNotFoundError(key) from exc
            raise
    written = 0
    try:
        with open(local_path, "wb") as target:
            while chunk := source.read(min(1024 * 1024, max_bytes - written + 1)):
                written += len(chunk)
                if written > max_bytes:
                    raise ValueError("Storage object exceeds the byte budget")
                target.write(chunk)
    finally:
        source.close()
    return written


def delete_file(key: str) -> None:
    """Delete an expired object; a missing object is already cleaned up."""
    settings = get_settings()
    if settings.storage_backend == "local":
        local_file(key).unlink(missing_ok=True)
    else:
        _s3_client().delete_object(Bucket=settings.r2_bucket_clips, Key=key)


def free_bytes() -> int | None:
    """Room left on the disk that holds the clips. None when they are in the object store."""
    settings = get_settings()
    if settings.storage_backend != "local":
        return None
    return disk_usage(settings.storage_local_dir).free


def delete_older_than(prefix: str, seconds: float) -> None:
    """Remove old local files under a prefix, whatever left them there, and emptied folders."""
    if get_settings().storage_backend != "local":
        return
    limit = time.time() - seconds
    for path in sorted(local_file(prefix).rglob("*"), reverse=True):
        if path.stat().st_mtime >= limit:
            continue
        if not path.is_dir():
            path.unlink(missing_ok=True)
        elif not any(path.iterdir()):
            path.rmdir()
