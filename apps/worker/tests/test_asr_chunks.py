"""Long sources: silence cuts, text-aligned joints, no word doubled or lost."""

import itertools
import math
from array import array
from types import SimpleNamespace

import httpx
import pytest

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline import asr_chunks, transcribe
from app.pipeline.asr_chunks import OVERLAP_SECONDS, Chunk, Cut


def _speech(sentences, *, start=0.0, word=0.3, pause=0.5):
    """Words and segments of evenly spoken sentences, on one clock."""
    words, segments, t = [], [], start
    for text in sentences:
        begin = t
        for token in text.split():
            words.append(TranscriptWord(token, t, t + word))
            t += word
        segments.append(TranscriptSentence(text, begin, t))
        t += pause
    return words, segments


def _slice(words, segments, start, end, drift=0.0):
    """What a pass over [start, end] returns, moved onto the source's clock."""
    kept = [TranscriptWord(w.word, w.start + drift, w.end + drift)
            for w in words if w.start >= start and w.end <= end]
    texts = []
    for s in segments:
        inside = [w for w in words if s.start <= w.start and w.end <= s.end
                  and w.start >= start and w.end <= end]
        if inside:
            texts.append(TranscriptSentence(" ".join(w.word for w in inside),
                                            inside[0].start + drift, inside[-1].end + drift))
    return Transcript(text="", words=kept, sentences=texts, asr_backend="openrouter")


SENTENCES = [f"Phrase numéro {i} qui parle de sujet{i}, avec une fin{i}." for i in range(30)]


# Clocks that agree, and clocks that drift either way across the cut.
@pytest.mark.parametrize("drift", [0.0, 0.35, -0.35, 0.9, -0.9])
def test_a_joint_neither_doubles_nor_loses_a_word(drift):
    words, segments = _speech(SENTENCES)
    # Every position: inside words, inside pauses, at sentence ends.
    for cut in [20.0 + k * 0.137 for k in range(60)]:
        left = _slice(words, segments, 0, cut + OVERLAP_SECONDS)
        right = _slice(words, segments, cut - OVERLAP_SECONDS, 1e9, drift)
        merged, joint = asr_chunks.join(left, right, cut)
        assert [w.word for w in merged.words] == [w.word for w in words]
        assert " ".join(s.text for s in merged.sentences) == " ".join(SENTENCES)
        assert (joint.method, joint.sentences) == ("aligned", "text")
        assert abs(joint.gap_seconds) <= 0.5 + abs(drift) + 1e-6


def test_a_word_one_pass_truncated_is_taken_from_the_other():
    words, segments = _speech(SENTENCES)
    cut = segments[9].end + 0.25
    left = _slice(words, segments, 0, cut + OVERLAP_SECONDS)
    right = _slice(words, segments, cut - OVERLAP_SECONDS, 1e9)
    left.words[-1] = TranscriptWord("suj", left.words[-1].start, left.words[-1].end)
    right.words[0] = TranscriptWord("roken", right.words[0].start, right.words[0].end)
    merged, _ = asr_chunks.join(left, right, cut)
    assert [w.word for w in merged.words] == [w.word for w in words]


def test_a_repeated_word_is_matched_with_its_own_occurrence():
    words, segments = _speech(["oui oui oui oui oui oui oui oui"] * 12)
    cut = segments[5].end + 0.25
    merged, _ = asr_chunks.join(
        _slice(words, segments, 0, cut + OVERLAP_SECONDS),
        _slice(words, segments, cut - OVERLAP_SECONDS, 1e9, 0.04), cut)
    assert len(merged.words) == len(words)


def test_silence_on_both_sides_falls_back_to_the_cut():
    before, s1 = _speech(["Avant la pause."])
    after, s2 = _speech(["Après la pause."], start=30.0)
    left = Transcript(text="", words=before, sentences=s1)
    right = Transcript(text="", words=after, sentences=s2)
    merged, joint = asr_chunks.join(left, right, 15.0)
    assert [w.word for w in merged.words] == "Avant la pause. Après la pause.".split()
    assert joint.method == "clock" and joint.matched_words == 0


