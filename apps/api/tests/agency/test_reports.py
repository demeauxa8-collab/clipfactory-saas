import json
import statistics

import pytest

from app.agency.reports import build_dashboard

from .helpers import headers

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("role", ["viewer", "editor", "admin", "owner", "foreign"])
async def test_report_and_dashboard_roles(api, accounts, library_data, role):
    for name in ("report", "dashboard"):
        r = await api.get(
            f"/campaigns/{library_data['campaign']}/{name}", headers=headers(accounts, role)
        )
        assert r.status_code == (404 if role == "foreign" else 200), r.text
        if role != "foreign" and name == "report":
            data = r.json()
            assert data["clips_total"] == 3 and len(data["clips"]) == 3
            assert all(c["rationale"] and c["compliance"]["status"] is None for c in data["clips"])


async def test_report_totals_refunds_decisions_and_dashboard(api, accounts, library_data, pool):
    h = headers(accounts)
    cid = str(library_data["campaign"])
    await api.put(
        "/campaigns/" + cid + "/brief",
        headers=h,
        json={"rules": {"max_duration_seconds": 60, "clip_count": 3}},
    )
    await api.post(
        "/library/clips/bulk",
        headers=h,
        json={
            "clip_ids": [str(library_data["clips"][0])],
            "workflow_status": "approved",
            "assignee_user_id": str(accounts["editor"]),
        },
    )
    r = await api.post("/review-links", headers=h, json={"campaign_id": cid})
    await api.post(
        f"/public/review/{r.json()['token']}/clips/{library_data['clips'][0]}",
        json={"reviewer_name": "Reviewer", "status": "approved"},
    )
    async with pool.acquire() as conn:
        for delta, reason in ((-10, "job_debit"), (3, "job_refund")):
            await conn.execute(
                "insert into credit_ledger(user_id,job_id,delta,reason) values($1,$2,$3,$4)",
                accounts["owner"],
                library_data["job"],
                delta,
                reason,
            )
        # Unrelated source credits must never appear in the report.
        await conn.execute(
            "insert into credit_ledger(user_id,delta,reason) values($1,100,'subscription_grant')",
            accounts["owner"],
        )
    report = (await api.get("/campaigns/" + cid + "/report", headers=h)).json()
    assert report["credits_consumed"] == 7
    assert sum(len(c["reviews"]) for c in report["clips"]) == 1
    assert all(c["compliance"]["status"] == "compliant" for c in report["clips"])
    response = await api.get("/campaigns/" + cid + "/dashboard", headers=h)
    assert response.status_code == 200, response.text
    dashboard = response.json()
    assert (
        dashboard["workflow_status"]["approved"] == 1 and dashboard["workflow_status"]["new"] == 2
    )
    assert (
        len(dashboard["produced_per_day"]) == 30
        and sum(d["count"] for d in dashboard["produced_per_day"]) == 3
    )
    assert dashboard["credits"]["credits_consumed"] == 7
    assert dashboard["sources"][0]["produced"] == 3 and dashboard["sources"][0]["approved"] == 1
    assert dashboard["compliance"]["counts"] == {
        "compliant": 3,
        "to_complete": 0,
        "non_compliant": 0,
    }
    assert (
        dashboard["approval_time"]["sample_count"] == 1
        and dashboard["approval_time"]["mean_seconds"] >= 0
    )
    assert (await api.get("/campaigns/" + cid + "/report?limit=1", headers=h)).json()["next_after"]


async def test_a_brief_does_not_condemn_the_campaign(api, accounts, library_data, pool):
    """A hashtag goes in the publication text, a number of clips is a matter of time."""
    h = headers(accounts)
    base = f"/campaigns/{library_data['campaign']}"
    async with pool.acquire() as conn:
        await conn.execute(
            "update clips set rendered_duration_seconds=90 where id=$1", library_data["clips"][2]
        )
    rules = {"required_hashtags": ["#sample"], "clip_count": 20, "max_duration_seconds": 60}
    await api.put(base + "/brief", headers=h, json={"rules": rules})

    async def compliance():
        return (await api.get(base + "/dashboard", headers=h)).json()["compliance"]

    assert await compliance() == {
        "brief_version": 1,
        "counts": {"compliant": 0, "to_complete": 2, "non_compliant": 1},
        "rates": {"compliant": 0, "to_complete": 2 / 3, "non_compliant": 1 / 3},
        "clips_kept": 3,
        "clips_expected": 20,
    }
    report = (await api.get(base + "/report", headers=h)).json()
    assert [report[key] for key in ("clips_total", "clips_kept", "clips_expected")] == [3, 3, 20]
    texts = {c["title"]: c["compliance"]["publication_text"] for c in report["clips"]}
    assert texts == {f"Clip {n}": f"Clip {n}\n#sample" for n in range(3)}

    # Setting a clip aside settles its breach.
    await api.post(
        "/library/clips/bulk",
        headers=h,
        json={"clip_ids": [str(library_data["clips"][2])], "workflow_status": "rejected"},
    )
    after = await compliance()
    assert after["counts"] == {"compliant": 0, "to_complete": 2, "non_compliant": 0}
    assert after["clips_kept"] == 2
    report = (await api.get(base + "/report", headers=h)).json()
    assert (report["clips_total"], report["clips_kept"]) == (3, 2)


