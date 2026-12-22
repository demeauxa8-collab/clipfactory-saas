from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.niche_settings import NicheSettings
from app.settings import Settings


def test_a_missing_setting_does_not_print_its_neighbours(monkeypatch):
    # The error stops the process at startup, so its text goes to the log.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, stripe_secret_key="private-fixture-key")
    assert "database_url" in str(error.value) and "fixture" not in str(error.value)
    with pytest.raises(ValidationError) as error:
        NicheSettings(_env_file=None, niche_cache_days="private-fixture-key")
    assert "niche_cache_days" in str(error.value) and "fixture" not in str(error.value)