def test_segments_that_do_not_spell_the_words_are_kept_whole_on_one_side():
    words, segments = _speech(SENTENCES)
    cut = segments[9].end + 0.25
    left = _slice(words, segments, 0, cut + OVERLAP_SECONDS)
    right = _slice(words, segments, cut - OVERLAP_SECONDS, 1e9)
    left.sentences[-1].text = "Tout autre chose."
    merged, joint = asr_chunks.join(left, right, cut)
    assert joint.sentences == "clock"
    assert [w.word for w in merged.words] == [w.word for w in words]
    assert all(a.end <= b.start + 1e-9 for a, b in itertools.pairwise(merged.sentences))


def _levels(*spans):
    return [db for seconds, db in spans for _ in range(round(seconds / 0.02))]


def test_the_cut_prefers_a_long_silence_and_reports_when_there_is_none():
    # 0.4 s of deeper silence, then a full second: the full second wins.
    cut = asr_chunks.find_silence(_levels((10, -20), (0.4, -90), (10, -20), (1.2, -60), (5, -20)))
    assert cut.silence_seconds == 1.0
    assert 20.4 < cut.at < 21.6
    music = asr_chunks.find_silence(_levels((10, -20), (0.5, -26), (10, -20)))
    assert music.silence_seconds == 0.0
    assert 10.0 <= music.at <= 10.5


def test_frame_levels_measure_pcm():
    tone = array("h", [round(16384 * math.sin(i / 5)) for i in range(3200)])
    levels = asr_chunks.frame_levels(tone + array("h", [0] * 3200))
    assert len(levels) == 20
    assert levels[2] == pytest.approx(-9.0, abs=0.3)
    assert levels[-1] == asr_chunks.FLOOR_DB


@pytest.mark.asyncio
@pytest.mark.parametrize("minutes", [30.5, 41, 60, 83, 125.2])
async def test_chunks_cover_the_source_with_overlap_and_a_bounded_size(monkeypatch, minutes):
    async def decode(_path, _start, seconds, _out):
        return array("h", [0]) * round(seconds * 160)  # content is irrelevant here

    monkeypatch.setattr(asr_chunks, "_decode", decode)
    monkeypatch.setattr(asr_chunks, "find_silence",
                        lambda levels: Cut(len(levels) * 0.02 * 100 * 0.9, 1.0, -60.0))
    duration = minutes * 60
    cuts = await asr_chunks.plan_cuts("x.mp3", duration, "/tmp")
    chunks = asr_chunks.chunks_for(cuts, duration)
    assert chunks[0].start == 0 and chunks[-1].end == duration
    for a, b in itertools.pairwise(chunks):
        assert a.end - b.start == pytest.approx(2 * OVERLAP_SECONDS)
    assert all(c.end - c.start <= asr_chunks.CHUNK_MAX_SECONDS + 2 * OVERLAP_SECONDS
               for c in chunks)
    assert all(cut.silence_seconds == 1.0 for cut in cuts)


def _long_source(monkeypatch, tmp_path, handler, *, seconds=3000.0, cut=1300.0):
    """A 50-minute file whose chunks are answered by ``handler(index, request)``."""
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"0" * int(seconds * transcribe.AUDIO_BYTES_PER_SECOND))
    settings = SimpleNamespace(
        asr_backend="openrouter", ffmpeg_bin="ffmpeg", openrouter_api_key="k",
        openrouter_base_url="https://openrouter.test/api/v1", openai_api_key="",
        openrouter_transcribe_model="openai/whisper-large-v3",
        openai_transcribe_model="whisper-1", asr_fallback_to_openai=True)
    calls = []

    async def extract(*_):
        return str(audio)

    async def duration(_):
        return seconds

    async def plan(*_):
        return [Cut(cut, 1.0, -60.0)]

    async def chunk(_path, piece: Chunk, out):
        with open(out, "wb") as fh:
            fh.write(b"mp3")

    async def no_sleep(_):
        return None

    def respond(request):
        calls.append(request)
        return handler(len(calls) - 1, request)

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: real(
        *a, **{**k, "transport": httpx.MockTransport(respond)}))
    monkeypatch.setattr(transcribe, "get_settings", lambda: settings)
    monkeypatch.setattr(transcribe, "_extract_audio", extract)
    monkeypatch.setattr(transcribe, "probe_duration_seconds", duration)
    monkeypatch.setattr(asr_chunks, "plan_cuts", plan)
    monkeypatch.setattr(asr_chunks, "extract_chunk", chunk)
    monkeypatch.setattr(transcribe.asyncio, "sleep", no_sleep)
    return calls


