"""The editorial check: strict reviews, honest hooks, true labels. No paid call."""

import json

import pytest
from montage_story import EPISODE, talk

from app.pipeline import montage_check as check
from app.pipeline.editorial import USER_SUFFIX
from app.pipeline.moment_scout import Moment
from app.pipeline.montage_editor import parse_edit
from app.pipeline.phrases import punctuation_marks
from app.providers.base import LLMCallResult

SHOP = talk(EPISODE)
MOMENT = Moment(rank=0, first=0, last=9, kind="argent", question="Que veut ce client ?",
                why="", screen="", stop=8)


def edit(*hooks, label="La boutique"):
    return parse_edit(
        {"structure": "fin_au_debut", "title": "La commande", "hooks": list(hooks),
         "reveal": {"from": 33, "to": 35},
         "plans": [{"from": 24, "to": 32, "out": "rewind"},
                   {"from": 0, "to": 5, "label": {"at": 0, "text": label}},
                   {"from": 12, "to": 17}, {"from": 24, "to": 35}]},
        moment=MOMENT, structure="fin_au_debut", allowed=[(0, 41)], transcript=SHOP,
        marks=punctuation_marks(SHOP),
    )


def review(clip, *verdicts, best=None, meaning=True, alone=True, labels=True, score=70):
    return {"clip": clip, "hooks": [{"n": n, "verdict": v} for n, v in enumerate(verdicts, 1)],
            "best_hook": best, "labels_true": labels, "keeps_meaning": meaning,
            "standalone": alone, "score": score, "reason": "ok"}


def test_reviews_are_strict_and_a_missing_one_refuses():
    reviews = check.parse_reviews({"reviews": [
        review(1, "Exaggerated", "faithful"),
        review(2, "faithful", meaning=False),
        {**review(3, "faithful"), "score": "90"},   # wrong type
        {**review(4, "faithful"), "standalone": 1},  # wrong type
        "not a review", review(9, "faithful"),
    ]}, 5)
    assert reviews[0]["approved"]
    assert reviews[0]["hook_verdicts"] == {1: "exaggerated", 2: "faithful"}
    assert not reviews[1]["approved"]
    assert [r["reason"] for r in reviews[2:]] == ["missing_review"] * 3


@pytest.mark.parametrize("payload", [None, [], "ok", {"reviews": "all good"}, {}])
def test_no_answer_is_never_an_approval(payload):
    clip = edit("Un client change tout")
    check.apply_checks([clip], payload)
    assert not clip.approved and clip.hook is None


def test_the_best_faithful_hook_is_used_and_an_unfaithful_one_never_is():
    hooks = ("Il devient riche", "Un client change tout", "Ils ont failli fermer")

    def hook(*verdicts, best=None):
        clip = edit(*hooks)
        check.apply_checks([clip], {"reviews": [review(1, *verdicts, best=best, score=81)]})
        assert (clip.audit_score, clip.approved) == (81, True)
        return clip.hook

    assert hook("invented", "faithful", "faithful", best=3) == "Ils ont failli fermer"
    # No pick, or a pick the judge itself calls unfaithful: the first faithful one.
    assert hook("invented", "faithful", "faithful") == "Un client change tout"
    assert hook("invented", "faithful", "faithful", best=1) == "Un client change tout"
    # One that gives the ending away is not used either; the clip goes without.
    assert hook("invented", "reveals", "exaggerated", best=2) is None


def test_a_label_nobody_vouches_for_leaves_the_clip():
    true, doubtful = edit("Un client change tout"), edit("Un client change tout")
    check.apply_checks([true, doubtful], {"reviews": [
        review(1, "faithful"), review(2, "faithful", labels=False)]})
    assert true.plans[1].label.text == "La boutique"
    assert not any(plan.label for plan in doubtful.plans) and doubtful.approved
    assert "label_dropped:not_true" in doubtful.notes


def test_a_join_that_breaks_a_sentence_goes_back_to_the_editor():
    clean, broken = edit("Un client change tout"), edit("Un client change tout")
    check.apply_checks([clean, broken], {"reviews": [
        {**review(1, "faithful", score=80), "clean_joins": True},
        {**review(2, "faithful", score=80), "clean_joins": False,
         "broken_join": "« seuls / Le premier mois »", "reason": "On perd le fil."}]})
    assert check.correction(clean) is None
    assert broken.approved and broken.audit_score == 80 - check.BROKEN_JOIN_COST
    assert "« seuls / Le premier mois »" in check.correction(broken)
    assert "On perd le fil." in check.correction(broken)


def test_the_editor_hears_why_its_clip_was_refused_unless_nobody_read_it():
    lies, lost, unread = edit("a"), edit("a"), edit("a")
    check.apply_checks([lies, lost, unread], {"reviews": [
        review(1, "faithful", meaning=False), review(2, "faithful", alone=False)]})
    assert "autre chose que ce qui a été dit" in check.correction(lies)
    assert "n'a pas vu l'épisode" in check.correction(lost)
    assert not unread.approved and check.correction(unread) is None


def test_the_judge_reads_what_was_said_then_what_was_made_of_it():
    text = check.check_text([edit("Un client change tout\nIl commande encore")], SHOP)
    said, montage = text.split("  montage :")
    assert "Personne ne croyait à notre idée" in said       # cut from the clip, still shown
    assert "« La boutique »" in montage and "retour en arrière" in montage
    assert "accroche 1 : Un client change tout / Il commande encore" in montage


async def test_the_check_is_cold_and_bounded_and_treats_the_brief_as_data():
    seen = {}

    class Provider:
        async def chat_json(self, **kwargs):
            seen.update(kwargs)
            return LLMCallResult(payload={}, tokens_in=1, tokens_out=1, model="m")

    await check.call_check(Provider(), "judge-model", brief={"ton": "direct"},
                           edits=[edit("Un client change tout")], transcript=SHOP)
    assert seen["model"] == "judge-model" and seen["temperature"] == 0.0
    assert seen["max_tokens"] == check.CHECK_MAX_TOKENS
    request = json.loads(seen["user"].removesuffix(USER_SUFFIX))
    assert request["brief"] == {"ton": "direct"} and request["clips"].startswith("Clip 1 |")
