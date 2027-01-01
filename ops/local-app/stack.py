"""Run the signed-in app on this machine, without any production service.

Real pieces: PostgreSQL with every migration of ``db/migrations`` (RLS on), Redis
and the FastAPI app. Simulated pieces: Supabase Auth and the part of PostgREST
the web app uses (each read runs as ``authenticated`` with the caller's id, so
RLS decides), plus the three Stripe calls behind Checkout and the portal.

Nothing here is imported by the web app or the API: production has no fixture
route to protect. See README.md for the commands.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

import asyncpg
import jwt
import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, Response

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests" / "integration"), str(Path(__file__).parent)]

JWT_SECRET = "local-only-jwt-secret-000000000000000000"
WEB = "http://localhost:3000"
PG_PORT, REDIS_PORT, GATEWAY_PORT, API_PORT = 55499, 56399, 54321, 8010

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])
state: dict = {"pool": None, "fail": set(), "delay": 0.0}


# ── Supabase Auth ────────────────────────────────────────────────────────────
def session_for(user_id: str, email: str) -> dict:
    expires = int(time.time()) + 86_400
    claims = {"sub": user_id, "email": email, "role": "authenticated", "aud": "authenticated"}
    user = {"id": user_id, "aud": "authenticated", "role": "authenticated", "email": email,
            "app_metadata": {}, "user_metadata": {}, "created_at": "2026-12-01T00:00:00Z"}
    return {"access_token": jwt.encode({**claims, "exp": expires}, JWT_SECRET, "HS256"),
            "token_type": "bearer", "expires_in": 86_400, "expires_at": expires,
            "refresh_token": "local", "user": user}


def claims_of(request: Request) -> dict | None:
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=["HS256"], audience="authenticated")
    except jwt.InvalidTokenError:
        return None


@app.get("/auth/v1/user")
async def auth_user(request: Request):
    claims = claims_of(request)
    if not claims:
        return JSONResponse({"code": 401, "msg": "invalid JWT"}, 401)
    return session_for(claims["sub"], claims["email"])["user"]


@app.post("/auth/v1/logout")
async def auth_logout():
    return Response(status_code=204)


# Signing in from the page itself, the whole way round: whoever comes in is the ``new`` account.
@app.get("/auth/v1/authorize")
async def auth_google(redirect_to: str):
    return RedirectResponse(f"{redirect_to}{'&' if '?' in redirect_to else '?'}code=local")


@app.post("/auth/v1/otp")
async def auth_send_link(redirect_to: str):
    """No e-mail leaves this machine: the link it would carry is printed."""
    origin = "/".join(redirect_to.split("/", 3)[:3])
    print(f"sign-in link: {origin}/auth/callback?token_hash=local&next={quote(redirect_to)}",
          flush=True)
    return {}


@app.post("/auth/v1/token")
@app.post("/auth/v1/verify")
async def auth_come_in(grant_type: str = "pkce"):
    if grant_type != "pkce":
        return JSONResponse({"code": 400, "msg": "sessions are not renewed here"}, 400)
    row = await state["pool"].fetchrow(
        "select user_id::text, email from profiles where email like 'new@%'")
    return session_for(row["user_id"], row["email"])


# ── Local controls ───────────────────────────────────────────────────────────
@app.get("/dev/login")
async def dev_login(account: str, next: str = "/app", lang: str = "fr"):
    """Sign in as a seeded account. Cookies ignore ports, so the web app sees them."""
    row = await state["pool"].fetchrow(
        "select user_id::text, email from profiles where email like $1", f"{account}@%")
    if row is None:
        return JSONResponse({"error": "unknown account"}, 404)
    raw = json.dumps(session_for(row["user_id"], row["email"]))
    value = "base64-" + base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")
    response = RedirectResponse(WEB + next)
    response.set_cookie("sb-localhost-auth-token", value, path="/")
    response.set_cookie("cf_locale", lang, path="/")
    return response


@app.get("/dev/fault")
async def dev_fault(tables: str = "", delay: float = 0):
    """Make reads of these tables fail (comma-separated), or slow every read down."""
    state["fail"], state["delay"] = {t for t in tables.split(",") if t}, delay
    return {"fail": sorted(state["fail"]), "delay": delay}


# ── PostgREST, the subset the web app uses ───────────────────────────────────
# (parent, embedded) -> (cardinality, join condition)
RELATIONS = {
    ("campaigns", "jobs"): ("many", "{c}.campaign_id = {p}.id"),
    ("campaigns", "clip_series"): ("many", "{c}.campaign_id = {p}.id"),
    ("jobs", "clips"): ("many", "{c}.job_id = {p}.id"),
    ("jobs", "campaigns"): ("one", "{c}.id = {p}.campaign_id"),
    ("clips", "jobs"): ("one", "{c}.id = {p}.job_id"),
    ("clips", "campaign_feedback"): ("many", "{c}.clip_id = {p}.id"),
    ("prospects", "jobs"): ("one", "{c}.id = {p}.job_id"),
    ("prospects", "prospect_letters"): ("many", "{c}.prospect_id = {p}.id"),
}
IDENT = re.compile(r"[a-z_][a-z0-9_]*")


def ident(name: str) -> str:
    if not IDENT.fullmatch(name):
        raise ValueError(f"unsupported identifier: {name!r}")
    return name


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def split_top(text: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for char in text:
        depth += (char == "(") - (char == ")")
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    return [part for part in [*parts, current] if part]


def value_of(alias: str, item: str) -> list[str]:
    """A column, or what is inside a JSON one: ``name:column->1->key``."""
    match = re.fullmatch(r"(?:([a-z_]+):)?([a-z0-9_]+)((?:->>?[a-z0-9_]+)*)", item)
    if not match:
        raise ValueError(f"unsupported column: {item!r}")
    name, column, path = match.groups()
    steps = re.findall(r"(->>?)([a-z0-9_]+)", path)
    inside = "".join(arrow + (key if key.isdigit() else literal(key)) for arrow, key in steps)
    return [literal(name or (steps[-1][1] if steps else column)), f"{alias}.{ident(column)}{inside}"]


def projection(table: str, alias: str, select: str, nested: dict[str, list[str]],
               inner: list[str]) -> str:
    pairs = []
    for index, item in enumerate(split_top(select)):
        match = re.fullmatch(r"([a-z_]+)(!inner)?\((.*)\)", item)
        if not match:
            pairs += value_of(alias, item)
            continue
        child, is_inner, columns = match.groups()
        kind, on = RELATIONS[(table, child)]
        sub = f"{alias}_{index}"
        where = " and ".join([on.format(c=sub, p=alias),
                              *[f.replace("@", sub) for f in nested.get(child, [])]])
        source = f"from public.{ident(child)} {sub} where {where}"
        if columns == "count":
            value = f"(select jsonb_build_array(jsonb_build_object('count', count(*))) {source})"
        elif kind == "one":
            value = f"(select {projection(child, sub, columns, {}, [])} {source})"
        else:
            body = projection(child, sub, columns, {}, [])
            value = f"(select coalesce(jsonb_agg({body}), '[]'::jsonb) {source})"
        if is_inner:
            inner.append(f"exists (select 1 {source})")
        pairs += [literal(child), value]
    return f"jsonb_build_object({', '.join(pairs)})"


def condition(column: str, expression: str) -> str:
    negate = expression.startswith("not.")
    operator, _, value = expression.removeprefix("not.").partition(".")
    target = f"@.{ident(column)}"
    if operator == "in":
        values = ", ".join(literal(v.strip('"')) for v in value.strip("()").split(",") if v)
        sql = f"{target}::text in ({values or 'null'})"
    elif operator == "is":
        sql = f"{target} is {'null' if value == 'null' else ident(value)}"
    elif operator in {"eq", "neq"}:
        sql = f"{target}::text {'=' if operator == 'eq' else '<>'} {literal(value)}"
    else:
        raise ValueError(f"unsupported operator: {operator}")
    return f"not ({sql})" if negate else sql


def order_by(table: str, value: str) -> str:
    out = []
    for part in split_top(value):
        column, *flags = re.sub(r"\((.*?)\)", r"@\1", part).split(".")
        if "@" in column:
            child, field = column.split("@")
            _, on = RELATIONS[(table, child)]
            source = f"from public.{ident(child)} o where {on.format(c='o', p='t')}"
            target = f"(select o.{ident(field)} {source})"
        else:
            target = f"t.{ident(column)}"
        nulls = "last" if "nullslast" in flags else "first" if "nullsfirst" in flags else None
        out.append(target + (" desc" if "desc" in flags else " asc")
                   + (f" nulls {nulls}" if nulls else ""))
    return " order by " + ", ".join(out)


@app.api_route("/rest/v1/{table}", methods=["GET", "HEAD"])
async def rest(table: str, request: Request):
    await asyncio.sleep(state["delay"])
    if table in state["fail"]:
        return JSONResponse({"code": "LOCAL", "message": "simulated outage"}, 503)
    claims = claims_of(request)
    if not claims:
        return JSONResponse({"code": "PGRST301", "message": "JWT required"}, 401)
    try:
        select, order, limit, offset, where, nested = "", "", None, 0, [], {}
        for key, value in request.query_params.multi_items():
            if key == "select":
                select = value.replace(" ", "")
            elif key == "order":
                order = order_by(table, value)
            elif key == "limit":
                limit = int(value)
            elif key == "offset":
                offset = int(value)
            elif "." in key:
                child, column = key.split(".")
                nested.setdefault(child, []).append(condition(column, value))
            else:
                where.append(condition(key, value).replace("@", "t"))
        inner: list[str] = []
        body = projection(table, "t", select, nested, inner)
        source = f"from public.{ident(table)} t where " + " and ".join([*where, *inner, "true"])
        async with state["pool"].acquire() as conn, conn.transaction():
            await conn.execute("select set_config('request.jwt.claim.sub', $1, true)",
                               claims["sub"])
            await conn.execute("set local role authenticated")
            rows = [] if request.method == "HEAD" else await conn.fetch(
                f"select {body}::text as row {source}{order}"
                + (f" limit {limit}" if limit is not None else "") + f" offset {offset}")
            total = await conn.fetchval(f"select count(*) {source}")
    except (ValueError, KeyError, asyncpg.PostgresError) as exc:
        print(f"REST 400 {request.url}: {exc!r}", file=sys.stderr, flush=True)
        code = getattr(exc, "sqlstate", None) or "PGRST100"
        return JSONResponse({"code": code, "message": str(exc)}, 400)
    end = f"{offset}-{offset + len(rows) - 1}" if rows else "*"
    headers = {"Content-Range": f"{end}/{total}"}
    if "vnd.pgrst.object" in request.headers.get("accept", ""):
        if len(rows) != 1:
            return JSONResponse({"code": "PGRST116", "message": "not a single row",
                                 "details": f"The result contains {len(rows)} rows"}, 406)
        return Response(rows[0]["row"], media_type="application/json", headers=headers)
    return Response("[" + ",".join(r["row"] for r in rows) + "]",
                    media_type="application/json", headers=headers)


# ── Stripe: enough for Checkout and the portal to answer a URL ───────────────
@app.post("/stripe/v1/{path:path}")
async def stripe_stub(path: str):
    objects = {
        "customers": {"id": "cus_local", "object": "customer"},
        "checkout/sessions": {"id": "cs_local", "object": "checkout.session",
                              "url": f"{WEB}/app/billing?status=success"},
        "billing_portal/sessions": {"id": "bps_local", "object": "billing_portal.session",
                                    "url": f"{WEB}/app/billing"},
    }
    return objects.get(path) or JSONResponse({"error": {"message": f"unsupported {path}"}}, 400)


@app.get("/stripe/v1/checkout/sessions")
async def stripe_sessions():
    return {"object": "list", "data": [], "has_more": False, "url": "/v1/checkout/sessions"}


# ── Processes ────────────────────────────────────────────────────────────────
def api_env(run: Path) -> dict[str, str]:
    base = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "TMPDIR"}}
    return {**base,
            "DATABASE_URL": f"postgresql://postgres@127.0.0.1:{PG_PORT}/clipfactory_local",
            "REDIS_URL": f"redis://127.0.0.1:{REDIS_PORT}/0",
            "SUPABASE_URL": f"http://localhost:{GATEWAY_PORT}", "SUPABASE_JWT_SECRET": JWT_SECRET,
            "STRIPE_SECRET_KEY": "sk_test_local", "STRIPE_WEBHOOK_SECRET": "local-only",
            "STRIPE_STARTER_PRICE_ID": "price_local",
            "STORAGE_BACKEND": "local", "STORAGE_LOCAL_DIR": str(run / "media"),
            "CORRECTIONS_FOR": "everyone",
            "MEDIA_SIGNING_SECRET": "local-only-media-secret-000000000000000000",
            "API_BASE_URL": f"http://localhost:{API_PORT}", "WEB_BASE_URL": WEB,
            "PROSPECTS_FOR": "everyone",
            "PYTHONPATH": str(ROOT / "apps" / "api")}


async def prepare(run: Path) -> None:
    from apply_schema import apply_schema
    from seed import seed

    os.environ["CLIPFACTORY_TEST_BUILTIN_UUID"] = "1"
    dsn = f"postgresql://postgres@127.0.0.1:{PG_PORT}"
    admin = await asyncpg.connect(f"{dsn}/postgres")
    await admin.execute("drop database if exists clipfactory_local with (force)")
    await admin.execute("create database clipfactory_local")
    await admin.close()
    conn = await asyncpg.connect(f"{dsn}/clipfactory_local")
    await apply_schema(conn)
    await seed(conn, sorted(p.name for p in (run / "media").glob("*.mp4")))
    await conn.close()
    state["pool"] = await asyncpg.create_pool(f"{dsn}/clipfactory_local", min_size=1, max_size=8)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pg-bin", type=Path, help="directory with initdb and postgres")
    parser.add_argument("--run-dir", type=Path, default=Path("/tmp/clipfactory-local-app"))
    parser.add_argument("--media", type=Path, help="folder of .mp4 files used as rendered clips")
    args = parser.parse_args()
    found = shutil.which("postgres")
    pg = args.pg_bin or (Path(found).parent if found else None)
    if pg is None:
        sys.exit("PostgreSQL not found: pass --pg-bin")
    run: Path = args.run_dir
    (run / "media").mkdir(parents=True, exist_ok=True)
    for file in args.media.iterdir() if args.media else []:
        if file.suffix in {".mp4", ".jpg"}:
            shutil.copy(file, run / "media")
    if not (run / "pg").exists():
        subprocess.run([pg / "initdb", "-D", run / "pg", "-U", "postgres", "-A", "trust",
                        "--no-sync"], check=True, stdout=subprocess.DEVNULL)
    logs = open(run / "services.log", "w")
    api = ("import stripe, uvicorn; "
           f"stripe.api_base = 'http://127.0.0.1:{GATEWAY_PORT}/stripe'; "
           f"uvicorn.run('app.main:app', host='127.0.0.1', port={API_PORT})")
    children = [
        subprocess.Popen([pg / "postgres", "-D", run / "pg", "-p", str(PG_PORT), "-c",
                          "listen_addresses=127.0.0.1", "-c", f"unix_socket_directories={run}"],
                         stdout=logs, stderr=logs),
        subprocess.Popen(["redis-server", "--port", str(REDIS_PORT), "--save", "",
                          "--bind", "127.0.0.1"], stdout=logs, stderr=logs),
    ]
    try:
        for _ in range(50):
            await asyncio.sleep(0.2)
            if subprocess.run([pg / "psql", "-h", "127.0.0.1", "-p", str(PG_PORT), "-U",
                               "postgres", "-c", "select 1"], capture_output=True).returncode == 0:
                break
        await prepare(run)
        children.append(subprocess.Popen([sys.executable, "-c", api], env=api_env(run),
                                         cwd=run, stdout=logs, stderr=logs))
        (run / "api.pid").write_text(str(children[-1].pid))
        print(f"ready: {WEB} through http://localhost:{GATEWAY_PORT}/dev/login?account=pro",
              flush=True)
        await uvicorn.Server(uvicorn.Config(app, host="localhost", port=GATEWAY_PORT,
                                            log_level="warning")).serve()
    finally:
        for child in reversed(children):
            child.send_signal(signal.SIGINT)
            child.wait(timeout=10)


if __name__ == "__main__":
    asyncio.run(main())