def _reply(tokens, start, language="fr"):
    words = [{"word": w, "start": start + i * 0.4, "end": start + i * 0.4 + 0.3}
             for i, w in enumerate(tokens)]
    return httpx.Response(200, json={
        "text": " ".join(tokens), "language": language, "words": words,
        "segments": [{"text": " ".join(tokens), "start": words[0]["start"],
                      "end": words[-1]["end"]}]})


# Chunk 0 is [0, 1306]; chunk 1 starts at 1294, so its clock is 1294 s behind.
FIRST = _reply(["Merci.", "On", "coupe", "ici."], 1297.0)
SECOND = _reply(["Merci.", "On", "coupe", "ici.", "Puis", "la", "suite."], 3.0)


@pytest.mark.asyncio
async def test_a_long_source_is_rejoined_on_one_clock_and_pins_the_language(
    monkeypatch, tmp_path
):
    calls = _long_source(monkeypatch, tmp_path, lambda i, _: (FIRST, SECOND)[i])
    result = await transcribe.transcribe("unused")
    assert [w.word for w in result.words] == \
        "Merci. On coupe ici. Puis la suite.".split()
    assert result.words[-1].start == pytest.approx(1294 + 3 + 6 * 0.4)
    assert all(a.end <= b.start + 1e-9 for a, b in itertools.pairwise(result.words))
    assert result.text == "Merci. On coupe ici. Puis la suite."
    assert b'name="language"' not in calls[0].content
    assert b'name="language"\r\n\r\nfr' in calls[1].content


@pytest.mark.asyncio
async def test_a_transient_chunk_failure_is_retried_once(monkeypatch, tmp_path):
    replies = [FIRST, httpx.Response(503), SECOND]
    calls = _long_source(monkeypatch, tmp_path, lambda i, _: replies[i])
    result = await transcribe.transcribe("unused", language="fr")
    assert len(calls) == 3 and len(result.words) == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("replies,expected_calls", [
    ([FIRST, httpx.Response(400)], 2),
    ([FIRST, httpx.Response(503), httpx.Response(503)], 3),
])
async def test_a_lost_chunk_fails_the_transcription(
    monkeypatch, tmp_path, replies, expected_calls
):
    calls = _long_source(monkeypatch, tmp_path, lambda i, _: replies[i])
    with pytest.raises(RuntimeError, match="openrouter_transcription_http_"):
        await transcribe.transcribe("unused", language="fr")
    assert len(calls) == expected_calls


@pytest.mark.asyncio
async def test_a_thirty_minute_source_is_still_one_request(monkeypatch, tmp_path):
    calls = _long_source(monkeypatch, tmp_path, lambda *_: SECOND, seconds=1800.0)
    result = await transcribe.transcribe("unused", language="fr")
    assert len(calls) == 1
    # The source's own opening: "Merci." alone would be junk, this one is a sentence.
    assert result.words[0].word == "Merci."


def test_only_the_first_chunk_is_checked_for_an_invented_opening():
    raw = dict(text="", raw_words=[{"word": "Merci.", "start": 0.1, "end": 0.4}],
               raw_segments=[{"text": "Merci.", "start": 0.1, "end": 0.4}],
               language="fr", backend="openrouter")
    assert transcribe.build_transcript(**raw).words == []
    assert len(transcribe.build_transcript(**raw, opening=False).words) == 1
