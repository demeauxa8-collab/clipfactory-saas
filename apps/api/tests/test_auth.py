"""Who a request speaks for: nothing but Supabase may say it."""

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException

from app import auth

SHARED = "fixture-" + "not-a-secret-but-long-enough"
OURS, THEIRS = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())


@pytest.fixture(autouse=True)
def project(monkeypatch):
    """A Supabase project that signs with an ES256 key, and knows its older shared secret."""
    settings = SimpleNamespace(supabase_jwt_secret=SHARED)
    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    monkeypatch.setattr(auth, "_jwk_client", lambda: SimpleNamespace(
        get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=OURS.public_key())
    ))
    return settings


def token(key, algorithm: str, **claims) -> str:
    claims = {"sub": "someone", "email": "someone@example.com", "aud": "authenticated",
              "exp": int(time.time()) + 60, **claims}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm)


@pytest.mark.parametrize(("key", "algorithm"), [(OURS, "ES256"), (SHARED, "HS256")])
def test_a_token_signed_by_the_project_names_its_user(key, algorithm):
    user = auth.verify_supabase_jwt(token(key, algorithm))
    assert (user.user_id, user.email) == ("someone", "someone@example.com")


@pytest.mark.parametrize(("key", "algorithm"), [(OURS, "ES256"), (SHARED, "HS256")])
@pytest.mark.parametrize("claims", [
    {"exp": 1}, {"aud": "anon"}, {"aud": None}, {"sub": None}, {"sub": ""},
])
def test_a_token_that_is_over_or_meant_for_something_else_is_refused(key, algorithm, claims):
    refused(token(key, algorithm, **claims))


def test_a_token_signed_by_anybody_else_is_refused():
    refused(token(THEIRS, "ES256"))
    refused(token("another-secret-that-is-long-enough", "HS256"))
    refused(token(None, "none"))
    refused("not.a.token")
    # The public key is public: it must never serve as a shared secret.
    public = OURS.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    refused(token(public, "HS256"))


@pytest.mark.parametrize("secret", ["", "TODO", "too short"])
def test_a_project_without_a_shared_secret_takes_no_token_signed_with_one(project, secret):
    project.supabase_jwt_secret = secret
    refused(token(secret, "HS256"))
    assert auth.verify_supabase_jwt(token(OURS, "ES256")).user_id == "someone"


def refused(signed: str) -> None:
    with pytest.raises(HTTPException) as refusal:
        auth.verify_supabase_jwt(signed)
    assert refusal.value.status_code == 401
