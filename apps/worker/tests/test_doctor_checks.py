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


FILTERS = """Filters:
  T.. = Timeline support
 ... aap               AA->A      Apply Affine Projection algorithm to first audio stream.
 ... ass               V->V       Render ASS subtitles onto input video using the libass library.
 ... subtitles         V->V       Render text subtitles onto input video using the libass library.
"""
ENCODERS = """Encoders:
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 (codec h264)
 V....D libx264rgb           libx264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 RGB (codec h264)
 VFS..D utvideo              Ut Video
 A....D aac                  AAC (Advanced Audio Coding)
"""


def test_an_ffmpeg_that_cannot_make_a_clip_is_said_before_a_customer_sees_it():
    assert checks.ffmpeg_can(FILTERS, ENCODERS) == "libass, H.264, AAC"
    bare = "\n".join(line for line in FILTERS.splitlines() if "libass" not in line)
    with pytest.raises(checks.CheckError, match="without ass, subtitles: name ffmpeg-full"):
        checks.ffmpeg_can(bare, ENCODERS)
    with pytest.raises(checks.CheckError, match="without libx264:"):
        checks.ffmpeg_can(FILTERS, ENCODERS.replace(" libx264 ", " x264 ", 1))


def test_a_night_without_a_copy_of_the_base_is_a_failure():
    rows = {"auth.users": 14, "public.jobs": 31}
    assert checks.base_copied(20.6, rows, 9, 26) == (
        "21 h old, read to its end: 14 accounts, 31 videos, 9 kept")
    with pytest.raises(checks.CheckError, match=r"none on this Mac: run .*backup\.py install"):
        checks.base_copied(None, {}, 0, 26)
    with pytest.raises(checks.CheckError, match="the last one is 30 h old"):
        checks.base_copied(30, rows, 9, 26)


@pytest.mark.parametrize(("wanted", "parents", "said"), [
    (1, " 1\n 900\n", "1 video(s) at a time"),
    (2, " 1\n 412\n 900\n 412\n", "2 video(s) at a time"),
    (2, " 1\n 412\n 4123\n", "1 of 2 workers running"),
    (2, " 1\n", "0 of 2 workers running"),
])
def test_the_doctor_counts_the_workers_themselves(wanted, parents, said):
    service = "state = running\n\tpid = 412\n"
    if "running" in said:
        with pytest.raises(checks.CheckError, match=said):
            checks.videos_at_once(service, parents, wanted)
    else:
        assert checks.videos_at_once(service, parents, wanted) == said


@pytest.mark.parametrize(("bought", "spent", "said"), [
    (100, 70, "30.00 $ left"),
    (50, 42.5, "7.50 $ left WARN: under 30 $, the questions of two videos wait for one another"),
])
def test_the_doctor_says_when_the_balance_slows_the_videos_down(bought, spent, said):
    account = {"data": {"total_credits": bought, "total_usage": spent}}
    assert checks.balance_left(200, account) == said


def test_a_balance_our_key_may_not_read_is_no_failure():
    assert "WARN" not in (said := checks.balance_left(403, {})) and "403" in said


STRIPE = {
    "secret_key": "sk_test_" + "x" * 24,
    "webhook_secret": "whsec_" + "x" * 24,
    "starter_price": "price_" + "x" * 24,
    "portal_configuration": "bpc_" + "x" * 24,
}


def test_stripe_mode_is_read_from_the_key():
    assert checks.stripe_mode(**STRIPE) == "test"
    assert checks.stripe_mode(**{**STRIPE, "secret_key": "sk_live_" + "x" * 24}) == "live"
    assert checks.stripe_mode(**{**STRIPE, "secret_key": "rk_live_" + "x" * 24}) == "live"


@pytest.mark.parametrize("key", ["", "sk_test_xxxx", "x"])
def test_stripe_without_a_real_key_is_off(key):
    assert checks.stripe_mode(**{**STRIPE, "secret_key": key}) == "off"


