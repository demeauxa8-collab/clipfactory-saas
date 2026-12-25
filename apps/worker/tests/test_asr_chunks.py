"""Long sources: silence cuts, text-aligned joints, no word doubled or lost."""

import asyncio
import itertools
import math
from array import array
from types import SimpleNamespace

import httpx
import pytest

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline import asr_chunks, transcribe
from app.pipeline.asr_chunks import OVERLAP_SECONDS, Chunk, Cut
from app.pipeline.job_memory import JobMemory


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


# Clocks that agree, and clocks that drift either way across the cut (the last
# two further than the same word is normally allowed to).
@pytest.mark.parametrize("drift", [0.0, 0.35, -0.35, 0.9, -0.9, 1.9, -1.9])
def test_a_joint_neither_doubles_nor_loses_a_word(drift):
    words, segments = _speech(SENTENCES)
    # Every position: inside words, inside pauses, at sentence ends.
    for cut in [20.0 + k * 0.137 for k in range(60)]:
        left = _slice(words, segments, 0, cut + OVERLAP_SECONDS)
        right = _slice(words, segments, cut - OVERLAP_SECONDS, 1e9, drift)
        merged, joint = asr_chunks.join(left, right, cut)
        assert [w.word for w in merged.words] == [w.word for w in words]
        # A sentence the cut went through is one sentence again: clips are cut on
        # sentence ends, two halves would offer a false one.
        assert [s.text for s in merged.sentences] == SENTENCES
        assert all(a.end <= b.start + 1e-9 for a, b in itertools.pairwise(merged.sentences))
        assert joint.method == "aligned" and joint.sentences in {"text", "fused"}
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


def test_a_lone_match_yields_to_a_run_of_matches():
    """The right pass opens on the second "de": it must not pass for the first."""
    def heard(tokens):
        return [TranscriptWord(word, 100 + at, 100 + at + 0.1) for word, at in tokens]

    left = heard([("boîte", -2.6), ("de", -1.9), ("crayons", -0.9), ("de", -0.6),
                  ("couleura", -0.5), ("Et", 2.0), ("puis", 2.4), ("voilà", 2.7)])
    right = heard([("de", -1.5), ("couleur.", -0.6), ("Et", 1.8), ("puis", 2.1),
                   ("voilà", 2.4), ("tout.", 2.7)])
    merged, _ = asr_chunks.join(Transcript(text="", words=left),
                                Transcript(text="", words=right), 100.0)
    assert " ".join(w.word for w in merged.words).startswith("boîte de crayons de couleur")


def test_two_sentences_of_one_segment_are_not_fused():
    # Whisper's segments can hold several sentences: a splice on a full stop is a
    # real sentence end even when both segments run through it.
    words, _ = _speech(["Voilà la fin.", "Voici la suite."])
    whole = [TranscriptSentence("Voilà la fin. Voici la suite.", 0.0, words[-1].end)]
    transcript = Transcript(text="", words=words, sentences=whole)
    merged, joint = asr_chunks.join(transcript, transcript, words[2].end + 0.1)
    assert [s.text for s in merged.sentences] == ["Voilà la fin.", "Voici la suite."]
    assert [w.word for w in merged.words] == [w.word for w in words]
    assert joint.sentences == "text"


def test_silence_on_both_sides_falls_back_to_the_cut():
    before, s1 = _speech(["Avant la pause."])
    after, s2 = _speech(["Après la pause."], start=30.0)
    left = Transcript(text="", words=before, sentences=s1)
    right = Transcript(text="", words=after, sentences=s2)
    merged, joint = asr_chunks.join(left, right, 15.0)
    assert [w.word for w in merged.words] == "Avant la pause. Après la pause.".split()
    assert joint.method == "clock" and joint.matched_words == 0


