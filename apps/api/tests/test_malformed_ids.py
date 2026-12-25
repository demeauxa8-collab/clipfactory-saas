"""A mistyped link is the visitor's mistake: the server refuses it, it does not crash."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import CurrentUser, current_user
from app.routers import clips, feedback, jobs, series


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/jobs/{}"),
        ("POST", "/jobs/{}/cancel"),
        ("GET", "/series/{}"),
        ("GET", "/clips/{}/preview"),
        ("GET", "/clips/{}/download"),
        ("POST", "/clips/{}/feedback"),
    ],
)
def test_an_id_that_is_not_one_is_refused(method: str, path: str) -> None:
    app = FastAPI()
    for module in (clips, feedback, jobs, series):
        app.include_router(module.router)
    app.dependency_overrides[current_user] = lambda: CurrentUser(
        user_id="user", email=None, role="authenticated"
    )
    body = {"json": {"kind": "good"}} if method == "POST" else {}
    answer = TestClient(app).request(method, path.format("not-an-id"), **body)
    assert answer.status_code == 422
    assert "uuid" in answer.text
