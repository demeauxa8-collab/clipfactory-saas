"""Nobody keeps the other customers waiting with a request that no page of ours would send."""

import asyncio
import json

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.request_size import MOST_BYTES, RequestSize

ROUTES = ("/json", "/raw")
PIECE = 100_000


class Said(BaseModel):
    words: str


@pytest.fixture
def app():
    app = FastAPI()
    app.add_middleware(RequestSize)

    @app.post("/json")
    def as_a_form(said: Said):
        return {"length": len(said.words)}

    @app.post("/raw")
    async def as_stripe_is_read(request: Request):
        return {"length": len(await request.body())}

    return app


def body_of(size):
    """A body of the /json route that weighs this much."""
    around = len(json.dumps({"words": ""}))
    return json.dumps({"words": "a" * (size - around)}).encode()


def asked(app, path, body, **headers):
    """The answer to a body that comes in pieces, and how many of them were read."""
    pieces = [body[at : at + PIECE] for at in range(0, len(body), PIECE)]
    read, answers = 0, []

    async def receive():
        nonlocal read
        read += 1
        return {"type": "http.request", "body": pieces[read - 1], "more_body": read < len(pieces)}

    async def send(message):
        answers.append(message)

    raw = [(b"content-type", b"application/json")]
    raw += [(name.replace("_", "-").encode(), said.encode()) for name, said in headers.items()]
    asyncio.run(app({"type": "http", "method": "POST", "path": path, "query_string": b"",
                     "headers": raw}, receive, send))
    said = b"".join(answer.get("body", b"") for answer in answers[1:])
    return answers[0]["status"], json.loads(said), read


@pytest.mark.parametrize("path", ROUTES)
def test_a_body_that_says_it_is_huge_is_not_read_at_all(app, path):
    status, said, read = asked(app, path, body_of(50 * PIECE), content_length=str(50 * PIECE))
    assert (status, said["detail"]["code"], read) == (413, "request_too_large", 0)


@pytest.mark.parametrize("path", ROUTES)
@pytest.mark.parametrize("headers", [{}, {"content_length": "10"}, {"content_length": "a lot"}])
def test_a_body_that_hides_its_size_is_stopped_on_the_way(app, path, headers):
    status, said, read = asked(app, path, body_of(50 * PIECE), **headers)
    assert (status, said["detail"]["code"]) == (413, "request_too_large")
    assert read == MOST_BYTES // PIECE + 1


@pytest.mark.parametrize("path", ROUTES)
def test_the_largest_body_allowed_is_read_whole(app, path):
    client = TestClient(app, headers={"content-type": "application/json"})
    assert client.post(path, content=body_of(MOST_BYTES)).status_code == 200
    assert client.post(path, content=body_of(MOST_BYTES + 1)).status_code == 413
    assert asked(app, path, body_of(MOST_BYTES))[0] == 200
    assert client.post("/raw", content=b"").json() == {"length": 0}
