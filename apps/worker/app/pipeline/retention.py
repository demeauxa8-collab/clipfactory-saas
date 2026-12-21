"""Terminal-state retention of one attempt's local files.

When an attempt ends — delivered or failed — nothing in its working directory
is needed again: delivered clips and their manifests were already copied to
storage, and a retry is a new attempt with a new token and a fresh download.
The downloaded source is by far the largest file (hundreds of MB at 1080p), so
it is deleted with the rest unless ``KEEP_SOURCES`` asks to move it aside.

Cleanup never raises (it runs in the runner's ``finally``), but it never fails
silently either: every path it could not remove is counted and logged.
"""

from __future__ import annotations

import errno
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import structlog

from .ffmpeg import find_source_media

log = structlog.get_logger()


@dataclass
class RetentionReport:
    removed_workdir: bool = False
    removed_job_dir: bool = False
    kept_sources: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def kept_sources_root(*, worker_tmp_dir: str, kept_sources_dir: str) -> Path:
    return Path(kept_sources_dir) if kept_sources_dir else Path(worker_tmp_dir) / "kept-sources"


def _remove_tree(path: Path, errors: list[str]) -> None:
    def record(_function, failed_path, exc) -> None:
        if isinstance(exc, tuple):  # Python 3.11 ``onerror`` passes exc_info
            exc = exc[1]
        errors.append(f"remove:{Path(failed_path).name}:{type(exc).__name__}")

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=record)
    else:  # pragma: no cover - exercised by the Python 3.11 CI job
        shutil.rmtree(path, onerror=record)


def finalize_attempt_files(
    workdir: str,
    *,
    job_id: str,
    token: str,
    keep_sources: bool,
    kept_root: Path,
) -> RetentionReport:
    """Delete ``workdir`` (and its now-empty job folder); optionally keep the source."""
    report = RetentionReport()
    work = Path(workdir)
    if keep_sources and work.is_dir():
        destination = kept_root / job_id / token
        for media in find_source_media(str(work)):
            try:
                destination.mkdir(parents=True, exist_ok=True, mode=0o700)
                target = destination / media.name
                shutil.move(str(media), str(target))
                report.kept_sources.append(str(target))
            except OSError as exc:
                report.errors.append(f"keep:{media.name}:{type(exc).__name__}")

    if work.exists():
        _remove_tree(work, report.errors)
        report.removed_workdir = not work.exists()
    # The job folder only groups attempt folders. Another attempt's folder (an
    # unresolved crash) keeps it alive; that is expected, not an error.
    try:
        work.parent.rmdir()
        report.removed_job_dir = True
    except FileNotFoundError:
        pass
    except OSError as exc:
        if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):
            report.errors.append(f"remove_job_dir:{type(exc).__name__}")

    if report.errors:
        log.warning(
            "pipeline.retention_incomplete",
            job_id=job_id,
            errors=report.errors[:20],
            error_count=len(report.errors),
        )
    else:
        log.info(
            "pipeline.retention_done",
            job_id=job_id,
            kept_sources=len(report.kept_sources),
            removed_job_dir=report.removed_job_dir,
        )
    return report