def test_what_only_one_pass_heard_around_the_cut_is_kept():
    words, segments = _speech(["Un deux trois quatre cinq six."], start=0.0)
    late, s_late = _speech(["Sept huit neuf."], start=27.0)
    deaf = Transcript(text="", words=words, sentences=segments)
    heard = Transcript(text="", words=late, sentences=s_late)
    # The left pass stopped at 1.8 s, the right one heard 27-28 s: the cut at
    # 30 s would have thrown the right one's words away.
    merged, joint = asr_chunks.join(deaf, heard, 30.0)
    assert [w.word for w in merged.words] == [w.word for w in words + late]
    assert len(merged.sentences) == 2 and joint.method == "clock"


def test_a_quote_mark_does_not_stay_behind_as_a_sentence():
    words, segments = _speech(["Il a dit", "» et puis chacun est parti de son côté."])
    left = Transcript(text="", words=words[:7], sentences=[
        segments[0], TranscriptSentence("» et puis chacun", *(
            words[3].start, words[6].end))])
    right = Transcript(text="", words=words[1:], sentences=[
        TranscriptSentence("a dit", words[1].start, words[2].end), segments[1]])
    merged, _ = asr_chunks.join(left, right, words[2].end + 0.1)
    assert [s.text for s in merged.sentences] == [s.text for s in segments]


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
    # Nobody speaks in the whole window: that is a silence, not "none found".
    assert asr_chunks.find_silence(_levels((300, asr_chunks.FLOOR_DB))).silence_seconds == 1.0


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


@pytest.mark.asyncio
async def test_the_last_chunk_keeps_seconds_of_its_own(monkeypatch):
    async def decode(_path, _start, seconds, _out):
        return array("h", [0]) * round(seconds * 160)

    monkeypatch.setattr(asr_chunks, "_decode", decode)
    # The quietest place is the very end of the window searched.
    monkeypatch.setattr(asr_chunks, "find_silence",
                        lambda levels: Cut(len(levels) * 0.02 * 100, 1.0, -60.0))
    duration = asr_chunks.CHUNK_MAX_SECONDS + 5.0
    cuts = await asr_chunks.plan_cuts("x.mp3", duration, "/tmp")
    last = asr_chunks.chunks_for(cuts, duration)[-1]
    assert duration - cuts[-1].at >= 2 * OVERLAP_SECONDS
    assert last.end - last.start >= 3 * OVERLAP_SECONDS


def _long_source(monkeypatch, tmp_path, handler, *, seconds=3000.0, cut=1300.0):
    """A 50-minute file whose chunks are answered by ``handler(index, request)``."""
    audio = tmp_path / "audio.mp3"
    settings = SimpleNamespace(
        asr_backend="openrouter", ffmpeg_bin="ffmpeg", openrouter_api_key="k",
        openrouter_base_url="https://openrouter.test/api/v1", openai_api_key="",
        openrouter_transcribe_model="openai/whisper-large-v3",
        openai_transcribe_model="whisper-1", asr_fallback_to_openai=True)
    calls = []

    async def extract(*_):
        audio.write_bytes(b"0" * int(seconds * transcribe.AUDIO_BYTES_PER_SECOND))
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


BUSY = httpx.Response(503)
# OpenRouter also reports an upstream failure inside a 200 reply.
UPSTREAM = httpx.Response(200, json={"error": {"code": 502, "message": "Provider error"}})
SILENT = httpx.Response(200, json={"text": "", "language": "fr", "words": [], "segments": []})


