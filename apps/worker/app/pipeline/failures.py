"""Whose fault a stopped video is, read from the error and everything that caused it."""

from __future__ import annotations

from collections.abc import Iterator

import httpx

from ..providers import ProviderError

# No credit left on our account, or a revoked key: no later call can pass either.
_ACCOUNT_REFUSED = frozenset({401, 402})
_BUSY = frozenset({408, 409, 429})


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
