from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.log_sanitize import scrub_private_values
from app.settings import Settings


@pytest.mark.parametrize(
    "secret",
    [
        "sk-or-v1-0123456789abcdef0123456789abcdef",
        "sk-proj-Fixture_0123456789-abcdef",
        "AIzaSyFixture0123456789_abcdefghijklmnop",
        "Bearer eyJhbGciOi.fixture.0123456789",
        "me.fixture@example.com",
    ],
)
def test_logs_never_hold_a_key_nor_an_address(secret):
    event = {"event": "stage_failed", "error": f"refused: {secret}!", "tries": [{"why": secret}]}
    scrubbed = scrub_private_values(None, "error", event)
    assert secret.split()[-1] not in str(scrubbed)
    assert scrubbed["event"] == "stage_failed" and scrubbed["error"].startswith("refused: ")


@pytest.mark.parametrize("text", ["task-list-of-the-whole-pipeline", "a bearer of bad news"])
def test_ordinary_words_stay_in_the_logs(text):
    assert scrub_private_values(None, "info", {"event": text}) == {"event": text}


def test_a_missing_setting_does_not_print_its_neighbours(monkeypatch):
    # The error stops the process at startup, so its text goes to the log.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, openrouter_api_key="private-fixture-key")
    assert "database_url" in str(error.value) and "fixture" not in str(error.value)
