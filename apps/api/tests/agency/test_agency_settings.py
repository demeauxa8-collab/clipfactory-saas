import pytest
from pydantic import ValidationError

from app.agency.settings import AgencySettings, get_agency_settings


def test_settings_environment_namespace_and_bounds(monkeypatch):
    monkeypatch.setenv("AGENCY_EXPORT_MAX_BYTES", "1024")
    get_agency_settings.cache_clear()
    assert get_agency_settings().export_max_bytes == 1024
    get_agency_settings.cache_clear()
    with pytest.raises(ValidationError):
        AgencySettings(_env_file=None, export_retention_hours=25)
    with pytest.raises(ValidationError):
        AgencySettings(_env_file=None, review_days=14, review_max_days=7)
