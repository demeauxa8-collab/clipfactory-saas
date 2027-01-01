"""Read-only health checks, except a temporary signed-media round trip."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import asyncpg
import httpx
import redis

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nightly_backup  # noqa: E402 - the doctor runs as a script
from doctor_checks import (  # noqa: E402
    WHISPER_1_RETIREMENT,
    CheckError,
    balance_left,
    base_copied,
    broken_pages,
    ffmpeg_can,
    heard_languages,
    native_tool_state,
    pinned_yt_dlp_version,
    service_health,
    stripe_mode,
    videos_at_once,
    web_origin,
    yt_dlp_freshness,
)

REPO = Path(__file__).resolve().parents[2]
os.environ["PATH"] = "/opt/homebrew/bin:" + os.environ.get("PATH", "")
API_DIR = REPO / "apps/api"
WORKER_DIR = REPO / "apps/worker"
sys.path.insert(0, str(API_DIR))
os.chdir(API_DIR)

from app.services.storage import presigned_get_url
from app.settings import get_settings

failures = 0


def check(name: str, operation) -> None:
    global failures
    try:
        detail = operation()
        # A detail containing "WARN" is reported but never counts as a failure.
        status = "WARN" if "WARN" in str(detail) else "OK"
        print(f"{status} {name}: {detail}", flush=True)
    except CheckError as exc:
        failures += 1
        print(f"KO {name}: {exc}", flush=True)
    except Exception as exc:  # noqa: BLE001 - hide potentially sensitive client errors
        failures += 1
        # Never include exception text: HTTP and DB clients may embed credentials.
        print(f"KO {name}: {type(exc).__name__}", flush=True)


def run(*args: str, timeout: int = 20) -> str:
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode:
        raise CheckError("command failed")
    return result.stdout


def env_names(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"\'')
    return values


worker_env = env_names(WORKER_DIR / ".env")
AT_ONCE = int(worker_env.get("WORKER_CONCURRENCY") or 1)
settings = None
try:
    settings = get_settings()
except Exception:  # noqa: BLE001 - doctor still reports checks with missing configuration
    settings = None


def require_settings():
    if settings is None:
        raise CheckError("API environment missing")
    return settings


def tools_check():
    names = ["python3.12", "ffmpeg", "ffprobe", "yt-dlp", "deno"]
    # The worker takes the ones its .env names, and another one on our PATH proves nothing.
    own = {name: worker_env.get(f"{name.upper()}_BIN") for name in ("ffmpeg", "ffprobe")}
    versions, paths = [], {}
    for name in names:
        path = paths[name] = shutil.which(own.get(name) or name)
        if path is None:
            raise CheckError(f"{name} missing")
        first_line = run(
            path, "-version" if name in ("ffmpeg", "ffprobe") else "--version"
        ).splitlines()[0]
        parts = first_line.split()
        version = parts[2] if name in ("ffmpeg", "ffprobe") else (
            parts[0] if name == "yt-dlp" else parts[1]
        )
        versions.append(f"{name} {version}")
    lists = [run(paths["ffmpeg"], "-hide_banner", of) for of in ("-filters", "-encoders")]
    return ", ".join([*versions, ffmpeg_can(*lists)])


def redis_check():
    address = require_settings().redis_url
    client = redis.Redis.from_url(address, socket_timeout=3)
    if client.ping() is not True:
        raise CheckError("no PONG")
    bind = client.config_get("bind").get("bind", "")
    protected = client.config_get("protected-mode").get("protected-mode", "")
    if not bind or any(host not in ("127.0.0.1", "::1") for host in bind.split()):
        raise CheckError("Redis bind is not localhost-only")
    if protected != "yes":
        raise CheckError("Redis protected mode disabled")
    return "PONG, localhost only"


def health(url: str):
    # Right after an update the services need a few seconds to announce themselves.
    deadline = time.monotonic() + 45
    while True:
        try:
            response = httpx.get(url, timeout=10, follow_redirects=False)
            if response.status_code != 200:
                raise CheckError(f"HTTP {response.status_code}")
            return service_health(response.json())
        except (CheckError, httpx.HTTPError):
            if time.monotonic() > deadline:
                raise
            time.sleep(3)


def public_health():
    base = require_settings().api_base_url
    if not base.startswith("https://"):
        raise CheckError("public URL must be HTTPS")
    return health(base.rstrip("/") + "/health")


def cors_check():
    # The browser sends the site's own origin: the one the API is configured to
    # serve (WEB_BASE_URL), not a hard-coded historical deployment address.
    s = require_settings()
    origin = web_origin(s.web_base_url)
    if s.env == "prod" and not origin.startswith("https://"):
        raise CheckError("WEB_BASE_URL must be HTTPS in prod")
    response = httpx.options(
        "http://127.0.0.1:8000/health",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"}, timeout=10,
    )
    if response.headers.get("access-control-allow-origin") != origin:
        raise CheckError(f"CORS does not allow {origin}")
    return f"{origin} allowed"


async def database_check_async():
    conn = await asyncpg.connect(require_settings().database_url, statement_cache_size=0,
                                 timeout=10)
    try:
        if await conn.fetchval("select 1") != 1:
            raise CheckError("select 1 failed")
    finally:
        await conn.close()


async def broken_pages_today() -> list[tuple[str, int, int]]:
    conn = await asyncpg.connect(require_settings().database_url, statement_cache_size=0,
                                 timeout=10)
    try:
        rows = await conn.fetch(
            """select regexp_replace(coalesce(properties->>'path', '?'),
                                     '[0-9a-f]{8}-[0-9a-f-]{27}', '*', 'g') as page,
                      count(*)::int as times,
                      count(distinct coalesce(user_id::text, anon_id, session_id))::int as people
                 from analytics_events
                where event_name = 'app_error' and created_at > now() - interval '1 day'
                group by 1 order by 2 desc limit 5"""
        )
    finally:
        await conn.close()
    return [tuple(row) for row in rows]


def storage_check():
    s = require_settings()
    if s.storage_backend != "local":
        raise CheckError("local storage inactive")
    root = Path(s.storage_local_dir)
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix="doctor-", suffix=".mp4", dir=root,
                                     delete=False) as handle:
        handle.write(b"clipfactory-doctor")
        path = Path(handle.name)
    try:
        key = path.name
        url = presigned_get_url(key)
        media_base = s.media_base_url or s.api_base_url
        if not url.startswith(media_base.rstrip("/") + "/media/"):
            raise CheckError("wrong media URL")
        response = httpx.get(url, timeout=20)
        if response.status_code != 200 or response.content != b"clipfactory-doctor":
            raise CheckError("media round trip failed")
        partial = httpx.get(url, headers={"Range": "bytes=0-3"}, timeout=20)
        if partial.status_code != 206 or partial.content != b"clip":
            raise CheckError("public media seeking failed")
        download = httpx.get(presigned_get_url(key, download_filename="doctor.mp4"), timeout=20)
        if "attachment" not in download.headers.get("content-disposition", ""):
            raise CheckError("attachment download failed")
        expired = httpx.get(presigned_get_url(key, expires_in=-1), timeout=20)
        if expired.status_code != 403:
            raise CheckError("expired URL accepted")
    finally:
        path.unlink(missing_ok=True)
    return "signed public download and expiry verified"


async def stripe_database_state() -> asyncpg.Record:
    conn = await asyncpg.connect(require_settings().database_url, statement_cache_size=0,
                                 timeout=10)
    try:
        return await conn.fetchrow(
            """select (select stripe_price_id from plan_definitions where code = 'starter') as price,
                      (select count(*) from stripe_events where processed_at is null) as waiting"""
        )
    finally:
        await conn.close()


def stripe_check():
    s = require_settings()
    mode = stripe_mode(
        secret_key=s.stripe_secret_key, webhook_secret=s.stripe_webhook_secret,
        starter_price=s.stripe_starter_price_id,
        portal_configuration=s.stripe_portal_configuration_id,
    )
    if mode == "off":
        return "no key yet, nobody can pay WARN"
    # Read-only: the key works and the Starter price exists in the same mode.
    price = httpx.get(f"https://api.stripe.com/v1/prices/{s.stripe_starter_price_id}",
                      auth=(s.stripe_secret_key, ""), timeout=10)
    if price.status_code != 200 or not price.json().get("active"):
        raise CheckError("key rejected, or the Starter price is closed or in the other mode")
    state = asyncio.run(stripe_database_state())
    if state["price"] and state["price"] != s.stripe_starter_price_id:
        raise CheckError("plan_definitions and STRIPE_STARTER_PRICE_ID name different prices")
    if state["waiting"]:
        raise CheckError(f"{state['waiting']} Stripe event(s) not applied: read "
                         "stripe_events.error, fix, then Resend them in the Dashboard")
    detail = f"{mode} mode, Starter price open, every event applied"
    return f"{detail} WARN: no real payment" if mode == "test" and s.env == "prod" else detail


def provider_check(url: str, token: str):
    if not token:
        raise CheckError("API key missing")
    response = httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=10)
    if response.status_code != 200:
        raise CheckError("provider rejected key")
    return "key accepted"


def balance_check():
    response = httpx.get(
        "https://openrouter.ai/api/v1/credits",
        headers={"Authorization": f"Bearer {worker_env.get('OPENROUTER_API_KEY', '')}"}, timeout=10,
    )
    return balance_left(response.status_code, response.json() if response.is_success else {})


def asr_check():
    backend = worker_env.get("ASR_BACKEND", "openrouter")
    if backend == "openai":
        model = worker_env.get("OPENAI_TRANSCRIBE_MODEL") or "whisper-1"
        detail = f"backend openai ({model})"
        if model == "whisper-1":
            detail += f" WARN: whisper-1 retires on {WHISPER_1_RETIREMENT.isoformat()}"
        return detail
    if backend == "openrouter":
        model = (worker_env.get("OPENROUTER_TRANSCRIBE_MODEL")
                 or "openai/whisper-large-v3 (models.lock)")
        token = worker_env.get("OPENROUTER_API_KEY", "")
        if not token:
            raise CheckError("ASR_BACKEND=openrouter but OPENROUTER_API_KEY is missing")
        # Free endpoint: key metadata, including the remaining spending cap.
        response = httpx.get("https://openrouter.ai/api/v1/key",
                             headers={"Authorization": f"Bearer {token}"}, timeout=10)
        if response.status_code != 200:
            raise CheckError("OpenRouter rejected the transcription key")
        remaining = (response.json().get("data") or {}).get("limit_remaining")
        if remaining is None:
            return f"backend openrouter ({model}); key has no spending cap"
        detail = f"backend openrouter ({model}); key cap remaining {remaining:.2f} $"
        return f"{detail} WARN: under 2 $" if remaining < 2 else detail
    if backend != "mlx_whisper":
        raise CheckError(f"unknown ASR_BACKEND {backend!r}")
    script = (
        "import asyncio,math,struct,tempfile,time,wave,os; "
        "from app.settings import get_settings; "
        "from app.pipeline.asr_mlx import transcribe_mlx; "
        "p=tempfile.mktemp(suffix='.wav'); "
        "w=wave.open(p,'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); "
        "w.writeframes(b''.join(struct.pack('<h',int(2000*math.sin(2*math.pi*440*i/16000))) "
        "if 16000<=i<32000 else b'\\0\\0' for i in range(80000))); w.close(); "
        "t=time.monotonic(); asyncio.run(transcribe_mlx(p,get_settings().mlx_whisper_model)); "
        "print(round(time.monotonic()-t,2)); os.unlink(p)"
    )
    result = run(str(WORKER_DIR / ".venv/bin/python"), "-c", script, timeout=600)
    return f"MLX decoded in {result.strip().splitlines()[-1]} s"


def yt_dlp_binary() -> str:
    configured = worker_env.get("YT_DLP_BIN")
    if configured:
        return configured
    bundled = WORKER_DIR / ".venv/bin/yt-dlp"
    return str(bundled) if bundled.is_file() else (shutil.which("yt-dlp") or "yt-dlp")


def yt_dlp_freshness_check():
    binary = yt_dlp_binary()
    version = run(binary, "--version").strip().splitlines()[0]
    pinned = pinned_yt_dlp_version(WORKER_DIR / "requirements.lock")
    return f"{binary} " + yt_dlp_freshness(version, today=date.today(), pinned=pinned)


def youtube_check():
    binary = yt_dlp_binary()
    run(binary, "--simulate", "--remote-components", "ejs:github",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ", timeout=90)
    return "public video accessible"


def services_check():
    for name in ("api", "worker"):
        output = run("launchctl", "print", f"gui/{os.getuid()}/com.clipfactory.{name}")
        if "state = running" not in output:
            raise CheckError("service not running")
    return f"api and worker running, {videos_at_once(output, run('ps', '-axo', 'ppid='), AT_ONCE)}"


def database_copy_check():
    kept = nightly_backup.copies()
    try:
        hours = nightly_backup.hours_old(kept[-1]) if kept else None
        rows = nightly_backup.read_again(kept[-1])[0] if kept else {}
    except (nightly_backup.Stop, OSError):
        raise CheckError("the last one cannot be read to its end: make another one") from None
    return base_copied(hours, rows, len(kept), nightly_backup.TOO_OLD_HOURS)


def disk_check():
    free = shutil.disk_usage(Path.home()).free / 1024**3
    if free < 40:
        raise CheckError("free space below 40 GB")
    workdir = Path(worker_env.get("WORKER_TMP_DIR") or "/tmp/clipfactory")
    size = sum(p.stat().st_size for p in workdir.rglob("*") if p.is_file()) if workdir.exists() else 0
    if size > 20 * AT_ONCE * 1024**3:
        raise CheckError(f"worker temp above {20 * AT_ONCE} GB")
    return f"{free:.1f} GB free, temp {size / 1024**3:.1f} GB"


def sleep_check():
    output = run("pmset", "-g")
    if not re.search(r"^\s*sleep\s+0\b", output, re.MULTILINE):
        raise CheckError("sleep is not zero")
    return "sleep 0"


def openai_check():
    token = worker_env.get("OPENAI_API_KEY", "")
    if not token and worker_env.get("ASR_BACKEND", "openrouter") != "openai":
        # Only the documented whisper-1 fallback uses this key.
        return "no key: ASR fallback to whisper-1 disabled WARN: optional"
    return provider_check("https://api.openai.com/v1/models/whisper-1", token)


if __name__ == "__main__":
    check("Tools", tools_check)
    check("Redis", redis_check)
    check("Local API", lambda: health("http://127.0.0.1:8000/health"))
    check("Public API", public_health)
    check("CORS", cors_check)
    check("Database", lambda: (asyncio.run(database_check_async()), "select 1")[1])
    check("Database copy", database_copy_check)
    check("Pages", lambda: broken_pages(asyncio.run(broken_pages_today())))
    check("Storage", storage_check)
    check("Stripe", stripe_check)
    check("OpenRouter", lambda: provider_check("https://openrouter.ai/api/v1/key",
                                               worker_env.get("OPENROUTER_API_KEY", "")))
    check("OpenRouter balance", balance_check)
    check("OpenAI", openai_check)
    check("Local ASR", asr_check)
    editor = worker_env.get("SELECTION_METHOD") == "v4"
    check("Face map", lambda: native_tool_state(
        WORKER_DIR / "native/bin/facemap", run,
        "the worker does not start" if editor else "clips are framed without it", required=editor))
    check("Sound map", lambda: native_tool_state(
        WORKER_DIR / "native/bin/soundmap", run, "the sound marks miss the laughs"))
    check("Word map", lambda: heard_languages(native_tool_state(
        WORKER_DIR / "native/bin/wordmap", run,
        "the worker does not start" if editor else "only the editor needs it", required=editor)))
    check("yt-dlp", yt_dlp_freshness_check)
    check("YouTube", youtube_check)
    check("Services", services_check)
    check("Disk", disk_check)
    check("Sleep", sleep_check)
    sys.exit(1 if failures else 0)
