"""The measured whisper-large-v3 traps: split elisions (see test_captions),
translation without a language, an invented opening, and a word clock that
overlaps or runs backwards (some upstream providers)."""

import itertools
import json
from types import SimpleNamespace

import httpx
import pytest

from app.models import TranscriptSentence, TranscriptWord
from app.pipeline import ffmpeg, transcribe


def _settings(**overrides):
    base = dict(
        asr_backend="openrouter", ffmpeg_bin="ffmpeg",
        openrouter_base_url="https://openrouter.test/api/v1", openrouter_api_key="test-key",
        openrouter_transcribe_model="openai/whisper-large-v3", openai_transcribe_model="whisper-1",
        openai_api_key="", asr_fallback_to_openai=True,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _patch_http(monkeypatch, handler):
    real_client = httpx.AsyncClient

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(transcribe.httpx, "AsyncClient", client_factory)


@pytest.mark.asyncio
async def test_language_hint_is_sent_to_openrouter(monkeypatch, tmp_path):
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"mp3")
    bodies = []

    def handler(request):
        bodies.append(request.content)
        return httpx.Response(200, json={
            "language": "fr", "text": "On arrive.",
            "segments": [{"text": "On arrive.", "start": 0.0, "end": 1.0}],
            "words": [{"word": "On", "start": 0.0, "end": 0.4},
                      {"word": "arrive.", "start": 0.4, "end": 1.0}],
        })

    _patch_http(monkeypatch, handler)
    await transcribe._transcribe_openrouter(str(audio), _settings(), "fr")
    await transcribe._transcribe_openrouter(str(audio), _settings(), None)
    assert b'name="language"\r\n\r\nfr' in bodies[0]
    assert b'name="language"' not in bodies[1]  # unknown language: ASR auto-detects


@pytest.mark.asyncio
async def test_a_translated_reply_is_flagged(monkeypatch, tmp_path, capsys):
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"mp3")
    _patch_http(monkeypatch, lambda _r: httpx.Response(200, json={
        "language": "english", "text": "We arrive.",
        "words": [{"word": "We", "start": 0.0, "end": 0.4}],
    }))
    await transcribe._transcribe_openrouter(str(audio), _settings(), "fr")
    assert "transcribe.language_mismatch" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("raw", "code"),
    [("fr", "fr"), ("fr-FR", "fr"), ("en-US", "en"), ("NA", None), ("", None), (None, None),
     ("<html>", None)],
)
def test_platform_language_codes_are_normalised(raw, code):
    assert ffmpeg.normalize_language_code(raw) == code


@pytest.mark.asyncio
async def test_language_lookup_uses_its_cache_and_never_raises(monkeypatch, tmp_path):
    (tmp_path / ffmpeg.LANGUAGE_CACHE_FILENAME).write_text(json.dumps({"language": "fr-FR"}))
    assert await ffmpeg.fetch_source_language("https://youtu.be/x", str(tmp_path)) == "fr"

    other = tmp_path / "fresh"
    other.mkdir()

    async def fail(*_a, **_k):
        raise ffmpeg.FFmpegError("yt-dlp timed out after 45s")

    monkeypatch.setattr(ffmpeg, "get_settings", lambda: SimpleNamespace(
        yt_dlp_bin="yt-dlp", yt_dlp_cookies_from_browser=""))
    monkeypatch.setattr(ffmpeg, "_run", fail)
    assert await ffmpeg.fetch_source_language("https://youtu.be/x", str(other)) is None

    async def answer(cmd, **_k):
        assert cmd[cmd.index("--print") + 1] == "%(language)s"
        return 0, "en-US\n", ""

    monkeypatch.setattr(ffmpeg, "_run", answer)
    assert await ffmpeg.fetch_source_language("https://youtu.be/x", str(other)) == "en"
    assert json.loads((other / ffmpeg.LANGUAGE_CACHE_FILENAME).read_text()) == {"language": "en"}


def _w(word, start, end):
    return TranscriptWord(word, start, end)


def test_hallucinated_opening_of_the_reference_source_is_removed():
    # Real head of the October whisper-large-v3 transcript (word clocks as
    # returned: "Sous" lies after its own segment's end).
    sentences = [
        TranscriptSentence("...", 0.0, 2.64),
        TranscriptSentence("Sous-titrage ST' 501", 3.18, 18.46),
        TranscriptSentence("Merci.", 23.91, 24.27),
        TranscriptSentence("On arrive à San Francisco officiellement.", 31.69, 35.69),
        TranscriptSentence("Merci.", 60.0, 60.4),
    ]
    words = [
        _w("...", 2.52, 2.72), _w("Sous", 18.32, 18.46), _w("-titrage", 18.46, 18.66),
        _w("ST'", 18.66, 18.86), _w("501", 18.86, 19.06), _w("Merci.", 23.91, 24.19),
        _w("On", 46.77, 46.97), _w("arrive", 46.97, 47.17), _w("à", 47.17, 47.37),
        _w("San", 47.37, 47.57), _w("Francisco", 47.57, 47.77),
        _w("officiellement.", 47.77, 47.97), _w("Merci.", 60.0, 60.4),
    ]
    kept_words, kept_sentences, removed = transcribe.drop_hallucinated_head(words, sentences)
    assert removed == ["...", "Sous-titrage ST' 501", "Merci."]
    assert [w.word for w in kept_words][:2] == ["On", "arrive"]
    assert kept_words[-1].word == "Merci."  # the same word later is speech
    assert kept_sentences[0].text.startswith("On arrive")