@pytest.mark.asyncio
@pytest.mark.parametrize("failures", [
    [BUSY], [UPSTREAM], [httpx.Response(400), BUSY],  # a 400 can be a passing one
])
async def test_transient_failures_do_not_lose_the_chunks_already_paid_for(
    monkeypatch, tmp_path, failures
):
    replies = [FIRST, *failures, SECOND]
    calls = _long_source(monkeypatch, tmp_path, lambda i, _: replies[i])
    result = await transcribe.transcribe("unused", language="fr")
    assert len(calls) == len(replies) and len(result.words) == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("replies,expected_calls", [
    ([FIRST, httpx.Response(413)], 2),
    ([FIRST, httpx.Response(200, json={"error": {"code": 402}})], 2),
    ([FIRST, BUSY, BUSY, BUSY], 4),
])
async def test_a_lost_chunk_fails_the_transcription(
    monkeypatch, tmp_path, replies, expected_calls
):
    calls = _long_source(monkeypatch, tmp_path, lambda i, _: replies[i])
    with pytest.raises(RuntimeError, match="openrouter_transcription_http_"):
        await transcribe.transcribe("unused", language="fr")
    assert len(calls) == expected_calls


@pytest.mark.asyncio
@pytest.mark.parametrize("first", [FIRST, SILENT])  # hearing nobody was paid for as well
async def test_a_second_attempt_only_pays_for_the_chunk_that_was_lost(
    monkeypatch, tmp_path, first
):
    memory = JobMemory(tmp_path / "memory")
    replies = [first, BUSY, BUSY, BUSY, SECOND]
    # Two chunks of one length: only their place tells them apart.
    calls = _long_source(monkeypatch, tmp_path, lambda i, _: replies[i], seconds=2600.0)
    with pytest.raises(transcribe.TranscriptionHTTPError):
        await transcribe.transcribe("unused", memory=memory)

    async def elsewhere(*_):
        return [Cut(1400.0, 1.0, -60.0)]

    # Another cut would make the chunk already paid for useless.
    monkeypatch.setattr(asr_chunks, "plan_cuts", elsewhere)
    result = await transcribe.transcribe("unused", memory=memory)
    assert [w.word for w in result.words] == "Merci. On coupe ici. Puis la suite.".split()
    assert result.words[-1].start == pytest.approx(1294 + 3 + 6 * 0.4)
    assert len(calls) == len(replies)
    if first is FIRST:  # and the language it was heard in still holds for the others
        assert b'name="language"\r\n\r\nfr' in calls[-1].content


@pytest.mark.asyncio
@pytest.mark.parametrize("kept", [
    {"duration": 2400.0, "cuts": [{"at": 900.0, "silence_seconds": 1.0, "level_db": -60.0}]},
    {"duration": 3000.0, "cuts": [{"seconds": 900.0}]},
    {"cuts": []},
    [900.0],
])
async def test_cuts_kept_for_another_sound_or_in_another_shape_are_made_again(
    monkeypatch, tmp_path, kept
):
    memory = JobMemory(tmp_path / "memory")
    memory.write("asr_cuts", kept)
    _long_source(monkeypatch, tmp_path, lambda i, _: (FIRST, SECOND)[i])
    assert len((await transcribe.transcribe("unused", memory=memory)).words) == 7
    assert memory.read("asr_cuts")["cuts"][0]["at"] == 1300.0


@pytest.mark.asyncio
async def test_a_thirty_minute_source_is_still_one_request(monkeypatch, tmp_path):
    replies = [BUSY, SECOND]  # and it survives a busy provider too
    calls = _long_source(monkeypatch, tmp_path, lambda i, _: replies[i], seconds=1800.0)
    result = await transcribe.transcribe("unused", language="fr")
    assert len(calls) == 2
    # The source's own opening: "Merci." alone would be junk, this one is a sentence.
    assert result.words[0].word == "Merci."


@pytest.mark.asyncio
@pytest.mark.parametrize("replies,heard", [
    ([FIRST, SILENT], "Merci. On coupe ici."),
    ([SILENT, SECOND], "Merci. On coupe ici. Puis la suite."),
])
async def test_a_chunk_without_speech_does_not_fail_the_source(
    monkeypatch, tmp_path, replies, heard
):
    _long_source(monkeypatch, tmp_path, lambda i, _: replies[i])
    result = await transcribe.transcribe("unused")
    assert [w.word for w in result.words] == heard.split()
    assert (result.language, result.asr_backend) == ("fr", "openrouter")


