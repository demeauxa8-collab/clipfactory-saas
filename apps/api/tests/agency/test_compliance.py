from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.agency.compliance import BriefRules, check_clip_compliance, publication_text

TODAY = datetime(2026, 12, 22, tzinfo=UTC)


def said(*passages, **clip):
    return {
        "created_at": TODAY,
        "segments": [{"transcript_excerpt": text} for text in passages],
        **clip,
    }


def judged(clip, rule, value):
    report = check_clip_compliance(clip, BriefRules.model_validate({rule: value}))
    assert set(report.rules) == {rule}
    result = report.rules[rule]
    assert report.status == result.status
    assert result.reason
    return result


# What can be measured in the video: good evidence, a real breach, or nothing to judge with.
MEASURED = [
    ("min_duration_seconds", 20.0, {"duration_seconds": 30}, {"duration_seconds": 10}),
    ("max_duration_seconds", 40.0, {"duration_seconds": 30}, {"duration_seconds": 50}),
    ("formats", ["9:16"], {"width": 1080, "height": 1920}, {"width": 1920, "height": 1080}),
    ("forbidden_words", ["banned"], said("Clear words."), said("Clear.", "This is Banned!")),
]


@pytest.mark.parametrize(("rule", "value", "good", "bad"), MEASURED)
def test_only_what_the_video_shows_can_breach_a_brief(rule, value, good, bad):
    assert judged(good, rule, value).status == "compliant"
    assert judged(bad, rule, value).status == "non_compliant"
    unknown = judged({}, rule, value)
    assert (unknown.status, unknown.action) == ("to_complete", "check")


@pytest.mark.parametrize(
    ("rule", "value", "items"),
    [
        ("required_hashtags", ["#sample", "#launch"], ("#sample", "#launch")),
        ("required_mentions", ["@sample"], ("@sample",)),
        ("call_to_action", "Subscribe now", ("Subscribe now",)),
        ("partnership_mention", "Paid partnership", ("Paid partnership",)),
    ],
)
@pytest.mark.parametrize("clip", [{}, said("Nothing of the kind."), {"hook_text": "#sample"}])
def test_what_belongs_in_the_publication_text_is_never_a_breach(rule, value, items, clip):
    result = judged(clip, rule, value)
    assert result.status == "to_complete"
    assert result.action == "add_to_publication_text"
    assert result.items == items
    assert all(item in result.reason for item in items)


@pytest.mark.parametrize(
    ("rule", "value", "items"),
    [
        ("forbidden_topics", ["gambling"], ("gambling",)),
        ("caption_style", "proof_clean", ("proof_clean",)),
        ("language", "fr", ("fr",)),
    ],
)
def test_what_nothing_stored_can_prove_is_left_to_a_person(rule, value, items):
    result = judged(said("Clear words.", width=1080, height=1920), rule, value)
    assert (result.status, result.action, result.items) == ("to_complete", "check", items)


def test_the_worst_rule_gives_the_state_of_the_clip():
    clip = said("Clear words.", duration_seconds=30)
    rules = {"min_duration_seconds": 20.0, "forbidden_words": ["banned"]}
    assert check_clip_compliance(clip, BriefRules(**rules)).status == "compliant"
    rules["required_hashtags"] = ["#sample"]
    assert check_clip_compliance(clip, BriefRules(**rules)).status == "to_complete"
    rules["max_duration_seconds"] = 25.0
    assert check_clip_compliance(clip, BriefRules(**rules)).status == "non_compliant"


def test_a_number_of_clips_is_asked_of_the_campaign_not_of_each_clip():
    for rules in (BriefRules(), BriefRules(clip_count=20)):
        report = check_clip_compliance(said("Clear words."), rules)
        assert (report.status, report.rules) == (None, {})


def test_measures_that_cannot_be_trusted_are_not_a_breach():
    for clip in (
        {"duration_seconds": float("nan")},
        # The span of a montage in its source, not its length.
        {"duration_seconds": 100, "segments": [{}, {}]},
    ):
        assert judged(clip, "max_duration_seconds", 40.0).action == "check"
    montage = {"duration_seconds": 100, "rendered_duration_seconds": 30, "segments": [{}, {}]}
    assert judged(montage, "max_duration_seconds", 40.0).status == "compliant"


