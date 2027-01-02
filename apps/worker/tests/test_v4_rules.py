"""The rules of a clipping campaign: what is kept of a pasted brief, and what a clip does of them.
The brief is invented, in the words of the real ones."""

import json

import pytest

from app.pipeline.v4 import rules
from app.pipeline.v4.rules import CLIP, LENGTH, TAGS, YOURS, Rule, Verdict, Words

BRIEF = """**Tidehouse clips, January**
- Clips must be 15 to 45 seconds
- Tag @tidehouse.radio and add #TideHouse in the caption
- Never say "boat show"
- The name of the show must be heard
- Post on TikTok or Reels before January 31
$1.20 per 1,000 views, minimum 5,000 views."""


def row(brief, genre, **more):
    return {"brief": brief, "genre": genre, **more}


def test_every_rule_keeps_the_words_of_the_brief_and_its_order():
    answer = {
        "regles": [
            row("Clips must be 15 to 45 seconds", "duree", min=15, max=45),
            row(
                "Tag @tidehouse.radio and add #TideHouse",
                "tags",
                mots=["@tidehouse.radio", "#TideHouse"],
            ),
            row('Never say "boat show"', "clip", interdits=["boat show"]),
            row("the name of the show   must be heard", "clip", interdits=[]),
            row("Post on TikTok or Reels before January 31", "toi"),
        ]
    }
    assert rules.read(answer, BRIEF) == [
        Rule("Clips must be 15 to 45 seconds", LENGTH, 15, 45),
        Rule(
            "Tag @tidehouse.radio and add #TideHouse",
            TAGS,
            words=("@tidehouse.radio", "#TideHouse"),
        ),
        Rule('Never say "boat show"', CLIP, words=("boat show",)),
        Rule("the name of the show must be heard", CLIP),
        Rule("Post on TikTok or Reels before January 31", YOURS),
    ]


def test_a_rule_the_brief_does_not_say_is_not_one():
    answer = {
        "regles": [
            row("Clips must be in English", "clip"),
            row("", "clip"),
            row("- **", "clip"),
            "x",
        ]
    }
    assert rules.read(answer, BRIEF) == []


@pytest.mark.parametrize(
    "wrong",
    [
        row("Clips must be 15 to 45 seconds", "duree", min=10, max=45),  # a figure it does not give
        row("Clips must be 15 to 45 seconds", "duree", min=45, max=15),
        row("Clips must be 15 to 45 seconds", "duree", min=None, max=None),
        row("Clips must be 15 to 45 seconds", "duree", min="15", max=True),
        row(
            "Tag @tidehouse.radio and add #TideHouse", "tags", mots=["#tidehouse"]
        ),  # not to the letter
        row("Tag @tidehouse.radio and add #TideHouse", "tags", mots=[]),
        row('Never say "boat show"', "nothing we know"),
    ],
)
def test_what_does_not_hold_together_is_left_to_the_clipper(wrong):
    assert rules.read({"regles": [wrong]}, BRIEF) == [Rule(wrong["brief"], YOURS)]


@pytest.mark.parametrize(
    "quote, seconds",
    [
        ("90 s", 90),
        ("1.5 min", 90),
        ("1,5 minute", 90),
        ("1 min 30", 90),
        ("1:30", 90),
        ("2 minutes max", 120),
    ],
)
def test_a_length_is_recognised_however_it_is_written(quote, seconds):
    answer = {"regles": [row(quote, "duree", min=None, max=seconds)]}
    assert rules.read(answer, f"Length: {quote}.") == [Rule(quote, LENGTH, None, seconds)]


@pytest.mark.parametrize("answer", [None, [], "no", {}, {"regles": None}, {"regles": "none"}])
def test_an_answer_that_is_not_one_means_nobody_read_the_brief(answer):
    assert rules.read(answer, BRIEF) is None


def test_a_brief_without_an_end_gives_twenty_rules_at_most():
    lines = [f"Rule number {n}" for n in range(60)]
    answer = {"regles": [row(line, "clip") for line in [*lines, *lines]]}
    assert [rule.brief for rule in rules.read(answer, "\n".join(lines))] == lines[
        : rules.MOST_RULES
    ]


def test_the_editor_is_only_told_what_the_clip_is_held_to():
    held = [
        Rule("15 to 45 seconds", LENGTH, 15, 45),
        Rule("#TideHouse", TAGS, words=("#TideHouse",)),
        Rule("Never say boat", CLIP),
        Rule("Post on TikTok", YOURS),
    ]
    assert rules.for_editor(held)["regles_de_la_campagne"]["regles"] == [
        "15 to 45 seconds",
        "Never say boat",
    ]
    assert rules.for_editor(held[1:2]) == rules.for_editor([]) == {}


def test_the_seconds_allowed_are_those_every_rule_allows():
    at_least, at_most = Rule("20 s min", LENGTH, 20), Rule("60 s max", LENGTH, None, 60)
    assert rules.seconds_allowed([]) == (0, float("inf"))
    assert rules.seconds_allowed([at_least, at_most, Rule("30-90 s", LENGTH, 30, 90)]) == (30, 60)
    assert rules.seconds_allowed([at_least, Rule("10 s max", LENGTH, None, 10)]) == (
        0,
        float("inf"),
    )


