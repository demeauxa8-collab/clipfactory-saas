import pytest
from pydantic import ValidationError

from app.agency.compliance import BriefRules, check_clip_compliance

# Each configured rule is exercised with passing, failing and missing evidence.
CASES = [
    ("min_duration_seconds", 20.0, {"duration_seconds": 30}, {"duration_seconds": 10}),
    ("max_duration_seconds", 40.0, {"duration_seconds": 30}, {"duration_seconds": 50}),
    ("formats", ["9:16"], {"width": 1080, "height": 1920}, {"width": 1920, "height": 1080}),
    ("required_hashtags", ["#sample"], {"hook_text": "See #sample"}, {"hook_text": "#samples"}),
    ("required_mentions", ["@sample"], {"hook_text": "@sample"}, {"hook_text": "@samples"}),
    (
        "forbidden_words",
        ["banned"],
        {"transcript_text": "Clear words", "transcript_complete": True},
        {"transcript_excerpt": "This is banned."},
    ),
    ("forbidden_topics", ["gambling"], {"topics": ["education"]}, {"topics": ["gambling"]}),
    (
        "call_to_action",
        "Subscribe now",
        {"hook_text": "Please subscribe now!"},
        {"hook_text": "Listen now"},
    ),
    (
        "partnership_mention",
        "Paid partnership",
        {"hook_text": "Paid partnership with @sample"},
        {"hook_text": "Sponsored"},
    ),
    ("clip_count", 3, {"campaign_clip_count": 3}, {"campaign_clip_count": 2}),
    (
        "caption_style",
        "proof_clean",
        {"caption_theme": "proof_clean"},
        {"caption_theme": "reaction_pop"},
    ),
    ("language", "fr", {"language": "fr-FR"}, {"language": "en"}),
]


@pytest.mark.parametrize(("rule", "value", "good", "bad"), CASES)
@pytest.mark.parametrize("status", ["ok", "ko", "not_verifiable"])
def test_rule_matrix(rule, value, good, bad, status):
    clip = good if status == "ok" else bad if status == "ko" else {}
    result = check_clip_compliance(clip, BriefRules.model_validate({rule: value}))
    assert result.rules[rule].status == status
    assert result.status == status
    assert result.rules[rule].reason
    assert result.rules[rule].applies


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


def test_evidence_limits_and_overall_status():
    rules = BriefRules(forbidden_words=["art"])
    assert check_clip_compliance({"transcript_excerpt": "party"}, rules).status == "not_verifiable"
    assert (
        check_clip_compliance(
            {"transcript_text": "party", "transcript_complete": True}, rules
        ).status
        == "ok"
    )
    rules = BriefRules(min_duration_seconds=20.0, language="fr")
    assert check_clip_compliance({"duration_seconds": 30}, rules).status == "not_verifiable"
    assert check_clip_compliance({"duration_seconds": 10}, rules).status == "ko"
    assert check_clip_compliance({"duration_seconds": 30, "language": "fr"}, rules).status == "ok"
    assert check_clip_compliance({}, BriefRules()).status == "not_verifiable"
    assert (
        check_clip_compliance({"duration_seconds": float("nan")}, rules)
        .rules["min_duration_seconds"]
        .status
        == "not_verifiable"
    )
    assert (
        check_clip_compliance({"duration_seconds": 100, "segments": [{}, {}]}, rules)
        .rules["min_duration_seconds"]
        .status
        == "not_verifiable"
    )
