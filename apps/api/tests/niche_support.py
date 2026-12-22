"""Disposable PostgreSQL database and worker package for the niche research tests.

Same contract as ``tests/integration/conftest.py``: the admin DSN must be a local
``clipfactory_test``, the repository schema comes from the shared helper, and the
database created next to it is dropped at the end.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import types
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse, urlunparse
from uuid import uuid4

import asyncpg

ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = sorted((ROOT / "db/migrations").glob("*_niche_*.sql"))


@asynccontextmanager
async def scratch_database():
    """Create, migrate and finally drop one database. Yields its DSN."""
    parsed = urlparse(os.environ["CLIPFACTORY_TEST_DATABASE_URL"])
    if parsed.hostname not in {"127.0.0.1", "localhost"} or parsed.path != "/clipfactory_test":
        raise RuntimeError("Refusing: only a local clipfactory_test database can host these tests")
    spec = importlib.util.spec_from_file_location(
        "niche_apply_schema", ROOT / "tests/integration/apply_schema.py"
    )
    schema = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(schema)
    name = "clipfactory_test_niche_" + uuid4().hex
    dsn = urlunparse(parsed._replace(path="/" + name))
    admin = await asyncpg.connect(urlunparse(parsed))
    try:
        await admin.execute(f'create database "{name}"')
        conn = await asyncpg.connect(dsn)
        try:
            await schema.apply_schema(conn)
        finally:
            await conn.close()
        yield dsn
    finally:
        await admin.execute(f'drop database if exists "{name}" with (force)')
        await admin.close()


def load_worker_package() -> None:
    """Expose ``apps/worker/app`` as ``niche_worker_app``; both applications are named ``app``.

    The packages are registered by path, without running their ``__init__``: the worker's
    ``providers`` package imports model SDKs that the API environment does not install.
    """
    worker = ROOT / "apps/worker/app"
    for name, path in (
        ("niche_worker_app", worker),
        ("niche_worker_app.providers", worker / "providers"),
    ):
        package = types.ModuleType(name)
        package.__path__ = [str(path)]
        sys.modules[name] = package