def test_real_speech_at_the_start_is_never_touched():
    sentences = [TranscriptSentence("Merci d'être là, on commence.", 0.0, 2.0)]
    words = [_w("Merci", 0.0, 0.3), _w("d'être", 0.3, 0.6), _w("là,", 0.6, 0.8)]
    assert transcribe.drop_hallucinated_head(words, sentences) == (words, sentences, [])


def test_head_words_that_do_not_spell_the_junk_are_kept():
    sentences = [TranscriptSentence("Sous-titrage ST' 501", 0.0, 3.0),
                 TranscriptSentence("Bonjour à tous.", 3.0, 5.0)]
    words = [_w("Bonjour", 3.0, 3.4), _w("à", 3.4, 3.5), _w("tous.", 3.5, 4.0)]
    # The junk segment has no matching words: nothing is guessed away.
    assert transcribe.drop_hallucinated_head(words, sentences)[0] == words


def test_build_transcript_applies_the_head_filter():
    t = transcribe.build_transcript(
        text="Sous-titrage ST' 501 Bonjour.",
        raw_words=[{"word": "Sous", "start": 0.0, "end": 0.2},
                   {"word": "-titrage", "start": 0.2, "end": 0.4},
                   {"word": "ST'", "start": 0.4, "end": 0.6},
                   {"word": "501", "start": 0.6, "end": 0.8},
                   {"word": "Bonjour.", "start": 5.0, "end": 5.5}],
        raw_segments=[{"text": "Sous-titrage ST' 501", "start": 0.0, "end": 0.8},
                      {"text": "Bonjour.", "start": 5.0, "end": 5.5}],
        language="fr", backend="openrouter",
    )
    assert [w.word for w in t.words] == ["Bonjour."]
    assert [s.text for s in t.sentences] == ["Bonjour."]


def _w(word, start, end):
    return TranscriptWord(word=word, start=start, end=end)


def _clock(words):
    return [(w.word, round(w.start, 3), round(w.end, 3)) for w in words]


def test_a_sentence_end_running_over_the_next_words_is_trimmed():
    # Verbatim from a provider's pass on TTDtkgCpyUk (2026-12-21).
    words = [_w("rien", 12.58, 12.92), _w("du", 12.92, 13.1), _w("tout.", 13.1, 13.66),
             _w("Aujourd'hui", 13.2, 13.52), _w("ça", 13.52, 13.66), _w("va", 13.66, 13.74)]
    repaired, counts = transcribe.repair_word_clock(words)
    assert _clock(repaired) == [("rien", 12.58, 12.92), ("du", 12.92, 13.1),
                                ("tout.", 13.1, 13.2), ("Aujourd'hui", 13.2, 13.52),
                                ("ça", 13.52, 13.66), ("va", 13.66, 13.74)]
    assert counts == {"trimmed_ends": 1, "moved_starts": 0, "max_shift_s": 0.46}


def test_a_start_jumping_back_moves_to_the_previous_word_end():
    words = [_w("transpirant.", 97.06, 97.58), _w("On", 97.58, 97.66), _w("a", 97.66, 97.7),
             _w("maintenant", 97.7, 98.0), _w("31", 97.54, 98.68), _w("euros,", 98.68, 99.06)]
    repaired, counts = transcribe.repair_word_clock(words)
    assert _clock(repaired)[4] == ("31", 98.0, 98.68)
    assert _clock(repaired)[:4] == _clock(words)[:4]
    assert counts["moved_starts"] == 1 and counts["trimmed_ends"] == 0


def test_a_clean_clock_is_returned_unchanged():
    words = [_w("Bon", 0.0, 0.2), _w("alors.", 0.2, 0.5), _w("Voilà", 0.9, 1.2)]
    repaired, counts = transcribe.repair_word_clock(words)
    assert _clock(repaired) == _clock(words)
    assert counts == {"trimmed_ends": 0, "moved_starts": 0, "max_shift_s": 0.0}


def test_any_clock_comes_out_monotonic_with_real_spans():
    import random

    rng = random.Random(7)
    raw, t = [], 0.0
    for i in range(400):
        t += rng.uniform(0.05, 0.4)
        start = t - (rng.uniform(0.3, 0.6) if rng.random() < 0.08 else 0.0)
        end = t + rng.uniform(0.05, 0.3) + (rng.uniform(0.2, 0.9) if rng.random() < 0.08 else 0)
        raw.append({"word": f"w{i}", "start": max(0.0, start), "end": end})
    transcript = transcribe.build_transcript(
        text="", raw_words=raw, raw_segments=None, language="fr", backend="openrouter"
    )
    words = transcript.words
    assert len(words) == 400
    for prev, cur in itertools.pairwise(words):
        assert prev.start <= cur.start
        assert prev.end <= cur.start + 1e-9
    assert all(w.end > w.start for w in words)