@pytest.mark.parametrize(
    ("clip", "word", "status"),
    [
        (said("A party."), "art", "compliant"),
        (said("On joue l\u2019argent du loyer."), "l'argent du loyer", "non_compliant"),
        # Passages play one after the other: a sentence can run across the cut.
        (said("Les jeux", "d'argent."), "jeux d'argent", "non_compliant"),
        # The short excerpt of a clip stops at 280 characters, its passages do not.
        (said("mot " * 200 + "casino", transcript_excerpt="mot"), "casino", "non_compliant"),
        # Too close to pass, not certain enough to fail.
        (said("Les casinos."), "casino", "to_complete"),
        (said("Le casino."), "casinos", "to_complete"),
        (said("Une offre gratuite."), "gratuit", "to_complete"),
        (said("Un telephone."), "téléphone", "to_complete"),
        (said("Clear words.", hook_text="Le casino gagne"), "casino", "to_complete"),
        # Words are missing: nothing proves the absence.
        (said("Clear words.", ""), "casino", "to_complete"),
        (
            said("Clear words.", created_at=datetime(2026, 6, 1, tzinfo=UTC)),
            "casino",
            "to_complete",
        ),
        ({"transcript_excerpt": "Clear words.", "created_at": TODAY}, "casino", "to_complete"),
        ({"transcript_excerpt": "Le casino."}, "casino", "non_compliant"),
    ],
)
def test_forbidden_words(clip, word, status):
    result = judged(clip, "forbidden_words", [word])
    assert result.status == status, result
    assert result.action == ("check" if status == "to_complete" else None)


def test_forbidden_words_name_what_was_heard():
    clip = said("Le casino, puis les CASINOS et l'alcool.")
    result = judged(clip, "forbidden_words", ["alcool", "casino", "arnaque"])
    assert (result.status, result.items) == ("non_compliant", ("alcool", "casino"))
    result = judged(said("Les casinos."), "forbidden_words", ["casino"])
    assert result.items == ("casinos",)


def test_publication_text_is_ready_to_copy():
    rules = BriefRules(
        partnership_mention="Collaboration commerciale avec @sample",
        call_to_action="Abonne-toi",
        required_mentions=["@Sample", "@launch.fr"],
        required_hashtags=["#sample", "#launch", "#Sample"],
    )
    clip = {"title": "  Il a tout\n perdu #launch ", "hook_text": "Écoute"}
    assert publication_text(clip, rules) == (
        # Applications cut a text after a line or two: the partnership stays visible.
        "Collaboration commerciale avec @sample\n"
        "Il a tout perdu #launch\n"
        "Abonne-toi\n"
        "@launch.fr\n"
        "#sample"
    )


@pytest.mark.parametrize(
    ("clip", "expected"),
    [
        ({"title": "Le casino gagne", "hook_text": "Écoute"}, "Écoute\n#sample"),
        ({"title": "Les casinos", "hook_text": "Le Casino"}, "#sample"),
        ({"title": None, "hook_text": None}, "#sample"),
    ],
)
def test_publication_text_never_repeats_a_forbidden_word(clip, expected):
    rules = BriefRules(forbidden_words=["casino"], required_hashtags=["#sample"])
    assert publication_text(clip, rules) == expected


def test_publication_text_without_a_brief_is_the_title():
    assert publication_text({"title": "Il a tout perdu", "hook_text": "Écoute"}, BriefRules()) == (
        "Il a tout perdu"
    )
    assert publication_text({}, BriefRules()) == ""


@pytest.mark.parametrize(
    "data",
    [
        {"clip_count": "3"},
        {"clip_count": True},
        {"formats": ["3:2"]},
        {"min_duration_seconds": "10"},
        {"min_duration_seconds": 30, "max_duration_seconds": 20},
        {"max_duration_seconds": float("inf")},
        {"required_hashtags": ["missing_hash"]},
        {"language": "French"},
        {"caption_style": "custom"},
        {"forbidden_words": [" "]},
        {"unknown": True},
        {"clip_count": 0},
    ],
)
def test_strict_rules(data):
    with pytest.raises(ValidationError):
        BriefRules.model_validate(data)
