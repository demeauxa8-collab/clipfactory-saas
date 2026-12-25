"""Each video has its campaign: named after its page, looked up by an agent, put right by its owner
and read again for the next one. PostgreSQL is real, the models and the renders are scripted."""

import json

import pytest
from app.pipeline import runner
from test_v4_delivery import FOUND, M, PAGE, new_job, product, studio  # noqa: F401

pytestmark = pytest.mark.asyncio

LINK = "https://www.youtube.com/watch?v={}"
RIGHT = {
    "audience": "Les patrons de deux personnes.",
    "people": [{"name": "Odile Marchetti", "role": "guest", "voice": "",
                "known_for": "Trois boulangeries.", "facts": [{"says": "Elle a tout vendu."}]}],
    "stars": ["Odile Marchetti"],
}


@pytest.fixture
def send(db_pool, account, studio):  # noqa: F811
    """One video from the queue to its clips, in the campaign made for it unless another is given."""

    async def send(video, campaign=None, page=None, run=True):
        if campaign is None:
            campaign = await db_pool.fetchval(
                "insert into campaigns (user_id, name, origin) values ($1, $2, 'video') returning id",
                account[0], f"youtu.be/{video}",
            )
        studio.monkeypatch.setattr(runner, "fetch_page_info", _page(PAGE if page is None else page))
        job_id = await new_job(db_pool, (account[0], campaign), clips=1)
        await db_pool.execute(
            "update jobs set source_url = $2 where id = $1", job_id, LINK.format(video)
        )
        if run:
            assert await runner.run_job(db_pool, job_id) is None
        return job_id, campaign

    return send


def _page(info):
    async def read(url, workdir):
        return info

    return read


async def name(pool, campaign):
    return await pool.fetchval("select name from campaigns where id = $1", campaign)


def asked_to_the_researcher(studio):  # noqa: F811
    question = [user for step, user in studio.provider.answered if step == "campaign"][-1]
    return json.loads(question[: question.rindex("}") + 1])


async def test_the_campaign_of_a_video_takes_its_title(db_pool, send):
    job_id, campaign = await send("aaaaaaaaaaa")
    job = await db_pool.fetchrow("select * from jobs where id = $1", job_id)
    assert (job["source_title"], job["source_channel"]) == (PAGE["title"], PAGE["channel"])
    assert await name(db_pool, campaign) == PAGE["title"]
    kept = json.loads(job["dossier"])
    assert [person["name"] for person in kept["people"]] == ["Odile Marchetti"]


async def test_a_long_title_is_cut_between_two_words(db_pool, send):
    title = "Elle a ouvert trois boulangeries dans trois villages, et la troisième a failli la ruiner"
    _, campaign = await send("aaaaaaaaaaa", page={**PAGE, "title": title})
    short = await name(db_pool, campaign)
    assert len(short) <= 80 and title.startswith(short.removesuffix("…")) and short.endswith("…")
    whole = "無" * 95
    _, campaign = await send("bbbbbbbbbbb", page={**PAGE, "title": whole})
    assert await name(db_pool, campaign) == whole[:79] + "…"


async def test_a_second_video_does_not_rename_the_campaign(db_pool, send):
    _, campaign = await send("aaaaaaaaaaa")
    await send("bbbbbbbbbbb", campaign, page={**PAGE, "title": "Une autre histoire d'Odile Marchetti"})
    assert await name(db_pool, campaign) == PAGE["title"]


@pytest.mark.parametrize("origin", ["owner", "video"])
async def test_a_name_its_owner_wrote_is_theirs(db_pool, account, send, origin):
    campaign = await db_pool.fetchval(
        "insert into campaigns (user_id, name, origin) values ($1, 'youtu.be/x', $2) returning id",
        account[0], origin,
    )
    await db_pool.execute("update campaigns set name = 'Mes patrons' where id = $1", campaign)
    await send("aaaaaaaaaaa", campaign)
    assert await name(db_pool, campaign) == "Mes patrons"


async def test_only_a_name_its_owner_wrote_is_part_of_the_brief(db_pool, account, send, studio):  # noqa: F811
    await send("aaaaaaaaaaa")
    assert asked_to_the_researcher(studio)["fiche_du_client"] == {}
    await send("bbbbbbbbbbb", campaign=account[1])
    assert asked_to_the_researcher(studio)["fiche_du_client"] == {"name": "Test campaign"}


