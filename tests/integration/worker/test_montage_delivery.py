"""SELECTION_METHOD=montage end to end on PostgreSQL, with fake models.

The scout names moments, each one is edited with its own structure, a refused
edit goes back with the reason, an unfaithful one is never rendered, a clip a
stranger did not love is edited once more, and the best clips are delivered
first. Media steps are mocked; no paid call is made.
"""

import json
from unittest.mock import AsyncMock

import pytest
from app.models import ArcSegmentSpec, StoryArc
from app.pipeline import runner
from app.pipeline.clip_review import ClipReview
from app.pipeline.editorial import USER_SUFFIX
from app.providers.base import LLMCallResult, ProviderError
from test_editorial_delivery import _job, _transcript, editorial_pipeline  # noqa: F401

pytestmark = pytest.mark.asyncio

WORDS = 6  # per sentence of _transcript(), 3 s each


def _moment(name, first, last, *, stop=8, kind="histoire"):
    return {"from": f"U{first:04d}", "to": f"U{last:04d}", "type": kind, "stop": stop,
            "question": name, "why": "On veut la fin."}


def _plan(first, last, *, trim=0, **tools):
    """Whole sentences, ``trim`` words short of the end."""
    return {"from": (first - 1) * WORDS, "to": last * WORDS - 1 - trim, "role": "x", **tools}


def _edit(title, start, *, hook="Il a tout perdu", gives_it_away=False):
    """The end at the beginning, on the ten sentences from ``start`` on: the
    answer is the last two words of the tenth."""
    end = start + 9
    return {
        "structure": "fin_au_debut", "title": title, "why": f"Why {title}", "hooks": [hook],
        "reflection": {"question": title},
        "reveal": {"from": end * WORDS - 2, "to": end * WORDS - 1},
        "plans": [
            _plan(end, end, trim=0 if gives_it_away else 2, hold=500, out="rewind",
                  zoom=[{"at": (end - 1) * WORDS + 2, "to": 1.15, "how": "punch"}]),
            _plan(start, start + 1), _plan(start + 3, start + 3), _plan(end, end),
        ],
    }


def _verdict(clip, *, verdict="faithful", meaning=True, alone=True, score=80, broken_join=""):
    return {"clip": clip, "hooks": [{"n": 1, "verdict": verdict}], "best_hook": 1,
            "labels_true": True, "keeps_meaning": meaning, "standalone": alone,
            "clean_joins": not broken_join, "broken_join": broken_join, "score": score,
            "reason": "x"}


class FakeModels:
    """Answers by prompt. The editor answers by moment, in the order given, and
    repeats its last answer; the check approves unless ``verdicts`` says otherwise for a clip with that word."""

    name = "openrouter"

    def __init__(self, moments, edits, verdicts=None):
        self.moments, self.edits, self.verdicts = moments, edits, verdicts or {}
        self.edit_requests, self.checked = [], []

    async def chat_json(self, *, model, system, user, max_tokens=4096, temperature=0.2,
                        reasoning_effort=None):
        request = json.loads(user.removesuffix(USER_SUFFIX))
        if system.startswith("Tu es le repéreur"):
            self.scouted = request
            payload = {"moments": self.moments}
        elif system.startswith("Tu es le monteur"):
            self.edit_requests.append(request)
            answers = self.edits[request["moment"]["question"]]
            payload = answers.pop(0) if len(answers) > 1 else answers[0]
            if isinstance(payload, Exception):
                raise payload
        elif system.startswith("Tu es directeur éditorial"):
            self.checked.append(request["clips"])
            # What each clip says, without the extract around it.
            montages = [block.split("  montage :")[1] for block in request["clips"].split("\n\n")]
            payload = {"reviews": [
                _verdict(n, **next((v for word, v in self.verdicts.items() if word in montage), {}))
                for n, montage in enumerate(montages, 1)
            ]}
        else:  # pragma: no cover - any other text call is a test failure
            raise AssertionError("unexpected text call")
        return LLMCallResult(payload=payload, tokens_in=1000, tokens_out=200, model=model)

    def requests_for(self, name):
        return [r for r in self.edit_requests if r["moment"]["question"] == name]


def _seen(score, **changes):
    """A stranger's review whose four marks are ``score``."""
    marks = dict.fromkeys(("stop", "stay", "end", "edit"), score)
    return ClipReview(**{
        "story": "s", "question": "q", "swipe_at": None, "swipe_why": "", "fix": "Coupe le milieu",
        "seconds": 14.0, "model": "viewer", **marks, **changes})


