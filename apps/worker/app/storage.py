from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Awaitable
from functools import lru_cache
from pathlib import Path
from typing import TypeVar

import boto3
from botocore.config import Config

from .settings import get_settings

T = TypeVar("T")


async def finish_write(write: Awaitable[T]) -> T:
    """A cancelled caller must know the write has stopped before removing its files."""
    task = asyncio.ensure_future(write)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        done = asyncio.gather(task, return_exceptions=True)
        while not done.done():
            try:
                await asyncio.shield(done)
            except asyncio.CancelledError:
                continue
        raise


@lru_cache(maxsize=1)
def _s3():
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=s.r2_endpoint_url,
        aws_access_key_id=s.r2_access_key_id,
        aws_secret_access_key=s.r2_secret_access_key,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def delete_file(key: str) -> None:
    s = get_settings()
    if s.storage_backend == "local":
        (Path(s.storage_local_dir) / key).unlink(missing_ok=True)
    else:
        _s3().delete_object(Bucket=s.r2_bucket_clips, Key=key)


def kept_since(prefix: str, moment: float) -> list[str]:
    """The files under ``prefix`` that were already there at ``moment`` (seconds since 1970)."""
    s = get_settings()
    if s.storage_backend == "local":
        root = Path(s.storage_local_dir)
        return [path.relative_to(root).as_posix() for path in (root / prefix).rglob("*")
                if path.is_file() and path.stat().st_mtime < moment]
    pages = _s3().get_paginator("list_objects_v2").paginate(Bucket=s.r2_bucket_clips, Prefix=prefix)
    return [found["Key"] for page in pages for found in page.get("Contents", ())
            if found["LastModified"].timestamp() < moment]


def upload_file(local_path: str, key: str, content_type: str = "video/mp4") -> int:
    s = get_settings()
    if s.storage_backend == "local":
        # Dev/validation mode: copy into STORAGE_LOCAL_DIR instead of R2 so the
        # pipeline runs end-to-end without Cloudflare creds. Open the files from
        # that directory directly (the web download link needs R2).
        dest = os.path.join(s.storage_local_dir, key)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(local_path, dest)
        return os.path.getsize(dest)
    _s3().upload_file(local_path, s.r2_bucket_clips, key, ExtraArgs={"ContentType": content_type})
    return os.path.getsize(local_path)


def fetch(key: str) -> bytes:
    """A small object, held in memory: the still of a clip, never its film."""
    s = get_settings()
    if s.storage_backend == "local":
        with open(os.path.join(s.storage_local_dir, key), "rb") as stored:
            return stored.read()
    return _s3().get_object(Bucket=s.r2_bucket_clips, Key=key)["Body"].read()


def download_file(key: str, local_path: str) -> None:
    s = get_settings()
    if s.storage_backend == "local":
        shutil.copyfile(os.path.join(s.storage_local_dir, key), local_path)
    else:
        _s3().download_file(s.r2_bucket_clips, key, local_path)
