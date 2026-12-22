from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Depends
from pydantic import Field, model_validator

from .. import db
from ..routers import media
from ..services import storage
from .access import OrganizationAccess, active_organization, fail, require_role
from .briefs import campaign_context, evaluate_row
from .export_files import ExportSizeError, build_archive
from .schemas import Payload
from .settings import get_agency_settings
from .trial import trial_locked

log = structlog.get_logger()

SWEEP_SECONDS = 3600


class StorageFullError(OSError):
    pass


ERROR_CODES = {
    ExportSizeError: "export_too_large",
    FileNotFoundError: "media_missing",
    StorageFullError: "export_storage_full",
}


async def _export_loop(stop):
    next_sweep = 0.0
    while not stop.is_set():
        try:
            if monotonic() >= next_sweep:
                # Left by a killed process, or by an organization deleted with its exports.
                retention = get_agency_settings().export_retention_hours * 3600
                await asyncio.to_thread(storage.delete_older_than, "exports", retention + 3600)
                next_sweep = monotonic() + SWEEP_SECONDS
            await cleanup_exports(db.get_pool())
            while await process_next_export(db.get_pool()):
                await cleanup_exports(db.get_pool())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error("library.export_runner_failed", error_type=type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=get_agency_settings().export_poll_seconds)
        except TimeoutError:
            continue


@asynccontextmanager
async def export_lifespan(_app):
    get_agency_settings()
    stop = asyncio.Event()
    task = asyncio.create_task(_export_loop(stop))
    try:
        yield
    finally:
        stop.set()
        await task
        log.info("library.export_runner_stopped")


router = APIRouter(tags=["library exports"], lifespan=export_lifespan)


class ExportCreate(Payload):
    clip_ids: list[UUID] = Field(min_length=1, max_length=10000)

    @model_validator(mode="after")
    def unique_ids(self):
        if len(set(self.clip_ids)) != len(self.clip_ids):
            raise ValueError("Duplicate clip IDs")
        return self


@router.post("/library/exports", status_code=202)
async def create_export(
    payload: ExportCreate, org: OrganizationAccess = Depends(active_organization)
):
    settings = get_agency_settings()
    if len(payload.clip_ids) > settings.export_max_clips:
        fail("export_too_many_clips", "The selection exceeds the configured export limit.", 422)
    async with db.get_pool().acquire() as conn, conn.transaction():
        selection = await conn.fetchrow(
            """
            select count(*) as clips,coalesce(sum(c.bytes),0) as bytes
            from public.clips c join public.jobs j on j.id=c.job_id
            join public.campaigns p on p.id=j.campaign_id where p.org_id=$1 and
            c.id=any($2::uuid[]) and j.status='completed'
            """,
            org.org_id,
            payload.clip_ids,
        )
        if selection["clips"] != len(payload.clip_ids):
            fail("clip_not_found", "One or more clips were not found.")
        require_role(org, "editor")
        if await trial_locked(conn, payload.clip_ids):
            fail(
                "upgrade_required",
                "Downloads come with a paid plan. The preview stays free.",
                402,
            )
        if selection["bytes"] > settings.export_max_bytes:
            fail("export_too_large", "The selection exceeds the export size limit.", 422)
        await conn.execute("select pg_advisory_xact_lock(hashtext($1))", f"exports:{org.org_id}")
        pending = await conn.fetchval(
            """
            select count(*) from public.library_exports where org_id=$1 and expires_at>now()
            and status in ('queued','processing')
            """,
            org.org_id,
        )
        if pending >= settings.export_max_pending:
            fail("export_queue_full", "Wait for the exports in progress to finish.", 429)
        # Each archive can weigh gigabytes: the oldest make room for this one.
        await conn.execute(
            """
            update public.library_exports set expires_at=now() where id in (
                select id from public.library_exports where org_id=$1 and status='ready'
                and expires_at>now() order by created_at desc,id offset $2
            )
            """,
            org.org_id,
            settings.export_max_kept - 1,
        )
        row = await conn.fetchrow(
            """insert into public.library_exports(org_id,created_by,clip_ids,expires_at)
            values($1,$2,$3,$4) returning id,status,created_at,expires_at""",
            org.org_id,
            org.user_id,
            payload.clip_ids,
            datetime.now(UTC) + timedelta(hours=settings.export_retention_hours),
        )
        return dict(row)


@router.get("/library/exports/{export_id}")
async def get_export(export_id: UUID, org: OrganizationAccess = Depends(active_organization)):
    async with db.get_pool().acquire() as conn:
        row = await conn.fetchrow(
            "select * from public.library_exports where id=$1 and org_id=$2", export_id, org.org_id
        )
        if row is None:
            fail("export_not_found", "Export not found.")
        expired = row["expires_at"] <= datetime.now(UTC)
        result = {
            key: row[key]
            for key in ("id", "status", "bytes", "error_code", "created_at", "expires_at")
        }
        result["url"] = None
        result["expires_in_seconds"] = 0
        if expired:
            result["status"] = "expired"
        elif row["status"] == "ready":
            ttl = min(
                get_agency_settings().preview_ttl_seconds,
                int((row["expires_at"] - datetime.now(UTC)).total_seconds()),
            )
            if ttl > 0:
                url = storage.presigned_get_url(row["storage_key"], expires_in=ttl)
                if storage.get_settings().storage_backend == "local":
                    url = url.replace("/media/exports/", "/library/export-files/exports/", 1)
                result.update(url=url, expires_in_seconds=ttl)
        return result


