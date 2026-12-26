"""Own a private PostgreSQL cluster; never accept an external database URL."""

from __future__ import annotations

import shutil
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


@contextmanager
def disposable_postgres(binary_directory: Path):
    root = Path(tempfile.mkdtemp(prefix="clipfactory-golden-pg-"))
    root.chmod(0o700)
    data = root / "data"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    started = False
    try:
        subprocess.run(
            [
                str(binary_directory / "initdb"),
                "-D",
                str(data),
                "-U",
                "golden",
                "-A",
                "trust",
                "--encoding=UTF8",
                "--no-locale",
            ],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                str(binary_directory / "pg_ctl"),
                "-D",
                str(data),
                "-l",
                str(root / "postgres.log"),
                "-o",
                f"-h 127.0.0.1 -p {port} -k {root}",
                "-w",
                "start",
            ],
            check=True,
            capture_output=True,
        )
        started = True
        subprocess.run(
            [
                str(binary_directory / "createdb"),
                "-h",
                "127.0.0.1",
                "-p",
                str(port),
                "-U",
                "golden",
                "clipfactory_test",
            ],
            check=True,
        )
        yield f"postgresql://golden@127.0.0.1:{port}/clipfactory_test"
    finally:
        if started:
            subprocess.run(
                [
                    str(binary_directory / "pg_ctl"),
                    "-D",
                    str(data),
                    "-m",
                    "immediate",
                    "-w",
                    "stop",
                ],
                capture_output=True,
                check=True,
            )
        shutil.rmtree(root)


@contextmanager
def disposable_postgres_docker(image: str = "postgres:17", *, docker: str = "docker"):
    """Same contract with a throwaway container (e.g. colima): published on
    127.0.0.1 only, removed on exit, never an external database URL."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    name = "cf-golden-" + uuid4().hex[:10]
    subprocess.run(
        [
            docker, "run", "-d", "--rm", "--name", name,
            "-e", "POSTGRES_USER=golden", "-e", "POSTGRES_HOST_AUTH_METHOD=trust",
            "-e", "POSTGRES_DB=clipfactory_test",
            "-p", f"127.0.0.1:{port}:5432", image,
        ],
        check=True,
        capture_output=True,
    )
    try:
        deadline = time.monotonic() + 90
        while True:
            ready = subprocess.run(
                [docker, "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "golden",
                 "-d", "clipfactory_test"],
                capture_output=True,
            )
            if ready.returncode == 0:
                break
            if time.monotonic() > deadline:
                raise RuntimeError("disposable PostgreSQL container did not become ready")
            time.sleep(1)
        yield f"postgresql://golden@127.0.0.1:{port}/clipfactory_test"
    finally:
        subprocess.run([docker, "rm", "-f", name], capture_output=True)
