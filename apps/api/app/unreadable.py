"""A request nobody can read: `NaN` for a number, half of an emoji, a hundred thousand lists one
inside the other. It is refused like any mistyped one: a crash would ring as an outage of ours."""

from __future__ import annotations

import json

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.responses import Response

log = structlog.get_logger()

_UNREADABLE = {"code": "unreadable_request", "message": "This request cannot be read."}


def _refusal(detail: object) -> Response:
    # In ASCII: a reason may quote the half of an emoji it refuses, and UTF-8 cannot write that.
    return Response(json.dumps({"detail": detail}), status_code=422, media_type="application/json")


def _wrong_fields(_: Request, exc: RequestValidationError) -> Response:
    """Which field and why, without what was sent: it cannot always be written back."""
    return _refusal([{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()])


def _unreadable(request: Request, exc: Exception) -> Response:
    route = getattr(request.scope.get("route"), "path", None)
    log.warning("request.unreadable", route=route, error=type(exc).__name__)
    return _refusal(_UNREADABLE)


def refuse_the_unreadable(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _wrong_fields)  # type: ignore[arg-type]
    for reason in (RecursionError, UnicodeEncodeError):
        app.add_exception_handler(reason, _unreadable)