async def test_empty_campaign_dashboard(api, accounts, pool):
    r = await api.post("/org-campaigns", headers=headers(accounts), json={"name": "Empty"})
    response = await api.get(
        "/campaigns/" + r.json()["id"] + "/dashboard", headers=headers(accounts)
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert sum(data["workflow_status"].values()) == 0
    assert data["approval_time"] == {"mean_seconds": None, "sample_count": 0}
    assert all(v is None for v in data["compliance"]["rates"].values())


async def test_dashboard_5000_clips_benchmark(pool, accounts, library_data):
    async with pool.acquire() as conn:
        await conn.execute("delete from clips where job_id=$1", library_data["job"])
        await conn.execute(
            """
            insert into clips(user_id,job_id,idx,title,hook_text,start_seconds,end_seconds,
            rendered_duration_seconds,score_total,rationale,r2_key,transcript_excerpt,segments,
            workflow_status,assignee_user_id)
            select $1,$2,n,'Campaign clip '||n,'A clear opening #sample',10,40,30,50+n%50,
            repeat('A specific, explained choice. ',4),'clips/benchmark/'||n||'.mp4',
            repeat('A stored excerpt from a synthetic source. ',8),
            $4::jsonb,
            'new',$3
            from generate_series(1,5000) n
            """,
            accounts["owner"],
            library_data["job"],
            accounts["editor"],
            json.dumps(
                [
                    {"start": 10, "end": 25, "transcript_excerpt": "A first verified sentence."},
                    {"start": 50, "end": 65, "transcript_excerpt": "A second verified sentence."},
                ]
            ),
        )
        await conn.execute(
            """update clips set workflow_status=case when idx%3=0 then 'approved'
            when idx%3=1 then 'new' else 'published' end where job_id=$1""",
            library_data["job"],
        )
        await conn.execute(
            """
            insert into clip_status_events(clip_id,old_status,new_status,author_user_id,
            created_at)
            select id,'new','approved',user_id,created_at+interval '2 hours' from clips where
            job_id=$1
            """,
            library_data["job"],
        )
        await conn.execute(
            """insert into campaign_briefs(org_id,campaign_id,version,rules,created_by)
            values($1,$2,1,$3::jsonb,$4)""",
            accounts["org_id"],
            library_data["campaign"],
            json.dumps(
                {
                    "min_duration_seconds": 20,
                    "max_duration_seconds": 60,
                    "formats": ["9:16"],
                    "required_hashtags": ["#sample"],
                    "forbidden_words": ["banned"],
                    "caption_style": "proof_clean",
                    "language": "fr",
                    "clip_count": 5000,
                }
            ),
            accounts["owner"],
        )
        await conn.execute("analyze clips")
        await conn.execute("analyze clip_status_events")
        runs = []
        for _ in range(5):
            result, timings = await build_dashboard(
                conn, library_data["campaign"], accounts["org_id"]
            )
            runs.append(timings)
        assert sum(result["workflow_status"].values()) == 5000
        assert sum(result["compliance"]["counts"].values()) == 5000
        assert result["approval_time"]["mean_seconds"] == 7200
        summary = {
            key: {
                "median_ms": round(statistics.median(r[key] for r in runs), 3),
                "max_ms": max(r[key] for r in runs),
            }
            for key in runs[0]
        }
        print(json.dumps(summary))
        # Guard against a change of order of magnitude, not a benchmark: shared CI
        # runners are slower than the target machine and one slow run is only noise.
        assert all(value["median_ms"] < 1500 for value in summary.values()), summary
