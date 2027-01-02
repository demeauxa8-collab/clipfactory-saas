from __future__ import annotations

import asyncio
import math
import ssl
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import certifi
import jwt
from fastapi import HTTPException, Request, status
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError

from .settings import SHARED_SECRET_BYTES, get_settings

KEYS_TIMEOUT_SECONDS = 5
ASK_AGAIN_SECONDS = 60.0  # for a key we do not know, and for everybody together
NO_KEYS_SECONDS = 2.0  # while we have none at all


class ProjectKeys(PyJWKClient):
    """A token may name a key nobody has: it does not make us ask each time, and when Supabase does
    not answer, the keys we have still open the door to those who hold a good token."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._one_at_a_time = threading.Lock()
        self._known: Any = None
        self._asked = -math.inf

    def fetch_data(self) -> Any:
        with self._one_at_a_time:
            wait = ASK_AGAIN_SECONDS if self._known else NO_KEYS_SECONDS
            if time.monotonic() - self._asked >= wait:
                self._asked = time.monotonic()
                try:
                    said = super().fetch_data()
                except (PyJWKClientError, ValueError):  # away, or a page that is no list
                    said = None
                if isinstance(said, dict) and said.get("keys"):
                    self._known = said
                elif self._known and self.jwk_set_cache:
                    self.jwk_set_cache.put(self._known)
            if not self._known:
                raise PyJWKClientConnectionError("the keys of this project are not known yet")
            return self._known


@lru_cache(maxsize=1)
def _jwk_client() -> ProjectKeys:
    """JWKS client for Supabase asymmetric (ES256/RS256) access tokens.

    Uses certifi's CA bundle explicitly because the macOS system Python does not
    trust the default store, which makes urllib fail with CERTIFICATE_VERIFY_FAILED.
    """
    settings = get_settings()
    jwks_url = f"{settings.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
    ssl_context = ssl.create_default_context(cafile=certifi.where())
    return ProjectKeys(jwks_url, ssl_context=ssl_context, timeout=KEYS_TIMEOUT_SECONDS)


@dataclass(frozen=True)
class CurrentUser:
    user_id: str
    email: str | None
    role: str


def _extract_bearer(request: Request) -> str:
    auth_header = request.headers.get("authorization") or request.headers.get("Authorization")
    if not auth_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing_authorization",
        )
    parts = auth_header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid_authorization",
        )
    return parts[1]


def verify_supabase_jwt(token: str) -> CurrentUser:
    settings = get_settings()
    try:
        alg = jwt.get_unverified_header(token).get("alg", "HS256")
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_token"
        ) from exc

    try:
        if alg.upper().startswith(("ES", "RS", "PS")):
            # Supabase asymmetric signing keys (current default): verify via JWKS.
            signing_key = _jwk_client().get_signing_key_from_jwt(token).key
            payload = jwt.decode(
                token, signing_key, algorithms=[alg], audience="authenticated"
            )
        else:
            # Legacy HS256 tokens, for a project that still signs with a shared secret.
            secret = settings.supabase_jwt_secret
            if len(secret.encode()) < SHARED_SECRET_BYTES:
                raise jwt.InvalidKeyError("this project has no shared secret")
            payload = jwt.decode(token, secret, algorithms=["HS256"], audience="authenticated")
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="token_expired"
        ) from exc
    except Exception as exc:  # bad signature, JWKS lookup failure, unknown kid…
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_token"
        ) from exc

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid_token_subject",
        )

    return CurrentUser(
        user_id=user_id,
        email=payload.get("email"),
        role=payload.get("role", "authenticated"),
    )


async def current_user(request: Request) -> CurrentUser:
    token = _extract_bearer(request)
    # In a thread: the keys of the project come over the network, and would hold everybody.
    user = await asyncio.to_thread(verify_supabase_jwt, token)
    # Stash for rate limiter key_func (per-user limits instead of per-IP).
    request.state.user_id = user.user_id
    return user


async def admin_required(request: Request) -> CurrentUser:
    """Same as current_user but also requires profiles.is_admin = true."""
    from .db import get_pool

    user = await current_user(request)
    pool = get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "select is_admin from profiles where user_id = $1",
            user.user_id,
        )
    if row is None or not row["is_admin"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_required")
    return user
