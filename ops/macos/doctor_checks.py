"""Pure helpers of the doctor, importable without its environment side effects."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

# OpenAI announced the retirement of whisper-1 for this date.
WHISPER_1_RETIREMENT = date(2027, 2, 26)
YT_DLP_MAX_AGE_DAYS = 30
# OpenRouter holds the highest price of our questions until they are paid for, and lets about a
# sixth of the balance out at once (seen on 27 December 2026). Two videos hold up to five dollars.
FULL_SPEED_DOLLARS = 30


class CheckError(RuntimeError):
    """An intentionally safe, user-facing reason with no credentials."""


def web_origin(url: str) -> str:
    """scheme://host[:port] of a configured web URL (paths and slashes dropped)."""
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise CheckError("WEB_BASE_URL is not an absolute http(s) URL")
    return f"{parts.scheme}://{parts.netloc}"


def service_health(answer: dict) -> str:
    """Can the service work now? Reads the API's /health answer.

    Videos lost or late are worth a warning, not a failed update: they may be the
    very reason for it.
    """
    worker, videos = answer.get("worker"), answer.get("videos")
    if worker != "ready" or videos in (None, "unknown"):
        raise CheckError(f"worker {worker}, videos {videos}")
    credit = answer.get("credit")
    detail = f"worker ready, videos {videos}, model credit {credit}"
    return detail if (videos, credit) == ("ok", "ok") else f"WARN {detail}"


def broken_pages(seen: list[tuple[str, int, int]]) -> str:
    """The pages that broke in front of somebody: (page, times, people), the worst first.

    A browser wrote the address: only what an address is made of goes to the log.
    """
    if not seen:
        return "none in 24 hours"
    told = [f"{re.sub(r'[^a-z0-9/*-]', '', page)[:60] or '?'} {times} times for {people}"
            for page, times, people in seen]
    return f"WARN {', '.join(told)}: read app_error in analytics_events"


def balance_left(status: int, account: dict) -> str:
    """OpenRouter's answer about our credits. It may refuse it to a key that only asks questions."""
    if status != 200:
        return f"not readable with this key ({status}), see openrouter.ai/settings/credits"
    left = account["data"]["total_credits"] - account["data"]["total_usage"]
    if left >= FULL_SPEED_DOLLARS:
        return f"{left:.2f} $ left"
    return (f"{left:.2f} $ left WARN: under {FULL_SPEED_DOLLARS} $, "
            "the questions of two videos wait for one another")


def base_copied(hours: float | None, rows: dict[str, int], kept: int, most: int) -> str:
    """The copy nightly_backup.py makes every night. The day the base is lost, it is all there is."""
    if hours is None:
        raise CheckError("none on this Mac: run ops/macos/nightly_backup.py install")
    if hours > most:
        raise CheckError(f"the last one is {hours:.0f} h old: its log says why the night made none")
    return (f"{hours:.0f} h old, read to its end: {rows.get('auth.users', 0)} accounts, "
            f"{rows.get('public.jobs', 0)} videos, {kept} kept")


def ffmpeg_can(filters: str, encoders: str) -> str:
    """Has this ffmpeg all that a clip is made with? The one of Homebrew has come without libass
    since its version 9.1: there, `ffmpeg-full` is the one that writes captions."""

    def missing(names: tuple[str, ...], listed: str) -> list[str]:
        return [name for name in names if not re.search(rf"^\s*\S+\s+{name}\s", listed, re.M)]

    gaps = missing(("ass", "subtitles"), filters)
    gaps += missing(("libx264", "utvideo", "aac"), encoders)
    if gaps:
        raise CheckError(f"ffmpeg without {', '.join(gaps)}: name ffmpeg-full in FFMPEG_BIN")
    return "libass, H.264, AAC"


def videos_at_once(service: str, parents: str, wanted: int) -> str:
    """How many videos are really made at once. Beside each other, the workers are children of
    the one process launchd knows (``launchctl print``): it runs even when they do not."""
    if wanted > 1:
        pid = re.search(r"\bpid = (\d+)", service)
        alive = parents.split().count(pid[1]) if pid else 0
        if alive < wanted:
            raise CheckError(f"{alive} of {wanted} workers running")
    return f"{wanted} video(s) at a time"


def stripe_mode(
    *, secret_key: str, webhook_secret: str, starter_price: str, portal_configuration: str
) -> str:
    """Mode of the API's Stripe configuration: off, test or live.

    A half-filled configuration fails: Checkout would take payments whose webhooks
    are refused. The reason names the variables, never their values.
    """
    if not _looks_real(secret_key, "sk_test_", "sk_live_", "rk_test_", "rk_live_"):
        return "off"
    missing = [
        name
        for name, value, prefix in (
            ("STRIPE_WEBHOOK_SECRET", webhook_secret, "whsec_"),
            ("STRIPE_STARTER_PRICE_ID", starter_price, "price_"),
            ("STRIPE_PORTAL_CONFIGURATION_ID", portal_configuration, "bpc_"),
        )
        if not _looks_real(value, prefix)
    ]
    if missing:
        raise CheckError("missing or placeholder: " + ", ".join(missing))
    return "live" if secret_key.startswith(("sk_live_", "rk_live_")) else "test"


def _looks_real(value: str, *prefixes: str) -> bool:
    """Right kind of identifier, and longer than the placeholders of .env.example."""
    return value.startswith(prefixes) and len(value) >= 16


def yt_dlp_release_date(version: str) -> date:
    """yt-dlp versions are release dates: 2026.12.12 (or 2026.12.18.232715 nightly)."""
    match = re.match(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})", (version or "").strip())
    if match is None:
        raise CheckError(f"unreadable yt-dlp version {version!r}")
    return date(int(match[1]), int(match[2]), int(match[3]))


def pinned_yt_dlp_version(requirements_lock: Path) -> str | None:
    for line in requirements_lock.read_text().splitlines():
        if line.startswith("yt-dlp=="):
            return line.split("==", 1)[1].split(";", 1)[0].strip()
    return None


def yt_dlp_freshness(
    version: str, *, today: date, pinned: str | None, max_age_days: int = YT_DLP_MAX_AGE_DAYS
) -> str:
    """Human detail for the doctor; contains "WARN" when the binary needs attention."""
    age = (today - yt_dlp_release_date(version)).days
    warnings = []
    if age > max_age_days:
        warnings.append(f"older than {max_age_days} days, YouTube breaks old releases")
    if pinned and version != pinned:
        warnings.append(f"requirements.lock pins {pinned}")
    detail = f"{version} ({age} days old)"
    return detail + (" WARN: " + "; ".join(warnings) if warnings else "")


def native_tool_state(
    tool: Path, run: Callable[..., str], without: str, *, required: bool = False
) -> str:
    """Detail for the doctor. It only warns about a tool the worker does without."""
    try:
        if tool.is_file():
            return run(str(tool), "--check").strip()
        missing = "not built (apps/worker/scripts/build_native.sh)"
    except Exception:  # noqa: BLE001 - whatever the reason, the answer is the same
        missing = "built but macOS does not answer it"
    if required:
        raise CheckError(f"{missing}, {without}")
    return f"WARN: {missing}, {without}"


def heard_languages(detail: str) -> str:
    """The word tool names the languages it hears, "fr (2 of 2 models)". macOS gives and takes
    their models by itself: a video in another language is cut on less precise times."""
    ours = {"fr": "French", "en": "English"}
    deaf = " nor ".join(name for code, name in ours.items() if f"{code} (" not in detail)
    if "WARN" in detail or not deaf:
        return detail
    return f"{detail} WARN: no model of {deaf} on this Mac, its videos are cut less well"
