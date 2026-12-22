from contextlib import asynccontextmanager
from types import SimpleNamespace


def headers(accounts, role="owner"):
    return {"X-Org-Id": str(accounts["org_id"]), "X-Test-Role": role}


@asynccontextmanager
async def as_client(conn, user_id):
    """Use the tables as the web app does, signed in as someone, or as nobody. Undone after."""
    transaction = conn.transaction()
    await transaction.start()
    try:
        await conn.execute("set local role " + ("authenticated" if user_id else "anon"))
        await conn.execute("select set_config('request.jwt.claim.sub',$1,true)", str(user_id or ""))
        yield conn
    finally:
        await transaction.rollback()


async def subscribe(conn, user_id):
    """A plan that allows series, and credits."""
    await conn.execute(
        "insert into subscriptions(user_id,plan_code,status) values($1,'pro','active')", user_id
    )
    await conn.execute(
        "insert into credit_ledger(user_id,delta,reason) values($1,100,'subscription_grant')",
        user_id,
    )


async def produce(
    conn, root, *, creator, author, org_id=None, status="completed", video=b"rendered clip"
):
    """A campaign of `creator`, in an agency or their own workspace, and a video of `author`."""
    org = org_id or await conn.fetchval(
        "select id from organizations where kind='personal' and created_by=$1", creator
    )
    work = SimpleNamespace(org=org, author=author)
    work.client = await conn.fetchval(
        "insert into clients(org_id,name) values($1,'Sample') returning id", org
    )
    work.kit = await conn.fetchval(
        "insert into brand_kits(org_id,name) values($1,'Brand') returning id", org
    )
    work.campaign = await conn.fetchval(
        "insert into campaigns(user_id,org_id,client_id,name) values($1,$2,$3,'Launch') "
        "returning id",
        creator,
        org,
        work.client,
    )
    work.series = await conn.fetchval(
        "insert into clip_series(user_id,campaign_id) values($1,$2) returning id",
        author,
        work.campaign,
    )
    work.job = await conn.fetchval(
        """
        insert into jobs(user_id,campaign_id,series_id,series_position,source_url,
        target_clip_count,credits_estimated,status)
        values($1,$2,$3,0,'https://youtu.be/source00000',1,1,$4) returning id
        """,
        author,
        work.campaign,
        work.series,
        status,
    )
    work.key = f"clips/{author}/{work.job}/0.mp4"
    work.clip = await conn.fetchval(
        """
        insert into clips(user_id,job_id,idx,title,hook_text,start_seconds,end_seconds,
        rendered_duration_seconds,r2_key) values($1,$2,0,'A first clip','Listen',10,40,30,$3)
        returning id
        """,
        author,
        work.job,
        work.key,
    )
    (root / work.key).parent.mkdir(parents=True, exist_ok=True)
    (root / work.key).write_bytes(video)
    return work
