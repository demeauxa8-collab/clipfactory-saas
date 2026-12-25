"""The doctor's pure helpers (ops/macos/doctor_checks.py), without its side effects."""

import importlib.util
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "doctor_checks", ROOT / "ops/macos/doctor_checks.py"
)
checks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checks)


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("https://www.clipsfactory.app", "https://www.clipsfactory.app"),
        ("https://www.clipsfactory.app/", "https://www.clipsfactory.app"),
        ("https://www.clipsfactory.app/fr/app?x=1", "https://www.clipsfactory.app"),
        ("http://localhost:3000", "http://localhost:3000"),
    ],
)
def test_cors_origin_comes_from_the_configured_web_url(url, origin):
    assert checks.web_origin(url) == origin


@pytest.mark.parametrize("url", ["", "www.clipsfactory.app", "ftp://x"])
def test_unusable_web_url_is_a_check_failure(url):
    with pytest.raises(checks.CheckError):
        checks.web_origin(url)


def test_yt_dlp_release_date_reads_stable_and_nightly_versions():
    assert checks.yt_dlp_release_date("2026.12.12") == date(2026, 12, 12)
    assert checks.yt_dlp_release_date("2026.12.18.232715") == date(2026, 12, 18)
    with pytest.raises(checks.CheckError):
        checks.yt_dlp_release_date("unknown")


def test_yt_dlp_older_than_thirty_days_warns():
    fresh = checks.yt_dlp_freshness("2026.12.12", today=date(2026, 12, 21), pinned="2026.12.12")
    assert fresh == "2026.12.12 (9 days old)"
    stale = checks.yt_dlp_freshness("2026.08.19", today=date(2026, 12, 21), pinned="2026.12.12")
    assert "WARN" in stale and "older than 30 days" in stale and "pins 2026.12.12" in stale
    boundary = checks.yt_dlp_freshness("2026.11.21", today=date(2026, 12, 21), pinned=None)
    assert "WARN" not in boundary


def test_pinned_version_is_read_from_the_worker_lock():
    pinned = checks.pinned_yt_dlp_version(ROOT / "apps/worker/requirements.lock")
    assert pinned == "2026.12.12"
    pyproject = (ROOT / "apps/worker/pyproject.toml").read_text()
    assert f'"yt-dlp=={pinned}"' in pyproject


def test_a_missing_or_broken_native_tool_warns_and_never_fails(tmp_path):
    tool = tmp_path / "facemap"
    assert "WARN: not built" in checks.native_tool_state(tool, lambda *args: "ready\n", "no faces")
    tool.write_text("")
    assert checks.native_tool_state(tool, lambda *args: "ready\n", "no faces") == "ready"

    def broken(*args):
        raise checks.CheckError("command failed")

    assert "WARN" in checks.native_tool_state(tool, broken, "no faces")
