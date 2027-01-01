"""SELECTION_METHOD=v4 from the queue to the clips on PostgreSQL, with a scripted model.

The questions, the memory of the job, the credits and the rows are the real ones. The download, the
measures and the renders are mocked; no paid call is made.
"""

import asyncio
import json
import re
import sys
from contextvars import ContextVar
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app.models import Transcript
from app.pipeline import clip_store, corrections, job_artifacts, runner
from app.pipeline.clip_render import ClipRejected
from app.pipeline.ffmpeg import FFmpegError
from app.pipeline.tracks import looks, read_timeline
from app.pipeline.v4 import door, product, run
from app.providers.base import LLMCallResult, ProviderError
from boto3.exceptions import S3UploadFailedError
from botocore.exceptions import EndpointConnectionError
from test_runner_delivery import new_trial_account

# The invented episode and the careful editor of the unit tests.
sys.path.insert(0, str(Path(__file__).parents[3] / "apps/worker/tests"))
from test_v4_run import Distracted, M, Model, Paid, silent_about_o2  # noqa: E402

pytestmark = pytest.mark.asyncio

STEP = ContextVar("step", default="campaign")
PRICE = 0.01
PAGE = {"title": "Odile Marchetti raconte trois villages", "channel": "Les petits patrons"}
FOUND = {"people": [{"name": "Odile Marchetti", "role": "guest", "voice": ""}]}


class Door(door.Door):
    """The real one. It also tells the scripted model which question it is being asked."""

    async def editor(self, step, system, text, about):
        STEP.set(step.name)
        return await super().editor(step, system, text, about)


class Provider:
    name = "openrouter"

    def __init__(self):
        self.model, self.asked, self.answered, self.gone = Model(), [], [], ()

    async def think_json(self, *, model, system, user, **_):
        step = STEP.get()
        self.asked.append(step)
        if step in self.gone:
            raise ProviderError("away", kind="http", status_code=503)
        self.answered.append((step, user))
        payload = FOUND if step == "campaign" else getattr(self.model, step)(user)
        return LLMCallResult(
            payload=payload, tokens_in=900, tokens_out=100, model=model, cost_usd=PRICE
        )


@pytest.fixture
def studio(monkeypatch, tmp_path):
    settings = runner.get_settings().model_copy(
        update={"worker_tmp_dir": str(tmp_path), "selection_method": "v4"}
    )
    monkeypatch.setattr(runner, "get_settings", lambda: settings)
    monkeypatch.setattr(runner.analytics, "fire_and_forget", lambda coroutine: coroutine.close())
    monkeypatch.setattr(runner, "_provider_pair", lambda: (SimpleNamespace(name="openrouter"), None))
    monkeypatch.setattr(runner, "_validate_url", AsyncMock())

    async def download(url, workdir, *, max_minutes):
        path = Path(workdir) / "source.mp4"
        path.write_bytes(b"source fixture")
        return str(path)

    monkeypatch.setattr(runner, "yt_dlp_download", download)
    monkeypatch.setattr(runner, "fetch_page_info", AsyncMock(return_value=PAGE))
    monkeypatch.setattr(runner, "fetch_audience_heatmap", AsyncMock(return_value=None))
    monkeypatch.setattr(runner, "fetch_source_language", AsyncMock(return_value="fr"))
    monkeypatch.setattr(runner, "probe_duration_seconds", AsyncMock(return_value=150.0))
    transcribe = AsyncMock(return_value=M.transcript)
    monkeypatch.setattr(runner, "transcribe", transcribe)
    monkeypatch.setattr(runner, "look_ahead", AsyncMock(return_value={"shots": []}))

    here = SimpleNamespace(
        provider=Provider(), transcribe=transcribe, renders=[], looks=[],
        refuses=lambda clip: False,
        steps=[], stored={}, checkpoints={}, folder=tmp_path, monkeypatch=monkeypatch,
    )
    monkeypatch.setattr(runner, "OpenRouterProvider", lambda **_: here.provider)
    monkeypatch.setattr(product, "Door", partial(Door, waits=()))
    monkeypatch.setattr(product, "read_episode", AsyncMock(return_value=(M, [])))

    async def render(*, timeline, source, out_path, source_sha256, extra_manifest):
        here.renders.append(extra_manifest["editor"]["name"])
        here.looks.append(read_timeline(timeline).look)
        if here.refuses(here.renders[-1]):
            raise ClipRejected("render_qc:test")
        Path(out_path).write_bytes(b"clip " + here.renders[-1].encode())
        manifest = Path(out_path).with_suffix(".manifest.json")
        manifest.write_text("{}")
        return SimpleNamespace(rendered_duration_seconds=30.0, manifest_path=str(manifest))

    async def preview(clip, marked):
        Path(marked).write_bytes(b"marked " + Path(clip).read_bytes())

    def store(path, key, *_):
        here.stored[key] = Path(path).read_bytes()
        return len(here.stored[key])

    async def checkpoint(ctx, stage, payload):
        here.checkpoints[stage] = json.loads(json.dumps(payload))

    status = runner._set_status

    async def follow(*args, **kwargs):
        here.steps.append((kwargs["status"], kwargs["current_step"]))
        await status(*args, **kwargs)

    monkeypatch.setattr(product, "render_timeline_candidate", render)
    monkeypatch.setattr(product, "render_trial_preview", preview)
    monkeypatch.setattr(clip_store, "upload_file", store)
    monkeypatch.setattr(job_artifacts, "upload_file", store)
    monkeypatch.setattr(runner, "checkpoint_job", checkpoint)
    monkeypatch.setattr(runner, "_set_status", follow)
    return here