@pytest.mark.parametrize(
    ("field", "value", "name"),
    [
        ("webhook_secret", "whsec_xxxx", "STRIPE_WEBHOOK_SECRET"),
        ("starter_price", "", "STRIPE_STARTER_PRICE_ID"),
        ("portal_configuration", "", "STRIPE_PORTAL_CONFIGURATION_ID"),
    ],
)
def test_a_half_filled_stripe_configuration_fails_by_name_only(field, value, name):
    with pytest.raises(checks.CheckError) as failure:
        checks.stripe_mode(**{**STRIPE, field: value})
    assert name in str(failure.value) and STRIPE["secret_key"] not in str(failure.value)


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


@pytest.mark.parametrize(
    ("answer", "detail"),
    [
        (
            {"status": "ok", "worker": "ready", "videos": "ok", "credit": "ok"},
            "worker ready, videos ok, model credit ok",
        ),
        # A video lost before the update must not make the update look failed.
        (
            {"status": "degraded", "worker": "ready", "videos": "failing", "credit": "low"},
            "WARN worker ready, videos failing, model credit low",
        ),
    ],
)
def test_service_health_reads_the_health_answer(answer, detail):
    assert checks.service_health(answer) == detail


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"status": "degraded", "worker": "silent", "videos": "ok", "credit": "unknown"},
        {"status": "degraded", "worker": "paused", "videos": "ok", "credit": "low"},
        {"status": "degraded", "worker": "ready", "videos": "unknown", "credit": "ok"},
    ],
)
def test_service_health_refuses_a_service_that_cannot_work(answer):
    with pytest.raises(checks.CheckError):
        checks.service_health(answer)


def test_a_missing_or_broken_native_tool_warns_and_never_fails(tmp_path):
    tool = tmp_path / "facemap"
    assert "WARN: not built" in checks.native_tool_state(tool, lambda *args: "ready\n", "no faces")
    tool.write_text("")
    assert checks.native_tool_state(tool, lambda *args: "ready\n", "no faces") == "ready"

    def broken(*args):
        raise checks.CheckError("command failed")

    assert "WARN" in checks.native_tool_state(tool, broken, "no faces")


def test_a_language_macos_took_away_is_named():
    both = "ok, hears de (1 of 2 models), en (1 of 2 models), fr (2 of 2 models)"
    assert checks.heard_languages(both) == both
    alone = checks.heard_languages("ok, hears en (1 of 2 models)")
    assert "WARN" in alone and "French" in alone and "English" not in alone
    deaf = checks.heard_languages("ok, hears no language")
    assert "WARN" in deaf and "French nor English" in deaf
    absent = "WARN: not built, only the editor needs it"
    assert checks.heard_languages(absent) == absent, "one reason is enough"


def test_a_native_tool_the_worker_cannot_do_without_fails(tmp_path):
    tool = tmp_path / "facemap"

    def state(answer):
        return checks.native_tool_state(tool, answer, "no worker", required=True)

    def broken(*args):
        raise checks.CheckError("command failed")

    with pytest.raises(checks.CheckError, match=r"not built.*no worker"):
        state(lambda *args: "ready\n")
    tool.write_text("")
    with pytest.raises(checks.CheckError, match="macOS does not answer it"):
        state(broken)
    assert state(lambda *args: "ready\n") == "ready"


@pytest.mark.parametrize(("seen", "said"), [
    ([], "none in 24 hours"),
    ([("/app/jobs/*", 14, 1), ("/app/clips/*", 2, 2)],
     "WARN /app/jobs/* 14 times for 1, /app/clips/* 2 times for 2: "
     "read app_error in analytics_events"),
    ([("?", 1, 0)], "WARN ? 1 times for 0: read app_error in analytics_events"),
    # An address is written by a browser: nothing else of it reaches the log.
    ([("/app\nKO Database: <b>\x1b[31m", 1, 1)],
     "WARN /appatabaseb31m 1 times for 1: read app_error in analytics_events"),
])
def test_a_page_that_broke_in_front_of_somebody_is_said(seen, said):
    assert checks.broken_pages(seen) == said