async def test_a_page_nobody_could_read_leaves_the_link(db_pool, send):
    job_id, campaign = await send("aaaaaaaaaaa", page={})
    assert await name(db_pool, campaign) == "youtu.be/aaaaaaaaaaa"
    assert await db_pool.fetchval("select source_title from jobs where id = $1", job_id) is None


async def corrected(pool, job_id):
    await pool.execute(
        "update jobs set dossier_by_owner = $2 where id = $1", job_id, json.dumps(RIGHT)
    )


async def test_the_next_video_of_the_channel_starts_from_what_its_owner_put_right(
    db_pool, send, studio  # noqa: F811
):
    first, _ = await send("aaaaaaaaaaa")
    assert "deja_su" not in asked_to_the_researcher(studio)
    await corrected(db_pool, first)
    await send("bbbbbbbbbbb")
    known = asked_to_the_researcher(studio)["deja_su"]
    assert known["audience"] == RIGHT["audience"]
    assert known["people"][0]["facts"] == [{"says": "Elle a tout vendu.", "source": "owner"}]


async def test_the_video_of_another_channel_starts_from_nothing(db_pool, send, studio):  # noqa: F811
    await send("aaaaaaaaaaa")
    await send("bbbbbbbbbbb", page={**PAGE, "channel": "Une autre chaîne"})
    assert "deja_su" not in asked_to_the_researcher(studio)


async def test_the_dossiers_of_another_account_are_never_read(db_pool, account, send, studio):  # noqa: F811
    first, _ = await send("aaaaaaaaaaa")
    stranger = await db_pool.fetchval(
        "insert into auth.users (id, email) values (gen_random_uuid(), 'other@example.com') returning id"
    )
    await db_pool.execute("update jobs set user_id = $2 where id = $1", first, stranger)
    await send("aaaaaaaaaaa")
    assert "deja_su" not in asked_to_the_researcher(studio)


async def test_a_video_done_again_keeps_what_its_owner_put_right(db_pool, send, studio):  # noqa: F811
    first, campaign = await send("aaaaaaaaaaa")
    await corrected(db_pool, first)
    again, _ = await send("aaaaaaaaaaa", campaign)
    kept = json.loads(await db_pool.fetchval("select dossier from jobs where id = $1", again))
    assert (kept["audience"], kept["stars"]) == (RIGHT["audience"], RIGHT["stars"])
    assert kept["people"][0]["facts"] == [{"says": "Elle a tout vendu.", "source": "owner"}]


async def test_an_attempt_that_starts_again_asks_the_same_question(db_pool, send, studio):  # noqa: F811
    """What another video found in the meantime would be another question, paid once more."""
    real = product.edit

    async def stopped(*args, **kwargs):
        raise RuntimeError("no power")

    studio.monkeypatch.setattr(product, "edit", stopped)
    job_id, _ = await send("aaaaaaaaaaa", run=False)
    memory = product.JobMemory.forget
    studio.monkeypatch.setattr(product.JobMemory, "forget", lambda self: None)
    assert await runner.run_job(db_pool, job_id) == "internal_error"
    studio.monkeypatch.setattr(product.JobMemory, "forget", memory)
    studio.monkeypatch.setattr(product, "edit", real)
    await send("bbbbbbbbbbb")
    asked = studio.provider.asked.count("campaign")
    await db_pool.execute(
        "update jobs set status = 'queued', worker_id = null, finished_at = null where id = $1", job_id
    )
    assert await runner.run_job(db_pool, job_id) is None
    assert studio.provider.asked.count("campaign") == asked


async def test_a_dossier_of_another_version_is_looked_up_again(db_pool, send, studio):  # noqa: F811
    first, _ = await send("aaaaaaaaaaa")
    await db_pool.execute("update jobs set dossier = '{\"who\": []}' where id = $1", first)
    job_id, _ = await send("bbbbbbbbbbb")
    assert "deja_su" not in asked_to_the_researcher(studio)
    assert FOUND["people"][0]["name"] in await db_pool.fetchval(
        "select dossier::text from jobs where id = $1", job_id
    )
