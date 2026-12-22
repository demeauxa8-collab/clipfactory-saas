"""Keep review and invitation tokens out of request analytics and access logs."""

import re

# Anyone holding one of these links can use it, so its token is a password.
_CAPABILITY_PATH = re.compile(r"^(/+(?:public/review|invites)/+)[^/]+")


class CapabilityPathMiddleware:
    """Replace the token in the request path as soon as the response starts.

    It wraps the router, not the routes: a HEAD request, a trailing slash or a wrong
    method never reaches a route. The scope is shared with the request analytics and
    with uvicorn's access log, and both read it after the response has started.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not _CAPABILITY_PATH.match(scope["path"]):
            await self.app(scope, receive, send)
            return

        def redact():
            path = _CAPABILITY_PATH.sub(r"\g<1>{token}", scope["path"])
            scope["path"], scope["raw_path"] = path, path.encode()

        async def respond(message):
            if message["type"] == "http.response.start":
                redact()
            await send(message)

        try:
            await self.app(scope, receive, respond)
        finally:
            redact()