@pytest.mark.asyncio
@pytest.mark.parametrize("seconds", [1200.0, 3000.0])
async def test_a_source_without_any_speech_says_so(monkeypatch, tmp_path, seconds):
    _long_source(monkeypatch, tmp_path, lambda *_: SILENT, seconds=seconds)
    with pytest.raises(transcribe.NoSpeechError, match="transcription_no_speech"):
        await transcribe.transcribe("unused")


@pytest.mark.asyncio
async def test_a_chunk_opening_on_a_long_silence_is_checked_for_invented_captions(
    monkeypatch, tmp_path
):
    # The first chunk's last word is at 900 s, the second one starts at 1294 s.
    early = _reply(["On", "fait", "une", "pause."], 900.0)
    invented = httpx.Response(200, json={
        "text": "Merci. On reprend.", "language": "fr",
        "words": [{"word": "Merci.", "start": 1.0, "end": 1.4},
                  {"word": "On", "start": 300.0, "end": 300.2},
                  {"word": "reprend.", "start": 300.2, "end": 300.7}],
        "segments": [{"text": "Merci.", "start": 0.0, "end": 3.0},
                     {"text": "On reprend.", "start": 300.0, "end": 300.7}]})
    _long_source(monkeypatch, tmp_path, lambda i, _: (early, invented)[i])
    result = await transcribe.transcribe("unused")
    assert [w.word for w in result.words] == "On fait une pause. On reprend.".split()


@pytest.mark.asyncio
async def test_a_word_both_chunks_heard_is_not_taken_for_an_invented_caption(
    monkeypatch, tmp_path
):
    # The cut is at 1300 s. The first chunk still hears "Merci." at 1301 s, so
    # the second one opens on speech: its own "Merci." is a word, not a caption.
    first = httpx.Response(200, json={
        "text": "On coupe ici. Merci.", "language": "fr",
        "words": [{"word": "On", "start": 1297.0, "end": 1297.3},
                  {"word": "coupe", "start": 1297.4, "end": 1297.7},
                  {"word": "ici.", "start": 1297.8, "end": 1298.1},
                  {"word": "Merci.", "start": 1301.0, "end": 1301.4}],
        "segments": [{"text": "On coupe ici.", "start": 1297.0, "end": 1298.1},
                     {"text": "Merci.", "start": 1301.0, "end": 1301.4}]})
    second = httpx.Response(200, json={
        "text": "Merci. Puis la suite.", "language": "fr",
        "words": [{"word": "Merci.", "start": 7.0, "end": 7.4},
                  {"word": "Puis", "start": 10.0, "end": 10.3},
                  {"word": "la", "start": 10.4, "end": 10.7},
                  {"word": "suite.", "start": 10.8, "end": 11.1}],
        "segments": [{"text": "Merci.", "start": 7.0, "end": 7.4},
                     {"text": "Puis la suite.", "start": 10.0, "end": 11.1}]})
    _long_source(monkeypatch, tmp_path, lambda i, _: (first, second)[i])
    result = await transcribe.transcribe("unused")
    assert [w.word for w in result.words] == "On coupe ici. Merci. Puis la suite.".split()
    assert [s.text for s in result.sentences] == ["On coupe ici.", "Merci.", "Puis la suite."]


@pytest.mark.asyncio
@pytest.mark.parametrize("hint,sent", [
    ("fr", b"fr"), ("fil", b"tl"), ("iw", b"he"),
    ("ku", None),  # Whisper does not know Kurdish: a 400 would fail the job
])
async def test_only_languages_whisper_knows_are_sent(monkeypatch, tmp_path, hint, sent):
    calls = _long_source(monkeypatch, tmp_path, lambda *_: SECOND, seconds=600.0)
    await transcribe.transcribe("unused", language=hint)
    field = b'name="language"\r\n\r\n'
    assert (field + sent in calls[0].content) if sent else field not in calls[0].content