@pytest.fixture
def montage_pipeline(editorial_pipeline):  # noqa: F811
    settings = runner.get_settings().model_copy(update={"selection_method": "montage"})
    editorial_pipeline.monkeypatch.setattr(runner, "get_settings", lambda: settings)
    editorial_pipeline.settings = settings
    editorial_pipeline.reviews = []

    async def watch(ctx, out_clip, *, seconds, language, log_ctx):
        return editorial_pipeline.reviews.pop(0) if editorial_pipeline.reviews else None

    editorial_pipeline.monkeypatch.setattr(runner, "_review_montage", watch)
    return editorial_pipeline


async def _run(pool, account, pipeline, models, target, transcript=None):
    pipeline.monkeypatch.setattr(
        runner, "transcribe", AsyncMock(return_value=transcript or _transcript()))
    pipeline.monkeypatch.setattr(runner, "_provider_pair", lambda: (models, None))
    job_id = await _job(pool, account, target=target)
    await runner.run_job(pool, job_id)
    async with pool.acquire() as conn:
        job = await conn.fetchrow("select * from jobs where id = $1", job_id)
        clips = await conn.fetch("select * from clips where job_id = $1 order by idx", job_id)
    return job, clips


def _shots(render):
    return [(s.from_word_id, s.to_word_id) for s in render["prepared"].edl.shots]


async def test_a_clip_opens_on_its_end_and_the_best_one_is_delivered_first(
    db_pool, account, montage_pipeline
):
    models = FakeModels(
        moments=[_moment("Alpha", 1, 10, stop=9), _moment("Beta", 13, 22, stop=8),
                 _moment("Gamma", 25, 34, stop=7), _moment("Delta", 37, 46, stop=6),
                 _moment("Promo", 47, 48, stop=10, kind="promo")],
        edits={
            "Alpha": [_edit("Alpha", 1)],
            # Refused once: the opening said the answer. The reason goes back.
            "Beta": [_edit("Beta", 13, gives_it_away=True), _edit("Beta", 13)],
            "Gamma": [_edit("Gamma", 25)],
            "Delta": [_edit("Delta", 37, gives_it_away=True), {"plans": []}],
        },
        verdicts={"mot24x0": {"meaning": False, "score": 95}},  # Gamma bends the meaning
    )
    montage_pipeline.reviews += [_seen(8), _seen(9)]
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=2)
    assert job["status"] == "completed", job["error_message"]
    assert [c["title"] for c in clips] == ["Beta", "Alpha"]  # the stranger's order
    # The exact words, in the editor's order: the end first, cut before the answer.
    assert _shots(montage_pipeline.renders[0]) == [(54, 57), (0, 11), (18, 23), (54, 59)]
    assert len(montage_pipeline.renders) == 2
    second = models.requests_for("Beta")[1]
    assert "Coupe-le juste avant" in second["refuse_parce_que"]
    assert second["ton_montage_precedent"][0]["from"] == 126
    # Every moment of the batch was asked for another structure.
    first = [models.requests_for(n)[0] for n in ("Alpha", "Beta", "Gamma", "Delta")]
    assert len({r["structure_demandee"] for r in first}) == 4
    assert all(r["structure_demandee"] not in r["structures_des_autres_clips"] for r in first)
    assert models.scouted["episode"].startswith("U0001 [0.0-3.0] mot0x0")
    record = json.loads(clips[1]["segments"])[0]["montage"]
    assert record["method"] == "montage_v3" and record["structure"] == "fin_au_debut"
    assert record["plans"][0]["out"] == "rewind" and record["plans"][0]["hold_ms"] == 500
    assert record["review"]["score"] == 8 and record["retouched"] is False
    report = montage_pipeline.checkpoints["editorial"]["report"]
    assert {r["title"]: r["reason"] for r in report["rejected"]} == {
        "Gamma": "meaning_changed", "Delta": "edit:no_plans"}
    assert (report["clips"], report["renders"], report["retouches"]) == (2, 2, [])
    assert len(report["moments"]) == 5  # the promotion is on record, never edited
    assert not models.requests_for("Promo")


