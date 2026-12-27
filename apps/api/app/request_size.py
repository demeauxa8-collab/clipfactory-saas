"""The size of a request. One process answers everybody: while it reads a hundred megabytes of
JSON, nobody else is answered. What no page of ours sends is refused before it is read."""

from __future__ import annotations

from fastapi import HTTPException, status
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Our own requests weigh a few kilobytes, an event of Stripe a few tens of them.
MOST_BYTES = 1_000_000
_REFUSED = {"code": "request_too_large", "message": "This request is too large."}


class RequestSize:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        announced = Headers(scope=scope).get("content-length", "")
        if announced.isdecimal() and int(announced) > MOST_BYTES:
            refused = JSONResponse(
                {"detail": _REFUSED}, status_code=status.HTTP_413_CONTENT_TOO_LARGE
            )
            return await refused(scope, receive, send)

        read = 0

        async def counted() -> Message:
            """A body that does not say its size is stopped on the way."""
            nonlocal read
            message = await receive()
            read += len(message.get("body", b""))
            if read > MOST_BYTES:
                raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=_REFUSED)
            return message

        await self.app(scope, counted, send)
