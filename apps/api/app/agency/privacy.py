"""Redact capability-bearing route paths before outer request analytics runs."""

from fastapi.routing import APIRoute


class CapabilityRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def redacted(request):
            try:
                return await handler(request)
            finally:
                request.scope["path"] = self.path
                request.scope["raw_path"] = self.path.encode()

        return redacted