async def test_a_clip_that_did_not_hold_a_stranger_is_edited_again(
    db_pool, account, montage_pipeline
):
    shorter = _edit("Alpha", 1)
    shorter["plans"] = [shorter["plans"][0], _plan(3, 5), shorter["plans"][-1]]
    models = FakeModels(
        moments=[_moment("Alpha", 1, 10, stop=9), _moment("Beta", 13, 22)],
        edits={"Alpha": [_edit("Alpha", 1), shorter], "Beta": [_edit("Beta", 13)]},
    )
    montage_pipeline.reviews += [
        _seen(6, swipe_at=5.0, swipe_why="Trop long avant la réponse"), _seen(9), _seen(7)]
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=2)
    assert job["status"] == "completed", job["error_message"]
    again = models.requests_for("Alpha")[1]
    assert "Il serait parti à 5 s : Trop long avant la réponse" in again["retour_d_un_spectateur"]
    assert _shots(montage_pipeline.renders[2]) == [(54, 57), (12, 29), (54, 59)]
    record = json.loads(clips[1]["segments"])[0]["montage"]
    assert clips[1]["title"] == "Alpha" and record["retouched"] is True
    report = montage_pipeline.checkpoints["editorial"]["report"]
    assert [(r["title"], r["after"]) for r in report["retouches"]] == [("Alpha", 7)]
    assert report["retouches"][0]["before"] < 6


async def test_a_worse_second_edit_never_replaces_the_first(db_pool, account, montage_pipeline):
    models = FakeModels(
        moments=[_moment("Alpha", 1, 10)],
        edits={"Alpha": [_edit("Alpha", 1), _edit("Alpha", 1, hook="Un autre début")]},
    )
    montage_pipeline.reviews += [_seen(6), _seen(4)]
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=1)
    assert job["status"] == "completed", job["error_message"]
    assert clips[0]["hook_text"] == "Il a tout perdu" and len(montage_pipeline.renders) == 2
    assert json.loads(clips[0]["segments"])[0]["montage"]["review"]["score"] == 6


async def test_a_clip_the_check_dislikes_goes_back_to_the_editor_before_any_render(
    db_pool, account, montage_pipeline
):
    fixed = _edit("Alpha", 1)
    fixed["plans"][1] = _plan(5, 6)
    models = FakeModels(
        moments=[_moment("Alpha", 1, 10, stop=9), _moment("Beta", 13, 22)],
        edits={"Alpha": [_edit("Alpha", 1), fixed],
               "Beta": [_edit("Beta", 13), _edit("Beta", 13, hook="Rien de mieux")]},
        verdicts={
            # Only the first version of Alpha says "mot0x0".
            "mot0x0": {"broken_join": "« mot1x5 / mot3x0 »"},
            "mot12x0": {"alone": False},
        },
    )
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=1)
    assert job["status"] == "completed", job["error_message"]
    assert "« mot1x5 / mot3x0 »" in models.requests_for("Alpha")[1]["refuse_parce_que"]
    assert "ne comprend pas" in models.requests_for("Beta")[1]["refuse_parce_que"]
    assert len(models.checked) == 2                       # the batch, then what came back
    assert [c["title"] for c in clips] == ["Alpha"]
    assert _shots(montage_pipeline.renders[0]) == [(54, 57), (24, 35), (18, 23), (54, 59)]
    report = montage_pipeline.checkpoints["editorial"]["report"]
    assert report["corrected"] == 2 and report["renders"] == 1
    assert [r["reason"] for r in report["rejected"]] == ["not_standalone"]


async def test_nothing_that_breaks_later_loses_a_clip_already_rendered(
    db_pool, account, montage_pipeline
):
    """22 December: six good renders were thrown away by one failed retouch."""
    broke = RuntimeError("request blocked: budget exhausted")
    models = FakeModels(
        moments=[_moment("Alpha", 1, 10, stop=9)], edits={"Alpha": [_edit("Alpha", 1), broke]})
    montage_pipeline.reviews += [_seen(3)]
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=1)
    assert job["status"] == "completed", job["error_message"]
    assert [c["title"] for c in clips] == ["Alpha"]
    report = montage_pipeline.checkpoints["editorial"]["report"]
    assert report["rejected"][-1]["reason"] == "retouch:RuntimeError" and report["clips"] == 1

    # A second batch that breaks keeps what the first one rendered...
    models = FakeModels(
        moments=[_moment("Alpha", 1, 10, stop=9), _moment("Beta", 13, 22),
                 _moment("Gamma", 25, 34), _moment("Delta", 37, 46, stop=6),
                 _moment("Omega", 23, 24, stop=5)],
        edits={"Alpha": [_edit("Alpha", 1)], "Beta": [{"plans": []}], "Gamma": [{"plans": []}],
               "Delta": [{"plans": []}], "Omega": [broke]})
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=2)
    assert job["status"] == "completed", job["error_message"]
    assert [c["title"] for c in clips] == ["Alpha"]
    # ...and with nothing rendered, the job fails and the report still says why.
    models = FakeModels(moments=[_moment("Alpha", 1, 10)], edits={"Alpha": [broke]})
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=1)
    assert job["status"] == "failed" and clips == []
    assert montage_pipeline.checkpoints["editorial"]["report"]["moments"]


