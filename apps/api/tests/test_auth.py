"""Who a request speaks for: nothing but Supabase may say it."""

import asyncio
import base64
import hashlib
import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from jwt.algorithms import ECAlgorithm

from app import auth
from app.settings import Settings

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
    claims = {k: v for k, v in claims.items() if v is not None}
    if algorithm == "HS256":
        return forged(key if isinstance(key, bytes) else key.encode(), claims)
    return jwt.encode(claims, key, algorithm)


def forged(secret: bytes, claims: dict) -> str:
    """Signed by hand, as a forger does: the library may refuse to sign with a poor secret."""
    def part(raw: bytes) -> bytes:
        return base64.urlsafe_b64encode(raw).rstrip(b"=")

    said = part(b'{"alg":"HS256","typ":"JWT"}') + b"." + part(json.dumps(claims).encode())
    seal = hmac.new(secret, said, hashlib.sha256).digest()
    return (said + b"." + part(seal)).decode()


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


@pytest.mark.asyncio
async def test_the_others_are_answered_while_supabase_gives_its_keys(monkeypatch):
    def slowly(_token):
        time.sleep(0.3)
        return SimpleNamespace(key=OURS.public_key())

    monkeypatch.setattr(
        auth, "_jwk_client", lambda: SimpleNamespace(get_signing_key_from_jwt=slowly)
    )
    request = SimpleNamespace(
        headers={"authorization": f"Bearer {token(OURS, 'ES256')}"}, state=SimpleNamespace()
    )
    asked = asyncio.create_task(auth.current_user(request))
    await asyncio.sleep(0.05)
    assert not asked.done()
    assert (await asked).user_id == request.state.user_id == "someone"


def test_a_shared_secret_cut_short_stops_the_api_and_says_what_to_do():
    """Half of it pasted: better a service that says so than one that signs nobody in."""
    others = dict.fromkeys((
        "database_url", "supabase_url", "stripe_secret_key",
        "stripe_webhook_secret", "stripe_starter_price_id", "r2_account_id", "r2_access_key_id",
        "r2_secret_access_key", "r2_endpoint_url",
    ), "filled")
    with pytest.raises(ValueError, match=r"13 characters.*copy it whole.*leave it") as stopped:
        Settings(_env_file=None, supabase_jwt_secret="half-a-secret", **others)
    assert "half-a-secret" not in str(stopped.value)  # it goes to a log
    for secret in ("", SHARED):
        assert Settings(_env_file=None, supabase_jwt_secret=secret, **others)


def refused(signed: str) -> None:
    with pytest.raises(HTTPException) as refusal:
        auth.verify_supabase_jwt(signed)
    assert refusal.value.status_code == 401


@pytest.fixture
def supabase(monkeypatch):
    """Where the keys of the project are given: how often it is asked, and what it answers."""
    keys = {"keys": [{**json.loads(ECAlgorithm.to_jwk(OURS.public_key())), "kid": "ours"}]}
    seen = SimpleNamespace(asked=0, answer=json.dumps(keys), clock=1000.0)

    class Keys(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.asked += 1
            self.send_response(200 if seen.answer else 429)
            self.end_headers()
            self.wfile.write((seen.answer or "").encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Keys)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}).start()
    client = auth.ProjectKeys(f"http://127.0.0.1:{server.server_port}/keys", timeout=5)
    monkeypatch.setattr(auth, "_jwk_client", lambda: client)
    monkeypatch.setattr(time, "monotonic", lambda: seen.clock)
    yield seen
    monkeypatch.undo()
    server.shutdown()
    server.server_close()


def named(kid, key=OURS):
    said = {"sub": "someone", "aud": "authenticated", "exp": int(time.time()) + 60}
    return jwt.encode(said, key, "ES256", headers={"kid": kid})


def test_tokens_that_name_no_key_of_ours_do_not_make_us_ask_each_time(supabase):
    assert auth.verify_supabase_jwt(named("ours")).user_id == "someone"
    for n in range(50):
        with pytest.raises(HTTPException):
            auth.verify_supabase_jwt(named(f"made up {n}", THEIRS))
    assert supabase.asked == 1
    supabase.clock += 61  # a new key of the project is found within the minute
    supabase.answer = supabase.answer.replace('"ours"', '"new"')
    assert auth.verify_supabase_jwt(named("new")).user_id == "someone"
    assert supabase.asked == 2


@pytest.mark.parametrize("answer", [None, "{}", "[]", "<html>"])
def test_when_supabase_does_not_answer_a_good_token_is_still_good(supabase, answer):
    auth.verify_supabase_jwt(named("ours"))
    supabase.answer, supabase.clock = answer, supabase.clock + 400
    with pytest.raises(HTTPException):
        auth.verify_supabase_jwt(named("made up", THEIRS))
    assert auth.verify_supabase_jwt(named("ours")).user_id == "someone"
    assert supabase.asked == 2


def test_without_any_key_we_ask_again_soon(supabase):
    good, supabase.answer = supabase.answer, None
    for _ in range(3):
        with pytest.raises(HTTPException):
            auth.verify_supabase_jwt(named("ours"))
    assert supabase.asked == 1
    supabase.answer, supabase.clock = good, supabase.clock + 2
    assert auth.verify_supabase_jwt(named("ours")).user_id == "someone"
