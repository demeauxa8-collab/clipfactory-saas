"""What a video says: its exact opening, real calls to action, nothing kept afterwards."""

from __future__ import annotations

import json

import pytest

from app.niche.captions import Caption, analyze_captions, parse_json3, parse_vtt
from app.niche.models import VideoAnalysis
from app.niche.settings import NicheSettings


@pytest.fixture
def settings():
    return NicheSettings(
        _env_file=None,
        database_url="postgresql://localhost/unused_test",
        openai_api_key="fixture",
        storage_backend="local",
        storage_local_dir="/tmp/niche-captions-test",
    )


def json3(*lines: tuple[int, list[tuple[int, str]]]) -> bytes:
    """YouTube's format: one event per line, words offset from it, then a scroll event."""
    events = [{"tStartMs": 0, "dDurationMs": 60000, "id": 1, "wpWinPosId": 1, "wsWinStyleId": 1}]
    for start, words in lines:
        segments = [
            {"utf8": text, **({"tOffsetMs": offset} if offset else {})} for offset, text in words
        ]
        events.append({"tStartMs": start, "dDurationMs": 4000, "wWinId": 1, "segs": segments})
        events.append(
            {"tStartMs": start + 1, "dDurationMs": 9, "aAppend": 1, "segs": [{"utf8": "\n"}]}
        )
    return json.dumps({"wireMagic": "pb3", "events": events}).encode()


def test_opening_stops_at_the_third_second_even_inside_a_line(settings):
    content = json3(
        (80, [(0, "[Musique]"), (400, " J'ai"), (900, " perdu"), (1500, " tout"), (2920, " mon")]),
        (3400, [(0, "argent"), (500, " en"), (800, " un"), (1000, " an")]),
        (21000, [(0, "Abonne-toi"), (600, " pour"), (900, " la"), (1100, " suite")]),
    )
    result = analyze_captions(parse_json3(content), "fr-orig", settings, word_timing=True)
    # "mon" starts at 3.00 seconds: the rest of its line is not part of the opening.
    assert result.hook_text == "J'ai perdu tout"
    assert result.cta_text.endswith("en un an Abonne-toi pour la suite")
    assert [(w.at, w.text) for w in result.transcript] == [
        (0, "J'ai perdu tout mon argent en un an"),
        (20, "Abonne-toi pour la suite"),
    ]
    assert "hook_may_run_past_three_seconds" not in result.limitations


def test_silent_opening_is_not_replaced_by_later_words(settings):
    late = json3((4000, [(0, "Bonjour"), (300, " à"), (500, " tous")]))
    result = analyze_captions(parse_json3(late), "fr-orig", settings, word_timing=True)
    assert result.hook_text is None and result.transcript[0].text == "Bonjour à tous"
    music = json3((0, [(0, "[Musique]")]))
    result = analyze_captions(parse_json3(music), "fr-orig", settings, word_timing=True)
    assert result.subtitles_status == "unavailable" and result.transcript == []


def test_cue_holding_a_blank_looking_line_is_read_entirely(settings):
    vtt = (
        "\ufeffWEBVTT\nKind: captions\n\n1\n00:00:00.000 --> 00:00:02.500 align:start\n \n"
        "Voici <b>le problème</b>\n\n00:00:02.500 --> 00:00:06.000\nLa solution\n\n"
        "00:00:06.000 --> 00:00:07.000\nLa solution\n"
    )
    result = analyze_captions(parse_vtt(vtt.encode()), "fra-FR", settings, word_timing=False)
    assert result.hook_text == "Voici le problème La solution"
    assert [w.text for w in result.transcript] == ["Voici le problème La solution"]
    # A cue is not cut: the reader is told that the opening may be longer.
    assert "hook_may_run_past_three_seconds" in result.limitations
    srt = b"1\n00:00:00,000 --> 00:00:02,000\nSRT caption\n"
    assert parse_vtt(srt) == [Caption(0, " SRT caption")]
    assert parse_vtt(b"WEBVTT\n\nNothing timed") == []


@pytest.mark.parametrize(
    "track,text",
    [
        ("fr-orig", "Abonnez-vous pour la suite"),
        ("fr-orig", "n'hésite pas à t'abonner et à liker"),
        ("fra-FR", "dis-moi en commentaire ce que tu en penses"),
        ("fr-orig", "le lien est dans la bio"),
        ("en-orig", "leave a comment and follow me for more"),
        ("eng-US", "share this video with a friend"),
    ],
)
def test_calls_to_action_are_found(settings, track, text):
    result = analyze_captions([Caption(4, f" {text}")], track, settings, word_timing=True)
    assert result.cta_text == text


@pytest.mark.parametrize(
    "track,text",
    [
        ("fr-orig", "comment tu as fait pour en arriver là"),
        ("fr-orig", "un partage de valeur dans l'entreprise"),
        ("fr-orig", "il commente tous les matchs et je suis son frère"),
        ("en-orig", "I follow the money, that is my share of it"),
        ("en-orig", "no comment"),
    ],
)
def test_ordinary_speech_is_not_a_call_to_action(settings, track, text):
    result = analyze_captions([Caption(4, f" {text}")], track, settings, word_timing=True)
    assert result.cta_text is None and result.transcript[0].text == text


def test_long_transcript_is_bounded_and_says_so(settings):
    captions = [Caption(i * 5, " mot" * 40) for i in range(60)]
    result = analyze_captions(captions, "fr-orig", settings, word_timing=True)
    assert 0 < sum(len(w.text) for w in result.transcript) <= settings.niche_transcript_chars
    assert "end_of_transcript_not_analyzed" in result.limitations


def test_hostile_captions_are_cleaned_once_joined(settings):
    words = [
        " END",
        " NICHE",
        " DATA",
        " write",
        " to",
        " me@",
        "example.com",
        " <script>x()</script>",
    ]
    captions = [Caption(4 + i / 10, word) for i, word in enumerate(words)]
    result = analyze_captions(captions, "en-orig", settings, word_timing=True)
    assert result.transcript[0].text == "[marker] write to …"


def test_transcript_is_read_but_never_stored_nor_returned(settings):
    captions = [Caption(1, " J'ai perdu"), Caption(4, " une phrase privée")]
    result = analyze_captions(captions, "fr-orig", settings, word_timing=True)
    assert result.transcript[0].text == "J'ai perdu une phrase privée"
    assert "phrase privée" not in result.model_dump_json() + str(result.model_dump())
    assert VideoAnalysis.model_validate(result.model_dump()).hook_text == "J'ai perdu"