async def test_a_silence_heard_in_the_source_is_cut_out(db_pool, account, montage_pipeline):
    """The ASR counts 1.2 s of silence inside word 9; the sound knows better."""
    talk = _transcript()
    for word in talk.words[9:]:
        word.start += 1.2 if word is not talk.words[9] else 0.0
        word.end += 1.2
    for sentence in talk.sentences[1:]:
        sentence.start += 1.2 if sentence is not talk.sentences[1] else 0.0
        sentence.end += 1.2
    levels = [-20.0] * round(talk.words[-1].end * 100)
    levels[450:570] = [-80.0] * 120
    montage_pipeline.monkeypatch.setattr(runner, "sound_levels", AsyncMock(return_value=levels))
    models = FakeModels(moments=[_moment("Alpha", 1, 10)], edits={"Alpha": [_edit("Alpha", 1)]})
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=1, transcript=talk)
    assert job["status"] == "completed", job["error_message"]
    render, = montage_pipeline.renders
    assert _shots(render) == [(54, 57), (0, 8), (9, 11), (18, 23), (54, 59)]
    _, before, after, *_ = render["prepared"].edl.shots
    assert 4_450 <= before.source_out_ms <= 4_600 and 5_600 <= after.source_in_ms <= 5_700
    assert montage_pipeline.checkpoints["editorial"]["report"]["sound_read"] is True
    # The record of the montage is written once, not on every shot.
    rows = json.loads(clips[0]["segments"])
    assert "montage" in rows[0] and not any("montage" in row for row in rows[1:])


async def test_an_invented_hook_is_never_burned(db_pool, account, montage_pipeline):
    models = FakeModels(moments=[_moment("Alpha", 1, 10)], edits={"Alpha": [_edit("Alpha", 1)]},
                        verdicts={"mot0x0": {"verdict": "invented"}})
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=1)
    assert job["status"] == "completed", job["error_message"]
    assert montage_pipeline.renders[0]["hook_text"] is None and clips[0]["hook_text"] is None


async def test_weaker_moments_fill_what_the_first_batch_left_out(
    db_pool, account, montage_pipeline
):
    names = {"Alpha": 1, "Beta": 11, "Gamma": 21, "Delta": 31}
    models = FakeModels(
        moments=[_moment(name, start, start + 9, stop=9 - i)
                 for i, (name, start) in enumerate(names.items())],
        edits={name: [_edit(name, start)] for name, start in names.items()},
        verdicts={f"mot{names[name] - 1}x0": {"alone": False} for name in ("Alpha", "Beta",
                                                                           "Gamma")},
    )
    job, clips = await _run(db_pool, account, montage_pipeline, models, target=1)
    assert job["status"] == "completed", job["error_message"]
    assert [c["title"] for c in clips] == ["Delta"]
    report = montage_pipeline.checkpoints["editorial"]["report"]
    assert [b["moments"] for b in report["batches"]] == [3, 1]


async def test_a_failed_scouting_fails_the_job_with_its_own_code(
    db_pool, account, montage_pipeline
):
    class Down(FakeModels):
        async def chat_json(self, **kwargs):
            raise ProviderError("openrouter 503", kind="http", status_code=503)

    job, _ = await _run(db_pool, account, montage_pipeline, Down([], {}), target=2)
    assert (job["status"], job["error_code"]) == ("failed", "montage_scout_failed")


async def test_an_episode_without_a_moment_falls_back_to_the_legacy_selection(
    db_pool, account, montage_pipeline
):
    words = _transcript().words
    arc = StoryArc("Legacy", "continuous", [ArcSegmentSpec("single", 0.0, 14.95, " ".join(
        w.word for w in words if w.start < 14.95))], "Complete passage", 90, "low")
    montage_pipeline.monkeypatch.setattr(runner, "_run_simple_path", AsyncMock(return_value=[arc]))
    job, clips = await _run(
        db_pool, account, montage_pipeline, FakeModels([_moment("Bad", 40, 2)], {}), target=1)
    assert job["status"] == "completed", job["error_message"]
    assert [c["title"] for c in clips] == ["Legacy"]