@router.get("/library/export-files/{key:path}")
async def get_export_file(key: str, exp: str = "", sig: str = ""):
    if not key.startswith("exports/") or not key.endswith(".zip"):
        fail("export_not_found", "Export not found.")
    # Reuse the signed media verifier, and nothing else of that route: it serves videos.
    response = await media.get_media(key, exp, sig)
    response.headers["content-type"] = "application/zip"
    response.headers["content-disposition"] = 'attachment; filename="clips.zip"'
    return response


async def _heartbeat(pool, export_id, attempt):
    while True:
        await asyncio.sleep(get_agency_settings().export_lease_seconds / 3)
        async with pool.acquire() as conn:
            await conn.execute(
                """
                update public.library_exports set started_at=now() where id=$1 and attempt_id=$2
                and status='processing'
                """,
                export_id,
                attempt,
            )


async def process_next_export(pool) -> bool:
    settings = get_agency_settings()
    attempt = uuid4()
    async with pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            """
            select * from public.library_exports where expires_at>now() and
            (status='queued' or (status='processing' and started_at<now()-$1*interval
            '1 second'))
            order by created_at,id for update skip locked limit 1
            """,
            settings.export_lease_seconds,
        )
        if row is None:
            return False
        key = f"exports/{row['org_id']}/{row['id']}/{attempt}.zip"
        await conn.execute(
            "update public.library_exports set status='processing',attempt_id=$2,"
            "started_at=now(),storage_key=$3 where id=$1",
            row["id"],
            attempt,
            key,
        )
    heartbeat = asyncio.create_task(_heartbeat(pool, row["id"], attempt))
    uploaded = False
    try:
        if row["storage_key"]:
            await asyncio.to_thread(storage.delete_file, row["storage_key"])
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                select c.*,p.id as campaign_id,j.source_url,p.name as campaign_name,cl.name as
                client_name
                from public.clips c join public.jobs j on j.id=c.job_id join public.campaigns p
                on p.id=j.campaign_id
                left join public.clients cl on cl.id=p.client_id
                where p.org_id=$1 and c.id=any($2::uuid[]) and j.status='completed' order by
                c.created_at,c.id
                """,
                row["org_id"],
                row["clip_ids"],
            )
        async with pool.acquire() as conn:
            contexts = await campaign_context(conn, {r["campaign_id"] for r in rows}, row["org_id"])
        rows = [
            {**dict(r), "compliance": evaluate_row(r, contexts[r["campaign_id"]]).status}
            for r in rows
        ]
        if len(rows) != len(row["clip_ids"]):
            raise FileNotFoundError("A selected clip is no longer available")
        free = await asyncio.to_thread(storage.free_bytes)
        if free is not None and free < settings.export_min_free_bytes:
            raise StorageFullError("Not enough room left for an export")
        with TemporaryDirectory(prefix="cf-export-") as folder:
            archive = await asyncio.to_thread(
                build_archive,
                [dict(r) for r in rows],
                Path(folder),
                settings.export_max_bytes,
                settings.export_metadata_max_bytes,
            )
            await asyncio.to_thread(storage.upload_file, str(archive), key, "application/zip")
            uploaded = True
            size = archive.stat().st_size
        async with pool.acquire() as conn:
            result = await conn.execute(
                """
                update public.library_exports set status='ready',storage_key=$3,bytes=$4 where
                id=$1 and attempt_id=$2 and expires_at>now()
                """,
                row["id"],
                attempt,
                key,
                size,
            )
            if result != "UPDATE 1":
                await asyncio.to_thread(storage.delete_file, key)
    except asyncio.CancelledError:
        # A canceled to_thread call may still finish writing. Keep a known key for cleanup.
        async with pool.acquire() as conn:
            await conn.execute(
                "update public.library_exports set storage_key=$3 where id=$1 and attempt_id=$2",
                row["id"],
                attempt,
                key,
            )
        raise
    except Exception as exc:
        if uploaded:
            await asyncio.to_thread(storage.delete_file, key)
        code = ERROR_CODES.get(type(exc), "export_failed")
        log.error(
            "library.export_failed",
            export_id=str(row["id"]),
            error_type=type(exc).__name__,
            code=code,
        )
        async with pool.acquire() as conn:
            await conn.execute(
                """
                update public.library_exports set status='failed',error_code=$3 where id=$1 and
                attempt_id=$2
                """,
                row["id"],
                attempt,
                code,
            )
    finally:
        heartbeat.cancel()
        try:
            await heartbeat
        except asyncio.CancelledError:
            log.debug("library.export_heartbeat_stopped", export_id=str(row["id"]))
    return True


async def cleanup_exports(pool) -> int:
    cleaned = 0
    async with pool.acquire() as conn, conn.transaction():
        rows = await conn.fetch("""
            select id,storage_key from public.library_exports where expires_at<=now() and
            status<>'expired' for update skip locked limit 100
            """)
        for row in rows:
            if row["storage_key"]:
                await asyncio.to_thread(storage.delete_file, row["storage_key"])
            await conn.execute(
                "update public.library_exports set status='expired',storage_key=null where id=$1",
                row["id"],
            )
            cleaned += 1
    return cleaned