SAID = Words("Nolwa sort sa barque et tout le monde rit.", "Tide House fait rire le port")


def test_the_reader_gets_the_rules_of_the_clip_alone_under_their_own_number():
    held = [
        Rule("15 s", LENGTH, 15),
        Rule("No swearing", CLIP),
        Rule("Post on X", YOURS),
        Rule("Say hi", CLIP),
    ]
    asked = json.loads(rules.judge_request(held, {"a": SAID}))
    assert asked == {
        "regles": {"2": "No swearing", "4": "Say hi"},
        "clips": [{"id": "a", "on_entend": SAID.heard, "en_haut": SAID.top}],
    }


def test_a_breach_is_only_believed_with_words_that_are_in_the_clip():
    answer = {
        "clips": [
            {
                "id": "a",
                "regles": [
                    {"n": 1, "verdict": "non", "mots": "sa barque"},
                    {"n": 2, "verdict": "non", "mots": "un juron"},  # nobody says it
                    {
                        "n": 3,
                        "verdict": "non",
                        "mots": None,
                    },  # something is missing: nothing to quote
                    {"n": 4, "verdict": "oui", "mots": "Tide House"},
                    {"n": 5, "verdict": "oui", "mots": "jamais dit"},
                    {"n": 6, "verdict": "peut-être"},
                    {"n": "7", "verdict": "oui"},
                ],
            },
            {"id": "unknown", "regles": [{"n": 1, "verdict": "non"}]},
            "x",
        ]
    }
    assert rules.judged(answer, {"a": SAID}) == {
        "a": {
            1: Verdict("broken", "sa barque"),
            2: Verdict("yours"),
            3: Verdict("broken"),
            4: Verdict("kept", "Tide House"),
            5: Verdict("kept"),
            6: Verdict("yours"),
        }
    }
    assert rules.judged(None, {"a": SAID}) == rules.judged({"clips": "x"}, {"a": SAID}) == {}


@pytest.mark.parametrize(
    "seconds, low, high, verdict",
    [
        (30.9, None, 30, "kept"),  # a player shows 0:30
        (31.0, None, 30, "broken"),
        (59.9, 60, None, "broken"),  # a player shows 0:59
        (60.0, 60, 90, "kept"),
    ],
)
def test_a_length_is_the_one_a_player_shows(seconds, low, high, verdict):
    [check] = rules.checks([Rule("…", LENGTH, low, high)], seconds=seconds, words=SAID, read={})
    assert (check["verdict"], check["seconds"]) == (verdict, int(seconds))


def test_a_forbidden_word_is_found_whatever_the_reader_said():
    held = [
        Rule('Never say "Barque"', CLIP, words=("Barque",)),
        Rule('Never say "bar"', CLIP, words=("bar",)),
    ]
    read = {1: Verdict("kept"), 2: Verdict("kept")}
    first, second = rules.checks(held, seconds=20, words=SAID, read=read)
    assert (first["verdict"], first["words"]) == ("broken", ["Barque"])
    assert (second["verdict"], second["words"]) == ("kept", [])  # inside another word: not said


def test_what_nobody_read_is_left_to_the_clipper():
    held = [Rule("No swearing", CLIP), Rule("Post on X", YOURS), Rule("#ad", TAGS, words=("#ad",))]
    assert rules.checks(held, seconds=20, words=SAID, read={2: Verdict("kept")}) == [
        {"brief": "No swearing", "kind": "clip", "verdict": "yours"},
        {"brief": "Post on X", "kind": "yours", "verdict": "yours"},
        {"brief": "#ad", "kind": "tags", "verdict": "yours", "words": ["#ad"]},
    ]


def test_a_word_put_right_changes_what_the_rules_say():
    held = [
        Rule("Never say Barque", CLIP, words=("barque",)),
        Rule("Name the Tide House", CLIP),
        Rule("Say where it is", CLIP),
        Rule("No politics", CLIP),
        Rule("#ad", TAGS, words=("#ad",)),
    ]
    was, now = Words("la barque du Tide Mouse"), Words("la barge du Tide House")
    read = {2: Verdict("broken"), 3: Verdict("kept", "barque"), 4: Verdict("kept")}
    made = rules.checks(held, seconds=20, words=was, read=read)
    records = [rule.record() for rule in held]
    again = rules.checks_again(made, records, was, now)
    # what stood on a word that left, or missed a word that came, is for the clipper to read
    assert [one["verdict"] for one in again] == ["yours", "yours", "yours", "kept", "yours"]
    assert again[4] == made[4] and again[0]["words"] == []
    back = rules.checks_again(again, records, now, was)
    assert (back[0]["verdict"], back[0]["words"]) == ("broken", ["barque"])
    # a word that has nothing to do with the missing one leaves the breach in place
    other = Words("le canot du Tide Mouse")
    assert rules.checks_again(made, records, was, other)[1]["verdict"] == "broken"
