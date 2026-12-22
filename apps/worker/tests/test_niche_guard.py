"""A customer link must never let the worker reach the network it runs in."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import app.niche.providers.ytdlp_metadata as metadata_module
from app.niche.models import ResearchError
from app.niche.providers import ytdlp_guard as guard
from app.niche.providers.ytdlp_metadata import YtDlpMetadataProvider
from app.niche.settings import NicheSettings

SHORT = "https://www.youtube.com/shorts/fixture0001"
ENVIRONMENT = {"PATH": "/usr/bin:/bin"}


@pytest.fixture
def settings():
    return NicheSettings(
        _env_file=None,
        database_url="postgresql://localhost/unused_test",
        openai_api_key="fixture",
        storage_backend="local",
        storage_local_dir="/tmp/niche-guard-test",
    )


@contextmanager
def internal_server():
    """A service of the private network, counting whoever reaches it."""
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_error(404)

        do_CONNECT = do_GET

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize(
    "host",
    [
        "www.youtube.com",
        "YouTube.com.",
        b"www.tiktok.com",
        "v16-webapp.tiktokcdn-eu.com",
        "i.instagram.com",
    ],
)
def test_platform_hosts_resolve(host):
    assert guard.refusal("socket.getaddrinfo", (host, 443, 0, 1, 0)) is None


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "127.0.0.1",
        "::1",
        "169.254.169.254",
        "router.local",
        "youtube.com.evil.example",
        "evilyoutube.com",
        "rr1.googlevideo.com",
        None,
    ],
)
def test_every_other_host_is_refused_before_dns(host):
    assert guard.refusal("socket.getaddrinfo", (host, 443, 0, 1, 0)) == "host"


@pytest.mark.parametrize("address", ["142.251.39.206", "2a00:1450:4007:80e::200e"])
def test_public_https_addresses_are_reachable(address):
    assert guard.refusal("socket.connect", (None, (address, 443))) is None


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "0.0.0.0",
        "10.0.0.8",
        "172.16.4.2",
        "192.168.50.7",
        "169.254.169.254",
        "100.101.102.103",  # shared address space, used by private VPN meshes
        "224.0.0.251",
        "240.0.0.1",
        "::1",
        "::",
        "::127.0.0.1",
        "::ffff:192.168.50.7",
        "64:ff9b::c0a8:3207",
        "2002:c0a8:3207::1",
        "fd7a:115c:a1e0::1",
        "fe80::1%en0",
        "ff02::fb",
        "www.youtube.com",
    ],
)
def test_a_platform_name_pointing_inside_is_refused(address):
    assert guard.refusal("socket.connect", (None, (address, 443))) == "address"


@pytest.mark.parametrize(
    "address,reason",
    [
        (("142.251.39.206", 80), "port"),
        (("142.251.39.206", 6379), "port"),
        (("192.168.1.1", 80), "address"),
        ("/a.sock", "address"),
    ],
)
def test_only_https_ports_are_reachable(address, reason):
    assert guard.refusal("socket.connect", (None, address)) == reason


def test_a_local_proxy_is_reached_by_yt_dlp_alone_and_never_through_the_guard():
    arguments = ["--ignore-config", "--quiet", "--retries", "0", "--skip-download"]
    with internal_server() as (url, requests):
        command = [*arguments, "--proxy", url, SHORT]
        subprocess.run(
            [sys.executable, "-m", "yt_dlp", *command],
            env=ENVIRONMENT,
            capture_output=True,
            timeout=60,
        )
        assert requests, "the scenario must reach the internal service without the guard"
        requests.clear()
        guarded = subprocess.run(
            [sys.executable, "-I", guard.__file__, *command],
            env=ENVIRONMENT,
            capture_output=True,
            timeout=60,
        )
    assert requests == []
    assert guarded.returncode == guard.REFUSED


# Replaces yt_dlp inside the guarded process and reports what the process may do.
LAUNCHER = """
import importlib.util, json, os, socket, subprocess, sys, types
spec = importlib.util.spec_from_file_location("guard", sys.argv[1])
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

def attempt(action):
    try:
        action()
    except OSError as exc:
        return type(exc).__name__
    return "allowed"

def connect(port):
    with socket.socket() as client:
        client.connect(("127.0.0.1", port))

def write():
    with open(sys.argv[3], "wb") as output:
        output.write(b"x" * (guard.MAX_FILE_BYTES + 1))

def main(arguments):
    print(json.dumps({
        "address": attempt(lambda: connect(int(sys.argv[2]))),
        "program": attempt(lambda: subprocess.run(["/usr/bin/true"])),
        "file": attempt(write),
        "size": os.path.getsize(sys.argv[3]),
        "libcurl": sys.modules["curl_cffi"],
    }))
    raise SystemExit(0)

sys.modules["yt_dlp"] = types.SimpleNamespace(main=main)
guard.main([])
"""


def test_guarded_process_cannot_connect_inside_start_programs_or_fill_the_disk(tmp_path):
    with internal_server() as (url, requests):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                LAUNCHER,
                guard.__file__,
                url.rsplit(":", 1)[1],
                str(tmp_path / "out"),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
    assert result.returncode == guard.REFUSED, result.stderr
    assert json.loads(result.stdout) == {
        "address": "PermissionError",
        "program": "PermissionError",
        "file": "OSError",
        "size": guard.MAX_FILE_BYTES,
        "libcurl": None,
    }
    assert requests == []


async def test_extractor_inherits_neither_secrets_nor_proxies(settings, monkeypatch, tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import json, os, sys\n"
        "print(json.dumps({'title': 'x', 'webpage_url': sys.argv[-1], 'availability': 'public',"
        " 'environment': dict(os.environ), 'arguments': sys.argv[1:]}))\n"
    )
    monkeypatch.setattr(metadata_module, "_GUARD", probe)
    for name in ("DATABASE_URL", "OPENROUTER_API_KEY", "YOUTUBE_API_KEY", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "http://secret.invalid")
    _url, metadata, _analysis = await YtDlpMetadataProvider(settings)._extract(SHORT, "fr")
    assert "secret.invalid" not in json.dumps(metadata)
    assert set(metadata["environment"]) - {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"} == {
        "PATH",
        "HOME",
        "TMPDIR",
    }


async def test_refused_destination_is_reported_without_the_link(settings, monkeypatch, tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text(f"print('null')\nraise SystemExit({guard.REFUSED})\n")
    monkeypatch.setattr(metadata_module, "_GUARD", probe)
    events = []
    monkeypatch.setattr(
        metadata_module.log, "warning", lambda event, **fields: events.append((event, fields))
    )
    with pytest.raises(ResearchError) as error:
        await YtDlpMetadataProvider(settings).collect(SHORT, "fr")
    assert error.value.code == "metadata_unavailable"
    assert events == [("niche.destination_refused", {"platform": "youtube"})]
