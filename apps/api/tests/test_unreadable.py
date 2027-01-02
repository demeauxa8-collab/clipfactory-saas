"""What no page of ours sends is refused, with the field it is about: never a 500."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import CurrentUser, current_user
from app.routers import clips, events, feedback, jobs
from app.schemas import CampaignCreate
from app.unreadable import refuse_the_unreadable

CLIP = "11111111-1111-4111-8111-111111111111"
VIDEO = '"source_url":"https://youtu.be/aqz-KE-bpKQ"'


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    refuse_the_unreadable(app)
    for module in (clips, events, feedback, jobs):
        app.include_router(module.router)
    app.dependency_overrides[current_user] = lambda: CurrentUser(
        user_id="user", email=None, role="authenticated"
    )
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    ("path", "body", "field"),
    [
        ("/jobs", f'{{{VIDEO},"target_clip_count":NaN}}', "target_clip_count"),
        ("/jobs", f'{{{VIDEO},"target_clip_count":-Infinity}}', "target_clip_count"),
        ("/jobs", '{"source_url":"\\ud83d","target_clip_count":3}', "source_url"),
        ("/jobs", f'{{{VIDEO},"campaign_id":"\\ud83d","target_clip_count":3}}', "campaign_id"),
        (f"/clips/{CLIP}/feedback", '{"kind":"\\ud83d"}', "kind"),
        (f"/clips/{CLIP}/version", '{"version":NaN}', "version"),
        ("/events", '{"event":"\\ud83d"}', "event"),
        ("/jobs", f'{{{VIDEO},"campaign_id":"mine"}}', "campaign_id"),
    ],
    ids=[
        "nan", "infinity", "half-emoji", "half-emoji-id", "answer", "version", "event", "not-an-id",
    ],
)
def test_the_field_nobody_can_read_is_named(
    client: TestClient, path: str, body: str, field: str
) -> None:
    answer = client.post(path, content=body, headers={"content-type": "application/json"})
    assert answer.status_code == 422
    assert field in [error["loc"][-1] for error in answer.json()["detail"]]


def test_lists_without_end_are_refused(client: TestClient) -> None:
    lists = "[" * 100_000 + "]" * 100_000
    answer = client.post("/jobs", content=lists, headers={"content-type": "application/json"})
    assert answer.status_code in (400, 422)  # the newer Starlette refuses it by itself, with a 400


@pytest.mark.parametrize(
    "reason", [RecursionError(), UnicodeEncodeError("utf-8", "\ud83d", 0, 1, "half")]
)
def test_what_breaks_further_on_is_refused_too(reason: Exception) -> None:
    app = FastAPI()
    refuse_the_unreadable(app)

    @app.post("/")
    def read() -> None:
        raise reason

    answer = TestClient(app, raise_server_exceptions=False).post("/")
    assert (answer.status_code, answer.json()["detail"]["code"]) == (422, "unreadable_request")


def test_a_text_is_kept_without_what_the_base_refuses() -> None:
    campaign = CampaignCreate(name="Avant\x00 après\ud83d", avoid_topics=["po\x00litique"])
    assert (campaign.name, campaign.avoid_topics) == ("Avant après", ["politique"])


def test_what_was_sent_is_not_said_back(client: TestClient) -> None:
    answer = client.post("/jobs", json={"source_url": "a private sentence", "target_clip_count": 3})
    assert answer.status_code == 422
    assert "a private sentence" not in answer.text
    assert answer.json()["detail"][0]["loc"] == ["body", "source_url"]