@pytest.mark.asyncio
async def test_a_language_returned_by_name_is_pinned_by_its_code(monkeypatch, tmp_path):
    named = _reply(["Merci.", "On", "coupe", "ici."], 1297.0, language="French")
    calls = _long_source(monkeypatch, tmp_path, lambda i, _: (named, SECOND)[i])
    result = await transcribe.transcribe("unused")
    assert b'name="language"\r\n\r\nfr' in calls[1].content
    assert result.language == "fr"


@pytest.mark.asyncio
@pytest.mark.parametrize("failures", [
    [], [BUSY], [BUSY, UPSTREAM],
    # What sent 85 lab requests to another provider unasked: the first one was busy.
    [httpx.Response(429)], [httpx.Response(429), httpx.Response(429)],
    [httpx.Response(404), httpx.Response(404)],  # it no longer serves the model
    [httpx.ConnectTimeout("no answer"), httpx.ReadTimeout("no answer")],
])
async def test_each_try_names_the_only_provider_allowed_to_answer(
    monkeypatch, tmp_path, failures
):
    """Never a provider OpenRouter picked by itself, and the log says which one."""
    said, warned = [], []
    monkeypatch.setattr(transcribe.log, "info", lambda event, **k: said.append((event, k)))
    monkeypatch.setattr(transcribe.log, "warning", lambda event, **k: warned.append((event, k)))
    replies = [*failures, _reply(["On", "commence."], 3.0, language="French")]

    def answer(i, _):
        if isinstance(replies[i], Exception):
            raise replies[i]
        return replies[i]

    calls = _long_source(monkeypatch, tmp_path, answer, seconds=600.0)
    assert (await transcribe.transcribe("unused")).language == "fr"
    expected = ["deepinfra", "deepinfra", "together"][:len(replies)]
    for call, provider in zip(calls, expected, strict=True):
        assert f'{{"only": ["{provider}"], "allow_fallbacks": false}}'.encode() in call.content
    assert [k["provider"] for event, k in said if event == "transcribe.request"] == expected[-1:]
    # Every failure is logged with the provider that failed, whatever the failure.
    assert [k["provider"] for event, k in warned
            if event in {"transcribe.refused", "transcribe.unreachable"}] == expected[:-1]
    # The provider of last resort never answers without a warning.
    assert [k for event, k in warned if event == "transcribe.last_resort_provider"] == (
        [{"provider": "together", "first_choice": "deepinfra"}] if len(replies) == 3 else [])
    assert len(transcribe.STT_PROVIDER_TRIES) == len(transcribe.RETRY_WAITS_SECONDS) + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, asyncio.CancelledError()])
async def test_a_failed_or_canceled_extraction_leaves_no_file(monkeypatch, tmp_path, failure):
    async def ffmpeg(cmd):
        assert (tmp_path / cmd[-1]).exists()
        if failure:
            raise failure
        return 1, "", "moov atom not found"

    monkeypatch.setattr(transcribe, "_run", ffmpeg)
    monkeypatch.setattr(transcribe.tempfile, "tempdir", str(tmp_path))
    with pytest.raises((RuntimeError, asyncio.CancelledError)):
        await transcribe._extract_audio("source.mp4", "ffmpeg")
    assert list(tmp_path.iterdir()) == []


def test_only_the_first_chunk_is_checked_for_an_invented_opening():
    raw = dict(text="", raw_words=[{"word": "Merci.", "start": 0.1, "end": 0.4}],
               raw_segments=[{"text": "Merci.", "start": 0.1, "end": 0.4}],
               language="fr", backend="openrouter")
    assert transcribe.build_transcript(**raw).words == []
    assert len(transcribe.build_transcript(**raw, opening=False).words) == 1
