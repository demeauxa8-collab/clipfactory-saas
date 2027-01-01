from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .db import close_pool, get_pool, init_pool
from .log_sanitize import scrub_email_values, short_address
from .rate_limit import limiter
from .request_size import RequestSize
from .routers import (
    admin,
    auth,
    billing,
    campaigns,
    clips,
    credits,
    events,
    feedback,
    health,
    jobs,
    me,
    media,
    prospects,
    public,
    reports,
    series,
)
from .services import analytics
from .settings import get_settings
from .unreadable import refuse_the_unreadable

_uses = analytics.Seen(seconds=3600)  # who, how, which route, which answer


def _configure_logging(level: str) -> None:
    logging.basicConfig(level=level.upper())
    logging.getLogger("uvicorn.access").addFilter(short_address)
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            scrub_email_values,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, level.upper())),
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    _configure_logging(settings.log_level)
    await init_pool()
    yield
    await close_pool()


def _assert_safe_cors(allowed: list[str], env: str) -> None:
    if env == "prod" and ("*" in allowed or not allowed):
        raise RuntimeError(
            "Refusing to start: CORS_ALLOW_ORIGINS must be an explicit whitelist in prod."
        )


def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": {"code": "rate_limit_exceeded", "message": str(exc.detail)}},
    )


def _record_api_request(request: Request, status_code: int) -> None:
    """Schedule an analytics event for what a customer uses: once an hour, by the name of the
    route. A page asks again every few seconds and says nothing new; nobody's address is written,
    it is as long as whoever asks wants it to be. Best-effort, non-blocking."""
    user_id = getattr(request.state, "user_id", None)
    route = getattr(request.scope.get("route"), "path", None)
    if not user_id or not route or route == "/events":
        return
    if _uses.again((user_id, request.method, route, status_code)) > 1:
        return
    analytics.fire_and_forget(
        analytics.track_with_pool(
            get_pool(),
            event_name="api_request",
            source="api",
            user_id=user_id,
            properties={"method": request.method, "route": route, "status": status_code},
        )
    )


def create_app() -> FastAPI:
    settings = get_settings()
    _assert_safe_cors(settings.cors_origins_list, settings.env)

    app = FastAPI(
        title="ClipFactory API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.is_dev else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.is_dev else None,
    )

    app.add_middleware(RequestSize)
    refuse_the_unreadable(app)

    # Rate limit must be wired before routers
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)  # type: ignore[arg-type]
    app.add_middleware(SlowAPIMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_origin_regex=settings.cors_allow_origin_regex or None,
        allow_credentials=True,
        allow_private_network=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["authorization", "content-type", "stripe-signature"],
    )

    app.include_router(health.router)
    app.include_router(public.router)
    app.include_router(auth.router)
    app.include_router(me.router)
    app.include_router(credits.router)
    app.include_router(campaigns.router)
    app.include_router(jobs.router)
    app.include_router(series.router)
    app.include_router(clips.router)
    app.include_router(media.router)
    app.include_router(feedback.router)
    app.include_router(reports.router)
    app.include_router(prospects.router)
    app.include_router(billing.router)
    app.include_router(events.router)
    app.include_router(admin.router)

    # Auto-track what customers use (route template + status). Runs after the route so
    # request.state.user_id (stashed by the auth dep) is available for attribution.
    @app.middleware("http")
    async def track_requests(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        try:
            _record_api_request(request, response.status_code)
        except Exception:
            pass
        return response

    return app


app = create_app()