async def new_job(pool, account, clips=2):
    return str(
        await pool.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                                 credits_estimated)
               values ($1, $2, 'https://youtu.be/abcdefghijk', $3, 1) returning id""",
            *account,
            clips,
        )
    )


async def result(pool, job_id):
    job = await pool.fetchrow("select * from jobs where id = $1", job_id)
    clips = await pool.fetch("select * from clips where job_id = $1 order by idx", job_id)
    return job, clips, [json.loads(clip["versions"]) for clip in clips]


async def credits(pool):
    return await pool.fetchval("select sum(delta) from credit_ledger")


async def test_a_video_becomes_clips_in_two_versions(db_pool, account, studio):
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) is None
    job, clips, versions = await result(db_pool, job_id)
    assert job["status"] == "completed" and job["credits_charged"] == 2
    assert await credits(db_pool) == 8
    assert [clip["idx"] for clip in clips] == [0, 1]
    assert [len(both) for both in versions] == [2, 2] and len(studio.renders) == 4
    for clip, (first, second) in zip(clips, versions, strict=True):
        # the row is the first version, and nobody has chosen yet
        assert clip["chosen_version"] is None and clip["version_chosen_at"] is None
        assert (clip["r2_key"], clip["hook_text"]) == (first["r2_key"], first["hook_text"])
        assert json.loads(clip["segments"]) == first["segments"]
        assert float(clip["duration_seconds"]) == pytest.approx(30.0)
        assert clip["title"] and 0 < clip["score_total"] < 100
        # they begin on other words, and each has its own file
        assert first["segments"][0]["start"] != second["segments"][0]["start"]
        assert first["opens_on"] != second["opens_on"]
        assert studio.stored[first["r2_key"]] != studio.stored[second["r2_key"]]
        assert [first["preview_r2_key"], second["preview_r2_key"]] == [None, None]
        roles = [part["role"] for part in first["segments"]]
        assert roles[0] == "setup" and roles[-1] == "payoff" and set(roles[1:-1]) <= {"transition"}
        starts = [part["at"] for part in first["segments"]]
        assert starts[0] == 0 and starts == sorted(set(starts))


@pytest.mark.parametrize("chosen", [None, *looks.LOOKS])
async def test_both_versions_are_written_in_the_look_its_owner_chose(
    db_pool, account, studio, chosen
):
    """Without one, as in a video sent before there was a choice, in the default look."""
    job_id = await new_job(db_pool, account)
    if chosen:
        await db_pool.execute("update jobs set look = $2 where id = $1", job_id, chosen)
    assert await runner.run_job(db_pool, job_id) is None
    _, _, versions = await result(db_pool, job_id)
    assert [len(both) for both in versions] == [2, 2]
    assert studio.looks == [chosen or looks.DEFAULT] * 4


async def test_only_an_account_that_may_correct_keeps_the_rushes_and_the_words_of_its_clips(
    db_pool, account, studio
):
    async def kept(delivered, *, timeline, source):
        assert Path(source).read_bytes() == b"source fixture"
        rushes = Path(delivered.manifest_path).with_name("kept.mp4")
        if len(studio.renders) == 2:
            raise FFmpegError("the rushes cannot be kept: No space left on device")
        rushes.write_bytes(b"rushes")
        return str(rushes)

    studio.monkeypatch.setattr(corrections, "keep_rushes", kept)
    studio.monkeypatch.setattr(corrections, "upload_file", clip_store.upload_file)
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) is None
    assert await db_pool.fetchval("select count(*) from clip_words") == 0
    assert not any(key.startswith("rushes/") for key in studio.stored)

    studio.renders.clear()
    settings = corrections.get_settings().model_copy(
        update={"corrections_for": f"{uuid4()}, {account[0]}"})
    studio.monkeypatch.setattr(corrections, "get_settings", lambda: settings)
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) is None
    _, clips, versions = await result(db_pool, job_id)
    rows = await db_pool.fetch(
        """select w.*, c.idx from clip_words w join clips c on c.id = w.clip_id
            order by c.idx, w.version""")
    # the version whose rushes could not be kept is delivered like the others
    assert [len(both) for both in versions] == [2, 2]
    assert [(row["idx"], row["version"]) for row in rows] == [(0, 1), (1, 1), (1, 2)]
    for row in rows:
        film = versions[row["idx"]][row["version"] - 1]
        assert row["clip_id"] == clips[row["idx"]]["id"] and row["user_id"] == account[0]
        assert studio.stored[row["rushes_key"]] == b"rushes"
        assert row["manifest_key"] == film["r2_key"].replace(".mp4", ".manifest.json")
        assert row["manifest_key"] in studio.stored
        words = json.loads(row["words"])
        assert " ".join(w["text"] for w in words if w["kind"] == "title") == film["hook_text"]
        said = " ".join(w["text"] for w in words if w["kind"] == "said")
        heard = re.sub(r"\| |\([\d,]+ s de silence\) ?", "", film["transcript_excerpt"])
        assert said == heard.strip()


BRIEF = "Clips: 20 s max\nNever talk about a boss\nTag #TideHouse\nPost on TikTok"
READ = {"regles": [
    {"brief": "20 s max", "genre": "duree", "min": None, "max": 20},
    {"brief": "Never talk about a boss", "genre": "clip"},
    {"brief": "Tag #TideHouse", "genre": "tags", "mots": ["#TideHouse"]},
    {"brief": "Post on TikTok", "genre": "toi"},
]}


async def new_clipper(pool, account, studio, *, read):
    studio.provider.model = Paid()
    studio.provider.model.read_rules = read
    job_id = await new_job(pool, account, clips=3)
    await pool.execute("update jobs set posting_brief = $2 where id = $1", job_id, BRIEF)
    return job_id


async def test_a_clip_made_for_a_campaign_says_what_it_does_of_each_rule(
    db_pool, account, studio
):
    job_id = await new_clipper(db_pool, account, studio, read=lambda text: READ)
    assert await runner.run_job(db_pool, job_id) is None
    job, _, versions = await result(db_pool, job_id)
    assert [(rule["brief"], rule["kind"]) for rule in json.loads(job["posting_rules"])] == [
        ("20 s max", "length"), ("Never talk about a boss", "clip"),
        ("Tag #TideHouse", "tags"), ("Post on TikTok", "yours"),
    ]
    asked = [json.loads(user) for step, user in studio.provider.answered if step == "read_rules"]
    assert asked == [{"brief": BRIEF}]
    for step, user in studio.provider.answered:  # the editor knows them all along
        if step in {"scout", "plain", "ideas", "opening", "cut", "title", "dress"}:
            assert "20 s max" in user and "a boss" in user and "#TideHouse" not in user, step
    clips = [version for both in versions for version in both]
    assert len(clips) == 6 and {json.dumps(clip["checks"][1]["words"]) for clip in clips} == {
        "[]", '["patron"]'}
    for clip in clips:
        length, boss, tags, post = clip["checks"]
        assert length == {
            "brief": "20 s max", "kind": "length", "verdict": "broken", "seconds": 30}
        assert boss["verdict"] == ("broken" if boss["words"] else "kept")
        assert (tags["verdict"], tags["words"]) == ("yours", ["#TideHouse"])
        assert post["verdict"] == "yours"


async def test_a_brief_nobody_could_read_costs_no_clip(db_pool, account, studio):
    job_id = await new_clipper(db_pool, account, studio, read=lambda text: {"sorry": "no"})
    assert await runner.run_job(db_pool, job_id) is None
    job, _, versions = await result(db_pool, job_id)
    assert (job["status"], job["posting_rules"], len(versions)) == ("completed", None, 3)
    assert [step for step, _ in studio.provider.answered].count("read_rules") == 2
    assert not any(version["checks"] for both in versions for version in both)


async def test_the_worker_writes_every_look_an_owner_can_choose(db_pool):
    rule = await db_pool.fetchval(
        "select pg_get_constraintdef(oid) from pg_constraint where conname = 'jobs_look_known'"
    )
    assert re.findall(r"'(\w+)'", rule) == list(looks.LOOKS)


async def test_its_owner_follows_the_work_and_the_report_says_what_it_cost(
    db_pool, account, studio
):
    job_id = await new_job(db_pool, account)
    await runner.run_job(db_pool, job_id)
    parts = ("watch", "research", "read", "write", "fight", "tell", "present")
    assert [step for step in studio.steps if step[0] != "downloading"] == [
        ("transcribing", "transcribe"),
        *(("analyzing", f"edit_{part}") for part in parts),
        ("rendering", "render"),
    ]
    job, _, _ = await result(db_pool, job_id)
    asked = len(studio.provider.asked)
    heard = round(3 * runner.get_settings().cost_transcribe_cents_per_min)
    assert job["total_cost_estimate_cents"] == heard + round(100 * PRICE * asked)
    assert job["analysis_tokens"] == 1000 * asked
    report = studio.checkpoints["editorial"]["report"]
    assert report["method"] == "v4" and report["campaign"]["people"][0]["name"] == "Odile Marchetti"
    assert {"scripts", "duels", "chosen", "titles"} <= set(report["papers"])
    assert not any(name.startswith("timeline/") for name in report["papers"])
    assert not (studio.folder / job_id).exists(), "nothing of a finished video stays on the disk"


async def test_an_interrupted_video_starts_again_without_buying_anything_twice(
    db_pool, account, studio
):
    job_id = await new_job(db_pool, account)
    rendering, delivered = product.render_timeline_candidate, asyncio.Event()

    async def stops(**kwargs):
        if len(studio.renders) == 2:  # the first clip is saved
            delivered.set()
            await asyncio.Event().wait()
        return await rendering(**kwargs)

    studio.monkeypatch.setattr(product, "render_timeline_candidate", stops)
    task = asyncio.create_task(runner.run_job(db_pool, job_id))
    reached = asyncio.create_task(delivered.wait())
    await asyncio.wait({task, reached}, return_when=asyncio.FIRST_COMPLETED)
    assert delivered.is_set(), "the video ended before its first clip"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    job, before, _ = await result(db_pool, job_id)
    assert (job["status"], len(before)) == ("queued", 1)
    assert (studio.folder / job_id / "memory").is_dir()

    asked, spent = len(studio.provider.asked), PRICE * len(studio.provider.asked)
    studio.monkeypatch.setattr(product, "render_timeline_candidate", rendering)
    # the page changes its numbers all day long: the job keeps the one it began with
    studio.monkeypatch.setattr(
        runner, "fetch_page_info", AsyncMock(return_value={**PAGE, "channel_follower_count": 9})
    )
    assert await runner.run_job(db_pool, job_id) is None
    job, after, versions = await result(db_pool, job_id)
    assert len(studio.provider.asked) == asked and studio.transcribe.await_count == 1
    assert job["status"] == "completed" and job["total_cost_estimate_cents"] >= round(100 * spent)
    assert [clip["id"] for clip in after][:1] == [before[0]["id"]]
    assert [len(both) for both in versions] == [2, 2] and len(set(studio.renders)) == 4
    assert await credits(db_pool) == 8
    assert not (studio.folder / job_id).exists()


@pytest.mark.parametrize("step", ["campaign", "split", "opening", "title", "pick", "dress"])
async def test_models_that_went_away_put_the_video_back_in_the_queue(
    db_pool, account, studio, step
):
    """At any moment: a clip never goes out without its text or its second version for it."""
    studio.provider.gone = (step,)
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) == "provider_unavailable"
    job, clips, _ = await result(db_pool, job_id)
    assert (job["status"], clips) == ("queued", []) and await credits(db_pool) == 10
    studio.provider.gone = ()
    assert await runner.run_job(db_pool, job_id) is None
    answered = studio.provider.answered
    assert len(set(answered)) == len(answered), "what was answered stays answered"
    _, clips, _ = await result(db_pool, job_id)
    assert [len(json.loads(clip["versions"])) for clip in clips] == [2, 2]
    assert all(clip["hook_text"] for clip in clips)


@pytest.mark.parametrize(
    "refusal",
    [EndpointConnectionError(endpoint_url="https://storage.test"), S3UploadFailedError("SlowDown")],
    ids=["nobody answers", "the file is refused"],
)
async def test_a_storage_that_takes_nothing_puts_the_video_back_in_the_queue(
    db_pool, account, studio, refusal
):
    """The clips are made: only their files are sent again, and nothing is bought twice."""
    store, videos = clip_store.upload_file, []

    def refuses(path, key, *rest):
        videos.append(key)
        if len(videos) > 4:  # the first clip is saved, its two versions with their manifests
            raise refusal
        return store(path, key, *rest)

    studio.monkeypatch.setattr(clip_store, "upload_file", refuses)
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) == "internal_error"
    job, clips, _ = await result(db_pool, job_id)
    assert (job["status"], job["retry_count"], len(clips)) == ("queued", 1, 1)
    asked = len(studio.provider.asked)
    studio.monkeypatch.setattr(clip_store, "upload_file", store)
    assert await runner.run_job(db_pool, job_id) is None
    job, clips, versions = await result(db_pool, job_id)
    assert (job["status"], [len(both) for both in versions]) == ("completed", [2, 2])
    assert len(studio.provider.asked) == asked and await credits(db_pool) == 8


async def test_a_database_that_is_gone_at_the_end_does_not_cost_the_memory(
    db_pool, account, studio
):
    """Nobody could write that the video goes on: it does, once its attempt is given up."""
    end = runner._end_attempt
    studio.provider.gone = ("dress",)
    studio.monkeypatch.setattr(runner, "_end_attempt", AsyncMock(side_effect=ConnectionRefusedError))
    job_id = await new_job(db_pool, account)
    with pytest.raises(ConnectionRefusedError):
        await runner.run_job(db_pool, job_id)
    assert (studio.folder / job_id / "memory").is_dir()
    await db_pool.execute("update jobs set status = 'queued', worker_id = null")
    studio.monkeypatch.setattr(runner, "_end_attempt", end)
    studio.provider.gone = ()
    assert await runner.run_job(db_pool, job_id) is None
    answered = studio.provider.answered
    assert len(set(answered)) == len(answered) and studio.transcribe.await_count == 1
    assert not (studio.folder / job_id).exists()


async def test_a_version_that_cannot_be_rendered_only_costs_itself(db_pool, account, studio):
    seen = {}

    def refuses(name):
        story = name.rpartition("-")[0]
        seen.setdefault(story, []).append(name)
        return len(seen[story]) == 1  # the first version of every story

    studio.refuses = refuses
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) is None
    _, clips, versions = await result(db_pool, job_id)
    assert [len(kept) for kept in versions] == [1, 1]
    assert all(clip["r2_key"] == kept[0]["r2_key"] for clip, kept in zip(clips, versions, strict=True))
    outcomes = studio.checkpoints["render_outcomes"]["outcomes"]
    assert [list(outcome["refused"].values()) for outcome in outcomes] == [["render_qc:test"]] * 2


async def test_the_rushes_follow_the_version_that_was_delivered(db_pool, account, studio):
    async def kept(delivered, *, timeline, source):
        rushes = Path(delivered.manifest_path).with_name("kept.mp4")
        rushes.write_bytes(b"rushes")
        return str(rushes)

    first = []
    studio.refuses = lambda name: not first and not first.append(name)
    studio.monkeypatch.setattr(corrections, "keep_rushes", kept)
    studio.monkeypatch.setattr(corrections, "upload_file", clip_store.upload_file)
    settings = corrections.get_settings().model_copy(update={"corrections_for": "everyone"})
    studio.monkeypatch.setattr(corrections, "get_settings", lambda: settings)
    job_id = await new_job(db_pool, account, clips=1)
    assert await runner.run_job(db_pool, job_id) is None
    _, _, ((film,),) = await result(db_pool, job_id)
    row = await db_pool.fetchrow("select * from clip_words")
    assert row["version"] == 1  # the only one its owner sees
    assert row["manifest_key"] == film["r2_key"].replace(".mp4", ".manifest.json")


async def test_a_version_whose_text_nobody_checked_is_delivered_without_one(
    db_pool, account, studio
):
    studio.provider.model = Distracted(silent_about_o2, times=9)
    job_id = await new_job(db_pool, account, clips=1)
    assert await runner.run_job(db_pool, job_id) is None
    job, (clip,), (both,) = await result(db_pool, job_id)
    assert job["status"] == "completed" and clip["hook_text"] == both[0]["hook_text"]
    texts = {name[-2:]: v["hook_text"] for name, v in zip(studio.renders, both, strict=True)}
    others = {name[-2:]: v["other_texts"] for name, v in zip(studio.renders, both, strict=True)}
    assert texts["o1"] and others["o1"] and (texts["o2"], others["o2"]) == (None, [])
    # the reader was asked again once, and the video knows what it cost
    assert studio.provider.asked.count("pick") == 2
    assert job["analysis_tokens"] == 1000 * len(studio.provider.asked)


@pytest.mark.parametrize("why", ["refused", "ours"])
async def test_a_video_nobody_could_render_is_refunded(db_pool, account, studio, why):
    async def broken(**_):
        raise ClipRejected("render_qc:test") if why == "refused" else KeyError("a case nobody met")

    studio.monkeypatch.setattr(product, "render_timeline_candidate", broken)
    job_id = await new_job(db_pool, account)
    code = "render_qc_failed" if why == "refused" else "internal_error"
    assert await runner.run_job(db_pool, job_id) == code
    job, clips, _ = await result(db_pool, job_id)
    assert (job["status"], clips) == ("failed", []) and await credits(db_pool) == 10


async def test_a_video_where_no_scene_stands_alone_is_refunded_and_says_so(
    db_pool, account, studio
):
    studio.monkeypatch.setattr(product, "edit", AsyncMock(side_effect=run.NothingToEdit("none")))
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) == "no_clips_selected"
    job, _, _ = await result(db_pool, job_id)
    assert (job["status"], job["failed_step"]) == ("failed", "edit")
    assert await credits(db_pool) == 10


async def test_on_the_trial_every_version_is_watched_marked(db_pool, studio):
    owner = await new_trial_account(db_pool, clips=1)
    job_id = await new_job(db_pool, owner)
    assert await runner.run_job(db_pool, job_id) is None
    _, clips, versions = await result(db_pool, job_id)
    assert len(clips) == 1 and clips[0]["preview_r2_key"] == versions[0][0]["preview_r2_key"]
    for version in versions[0]:
        assert version["preview_r2_key"].endswith(".preview.mp4")
        clean = studio.stored[version["r2_key"]]
        assert studio.stored[version["preview_r2_key"]] == b"marked " + clean


async def test_the_picture_is_looked_at_while_the_words_are_written_down(
    db_pool, account, studio
):
    looking = asyncio.Event()

    async def look(source, *, workdir):
        looking.set()
        assert Path(source).is_file()
        return {"kept in": str(workdir)}

    async def listen(*_, **__):
        await asyncio.wait_for(looking.wait(), 5)
        return M.transcript

    studio.monkeypatch.setattr(runner, "look_ahead", look)
    studio.monkeypatch.setattr(runner, "transcribe", listen)
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) is None
    seen = product.read_episode.await_args.kwargs["seen"]
    assert seen.result() == {"kept in": str(studio.folder / job_id / "memory")}


async def test_nobody_goes_on_looking_at_a_video_that_is_given_up(db_pool, account, studio):
    stopped = []

    async def look(source, *, workdir):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            stopped.append(Path(source).is_file())
            raise

    async def nothing_heard(*_, **__):
        await asyncio.sleep(0)
        return Transcript("", [])

    studio.monkeypatch.setattr(runner, "look_ahead", look)
    studio.monkeypatch.setattr(runner, "transcribe", nothing_heard)
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) == "no_speech"
    assert stopped == [True], "it stops before its folder is taken away"
    assert not (studio.folder / job_id).exists()


async def test_a_measure_that_failed_once_is_taken_again(db_pool, account, studio):
    measure = AsyncMock(side_effect=[RuntimeError("the face tool failed"), (M, [])])
    studio.monkeypatch.setattr(product, "read_episode", measure)
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) is None
    _, clips, _ = await result(db_pool, job_id)
    assert len(clips) == 2
    first, second = measure.await_args_list
    assert first.kwargs["seen"] and "seen" not in second.kwargs, "nothing is left of the first look"


async def test_a_video_that_cannot_be_measured_is_never_edited_blind(db_pool, account, studio):
    measure = AsyncMock(side_effect=RuntimeError("the face tool failed"))
    studio.monkeypatch.setattr(product, "read_episode", measure)
    older = AsyncMock()
    studio.monkeypatch.setattr(runner, "_run_simple_path", older)
    before = await credits(db_pool)
    job_id = await new_job(db_pool, account)
    assert await runner.run_job(db_pool, job_id) == "internal_error"
    job, clips, _ = await result(db_pool, job_id)
    assert (job["status"], clips) == ("failed", [])
    assert await credits(db_pool) == before
    assert measure.await_count == 2 and studio.provider.asked == []
    older.assert_not_awaited()


async def test_a_version_that_does_not_exist_cannot_be_chosen(db_pool, account, studio):
    job_id = await new_job(db_pool, account, clips=1)
    await runner.run_job(db_pool, job_id)
    _, (clip,), _ = await result(db_pool, job_id)
    choose = "update clips set chosen_version = $2 where id = $1"
    await db_pool.execute(choose, clip["id"], 2)
    for missing in (0, 3):
        with pytest.raises(Exception, match="clips_chosen_version_exists"):
            await db_pool.execute(choose, clip["id"], missing)
