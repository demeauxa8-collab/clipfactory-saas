"""Whose fault a stopped video is, read from the error and everything that caused it."""

from __future__ import annotations

from collections.abc import Iterator

import asyncpg
import httpx
from boto3.exceptions import S3UploadFailedError
from botocore.exceptions import BotoCoreError

from ..providers import ProviderError

# No credit left on our account, or a revoked key: no later call can pass either.
_ACCOUNT_REFUSED = frozenset({401, 402})
_BUSY = frozenset({408, 409, 429})

# What stops a download on our side: a platform that turns our machine away, a full
# disk, a broken tool, a damaged file. The other categories come from the video itself
# (private, removed, live...).
_SOURCE_BLOCKED = frozenset({
    "bot_check", "rate_limited", "http_403", "format_unavailable", "disk_full",
    "incomplete", "no_output", "tool_unavailable", "timeout",
})


def _causes(exc: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    cause: BaseException | None = exc
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        yield cause
        cause = cause.__cause__


def account_refused(exc: BaseException) -> bool:
    """The model provider refuses our account, not this request."""
    return any(getattr(cause, "status_code", None) in _ACCOUNT_REFUSED for cause in _causes(exc))


def provider_unavailable(exc: BaseException) -> bool:
    """The model provider did not serve us: refused account, overload, outage, silence.

    An answer we cannot use (truncated, not JSON) or a request it rejects (400) is
    not an outage.
    """
    for cause in _causes(exc):
        status = getattr(cause, "status_code", None)
        if isinstance(status, int):
            return status in _ACCOUNT_REFUSED or status in _BUSY or status >= 500
        if isinstance(cause, httpx.TransportError):
            return True
        if isinstance(cause, ProviderError) and cause.kind in {"http", "timeout"}:
            return True
    return False


def _download_category(exc: BaseException) -> str | None:
    return next((c.category for c in _causes(exc) if hasattr(c, "category")), None)


def network_down(exc: BaseException) -> bool:
    """Our own internet connection gave way during the download."""
    return _download_category(exc) == "network"


def source_blocked(exc: BaseException) -> bool:
    """The video is there and we failed to fetch it."""
    return _download_category(exc) in _SOURCE_BLOCKED


def download_timed_out(exc: BaseException) -> bool:
    return _download_category(exc) == "timeout"


def connection_lost(exc: BaseException) -> bool:
    """The database (or a socket next to it) dropped us in the middle of a video."""
    return any(
        isinstance(
            cause,
            (asyncpg.PostgresConnectionError, asyncpg.InterfaceError,
             asyncpg.OperatorInterventionError, ConnectionError),
        )
        for cause in _causes(exc)
    )


def storage_down(exc: BaseException) -> bool:
    """Our storage did not take a file, after all the tries of its own library. The clip is made:
    the next attempt finds every answer in the memory of the job, and renders it again."""
    return any(isinstance(cause, (BotoCoreError, S3UploadFailedError)) for cause in _causes(exc))
