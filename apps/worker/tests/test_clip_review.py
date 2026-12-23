"""The stranger who watches the rendered clip. Mocked provider only."""

import pytest

from app.pipeline import clip_review as cr
from app.pipeline.clip_judge import ClipJudgeError
from app.providers.base import LLMCallResult

SEEN = {
    "story": "Un client commande deux cents boîtes.", "question": "Combien veut-il ?",
    "swipe_at": None, "swipe_why": "Je voulais le chiffre.", "stop": 8, "stay": 7, "end": 9,
    "edit": 6, "problems": [{"at": 4, "what": "Le visage est coupé."}], "fix": "Couper le milieu.",
}


def parse(**changes):
    return cr.parse_review({**SEEN, **changes}, seconds=20)


def review(**changes):
    return cr.ClipReview(**parse(**changes), seconds=20.0)


def test_a_review_is_read_with_its_marks_and_problems():
    seen = parse()
    assert (seen["stop"], seen["stay"], seen["end"], seen["edit"]) == (8, 7, 9, 6)
    assert seen["problems"] == [{"at": 4.0, "what": "Le visage est coupé."}]
    assert seen["swipe_at"] is None
    assert cr.parse_review([SEEN], seconds=20) == seen


@pytest.mark.parametrize("payload", [
    None, "bien", [], {**SEEN, "stop": 11}, {**SEEN, "stay": "8"}, {**SEEN, "end": True},
    {k: v for k, v in SEEN.items() if k != "edit"},
])
def test_marks_out_of_the_scale_are_no_review(payload):
    with pytest.raises(ClipJudgeError):
        cr.parse_review(payload, seconds=20)


def test_what_is_not_a_time_or_a_problem_is_cleaned():
    seen = parse(swipe_at="4 s", problems=[{"at": 99, "what": "Texte illisible"}, {"at": 2},
                                           "flou", *[{"at": i, "what": "x"} for i in range(9)]])
    assert seen["swipe_at"] is None
    assert seen["problems"][0] == {"at": 0.0, "what": "Texte illisible"}
    assert len(seen["problems"]) == cr.MAX_PROBLEMS
    assert parse(problems="aucun")["problems"] == []


def test_leaving_early_costs_more_than_a_generous_mark_gives():
    stayed, left_late, left_early = review(), review(swipe_at=15), review(swipe_at=2)
    assert stayed.score == pytest.approx(8 * .35 + 7 * .30 + 9 * .20 + 6 * .15)
    assert stayed.score > left_late.score > left_early.score
    assert review(swipe_at=19.5).swipe_at is None  # the last second is the end
    assert review(stop=0, stay=0, end=0, edit=0, swipe_at=0).score == 0


def test_the_editor_hears_what_the_viewer_lived():
    notes = review(swipe_at=6, swipe_why="Trop long avant la réponse").notes()
    assert "Il serait parti à 6 s : Trop long avant la réponse" in notes
    assert "À 4 s : Le visage est coupé." in notes and "Couper le milieu." in notes
    assert "début 8" in notes and "Il est resté : Je voulais le chiffre." in review().notes()
    assert review().as_dict()["score"] == review().score


async def test_the_clip_itself_is_watched_with_its_sound(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftypmp42fake")
    calls = []

    class Provider:
        async def video_json(self, **kwargs):
            calls.append(kwargs)
            return LLMCallResult(payload=SEEN, tokens_in=900, tokens_out=40, model="viewer-v1")

    seen = await cr.review_clip(str(clip), provider=Provider(), model="viewer", language="fr",
                                seconds=20.004)
    assert (seen.model, seen.tokens_in, seen.seconds) == ("viewer-v1", 900, 20.0)
    assert calls[0]["video_mp4"].startswith(b"\x00\x00\x00\x18ftyp")
    assert "{language}" not in str(calls[0]) and "{{" not in str(calls[0])
