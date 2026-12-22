from __future__ import annotations

import asyncio
import itertools
import math
import wave
from array import array
from types import SimpleNamespace

import pytest

from app.models import JobContext, Transcript, TranscriptSentence, TranscriptWord
from app.pipeline import asr_holes, transcribe
from app.pipeline.asr_holes import add_sentences, fill_holes, find_holes, recovered
from app.pipeline.boundaries import build_phrase_index
from app.pipeline.edl_captions import sentence_word_ids

WORD, STEP = 0.25, 0.3


def _say(text, at, step=STEP):
    return [TranscriptWord(word=word, start=at + i * step, end=at + i * step + WORD)
            for i, word in enumerate(text.split())]


def _texts(words):
    return " ".join(w.word for w in words)


# "on ouvre la boutique demain" ends at 1.45; the hole runs to 5.0.
BEFORE = _say("on ouvre la boutique demain", 0.0)
AFTER = _say("et les clients arrivent samedi matin", 5.0)
KNOWN = [*BEFORE, *AFTER]
MISSED = "parce que la peinture sèche encore ce soir"


def _hole(known=KNOWN):
    (hole,) = find_holes(known)
    return hole


def _window(missed, *, before="boutique demain", after="et les clients", shift=0.0, step=STEP):
    """What an ASR writes for the hole and a second on each side."""
    lead, tail = before.split(), after.split()
    return [
        *_say(before, 1.45 + 0.05 - STEP * len(lead) + shift),
        *_say(missed, 1.8 + shift, step),
        *_say(after, 5.0 + shift)[:len(tail)],
    ]


# --- which words are new ----------------------------------------------------


@pytest.mark.parametrize("gap,found", [(1.4, 0), (1.6, 1), (59.0, 1), (61.0, 0)])
def test_a_hole_is_a_gap_of_the_word_clock(gap, found):
    words = [*_say("un deux", 0.0), *_say("trois quatre", 0.55 + gap)]
    assert len(find_holes(words)) == found


def test_what_both_heard_goes_in_as_the_other_one_writes_it():
    again = _window("parce que la peinture sèche encor ce soir")
    other = _window("parce que la peinture sèche encore, ce soir.", shift=0.05)
    words = recovered(again, other, _hole())
    assert _texts(words) == "parce que la peinture sèche encore, ce soir."
    assert words[0].start == pytest.approx(1.85)
    assert all(a.end <= b.start + 1e-9 for a, b in itertools.pairwise(words))


@pytest.mark.parametrize("again,other", [
    ("merci d'avoir regardé cette vidéo", "la la la la la"),  # music
    ("sous-titres réalisés par la communauté", ""),  # silence
    ("", "je ne sais pas trop"),
    ("on aime bien les pommes du verger", "on aime bien tes hommes de berger"),
])
def test_words_they_do_not_agree_on_stay_out(again, other):
    assert recovered(_window(again), _window(other), _hole()) == []


def test_hesitations_and_stutters_stay_out():
    again = _window("parce que la peinture sèche")
    other = _window("euh parce que la la la peinture hum sèche")
    assert _texts(recovered(again, other, _hole())) == "parce que la peinture sèche"


@pytest.mark.parametrize("sides", [
    {"before": "boutique demains"}, {"after": "est les clients"},
    {"before": "boutique demains", "after": "est les clients"},
])
def test_a_known_word_spelled_another_way_does_not_come_twice(sides):
    words = recovered(_window(MISSED), _window(MISSED, **sides), _hole())
    assert _texts(words) == MISSED


def test_another_number_is_not_another_spelling():
    known = [*_say("on vise les", 0.0), *_say("200 euros par mois", 5.0)]
    heard = [*_say("on vise les", 0.0), *_say("900 puis 1200", 1.8),
             *_say("200 euros par mois", 5.0)]
    assert _texts(recovered(heard, heard, _hole(known))) == "900 puis 1200"


def test_a_phrase_said_twice_is_kept():
    # The known words are where the transcript has them, and said again after.
    said = "si la boutique ouvre demain on ouvre la boutique demain soir"
    words = recovered(_window(said), _window(said), _hole())
    assert _texts(words) == said


def test_a_slipped_clock_is_not_a_hole():
    # The transcript puts these words after the hole; they are said inside it.
    said = "et les clients arrivent samedi matin pour voir"
    slipped = _window(said, after="le nouveau magasin")
    assert recovered(slipped, slipped, _hole()) == []


def test_one_word_is_not_worth_a_doubt():
    assert recovered(_window("voilà"), _window("voilà"), _hole()) == []


def test_words_past_the_hole_share_its_end():
    # The known word after the hole starts too early, as large-v3 often puts it.
    known = [*BEFORE, *_say("et les clients", 3.0)]
    heard = [*_say("boutique demain", 0.9), *_say("parce que ça sèche encore", 2.0),
             *_say("et les clients", 3.6)]
    words = recovered(heard, heard, _hole(known))
    assert _texts(words) == "parce que ça sèche encore"
    assert words[-1].end == pytest.approx(3.0)
    assert all(w.end - w.start >= asr_holes.MIN_WORD_SECONDS - 1e-9 for w in words)
    assert all(a.end <= b.start + 1e-9 for a, b in itertools.pairwise(words))


# --- sentences --------------------------------------------------------------


def _sentence(words):
    return TranscriptSentence(start=words[0].start, end=words[-1].end, text=_texts(words))


@pytest.mark.parametrize("before,missed,after,expected", [
    # Complete on its own.
    ("On ouvre demain.", "La peinture sèche.", "Les clients arrivent.",
     ["On ouvre demain.", "La peinture sèche.", "Les clients arrivent."]),
    # The end of it runs into the next sentence.
    ("On ouvre demain.", "La peinture sèche. Et puis", "les clients arrivent.",
     ["On ouvre demain.", "La peinture sèche.", "Et puis les clients arrivent."]),
    # It finishes the sentence before.
    ("On ouvre demain", "si la peinture sèche.", "Les clients arrivent.",
     ["On ouvre demain si la peinture sèche.", "Les clients arrivent."]),
    # One sentence all along.
    ("On ouvre demain", "si la peinture sèche", "avant ce soir.",
     ["On ouvre demain si la peinture sèche avant ce soir."]),
])
def test_recovered_words_belong_to_sentences(before, missed, after, expected):
    left, new, right = _say(before, 0.0), _say(missed, 1.6), _say(after, 5.0)
    known = [*left, *right]
    sentences = add_sentences([_sentence(left), _sentence(right)], new, _hole(known))
    assert [s.text for s in sentences] == expected
    assert all(a.end <= b.start for a, b in itertools.pairwise(sentences))

    words = [*left, *new, *right]
    transcript = Transcript(text="", words=words, sentences=sentences)
    assert None not in sentence_word_ids(transcript)
    phrases = build_phrase_index(words, sentences).phrases
    assert [_texts(words[a:b + 1]) for a, b in phrases] == expected


def test_a_sentence_that_already_covers_the_hole_is_left_alone():
    whole = [TranscriptSentence(start=0.0, end=7.0, text="On ouvre demain les clients.")]
    assert add_sentences(whole, _say("si ça sèche", 2.0), _hole()) == whole
    assert add_sentences([], _say("si ça sèche", 2.0), _hole()) == []


# --- hearing ----------------------------------------------------------------


def _tone(spans, seconds):
    """16 kHz PCM: a tone inside ``spans``, near silence elsewhere."""
    rate = asr_holes.SAMPLE_RATE
    return array("h", (
        int((8000 if any(a <= i / rate < b for a, b in spans) else 8)
            * math.sin(2 * math.pi * 220 * i / rate))
        for i in range(int(seconds * rate)))).tobytes()


@pytest.fixture
def source(monkeypatch):
    """Four phrases and three holes: speech, silence, speech."""
    words = [*_say("un deux trois quatre", 0.0), *_say("cinq six sept huit", 4.0),
             *_say("neuf dix onze douze", 8.0), *_say("treize quatorze quinze", 12.0)]
    pcm = _tone([(0.0, 5.2), (8.0, 14.0)], 14.0)

    async def ffmpeg(cmd):
        with open(cmd[-1], "wb") as fh:
            fh.write(pcm)
        return 0, "", ""

    monkeypatch.setattr(asr_holes, "_run", ffmpeg)
    return Transcript(text="avant", words=words, sentences=[_sentence(words)], language="fr")


def _ear(heard, seen=None):
    """An ASR that writes ``heard`` one second into the file, whatever it holds."""
    async def hear(path):
        with wave.open(path, "rb") as wav:
            assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
            if seen is not None:
                seen.append(round(wav.getnframes() / wav.getframerate(), 2))
        return _say(heard, 1.2)
    return hear


@pytest.mark.asyncio
async def test_only_holes_as_loud_as_speech_are_heard(source):
    seen = []
    filled = await fill_holes(source, "audio.mp3", _ear("alors voilà", seen), _ear("alors voilà"))
    assert seen == [4.85, 4.85]  # not the silent hole between "huit" and "neuf"
    assert _texts(filled.words) == (
        "un deux trois quatre alors voilà cinq six sept huit neuf dix onze douze "
        "alors voilà treize quatorze quinze")
    # On the source's clock: 1.2 s into a window that opens one second early.
    assert filled.words[4].start == pytest.approx(1.15 - 1.0 + 1.2)
    assert source.words[4].word == "cinq" and source.text == "avant"


@pytest.mark.asyncio
async def test_the_second_asr_is_not_paid_for_nothing(source):
    async def never(_):
        raise AssertionError("nothing to confirm")

    assert await fill_holes(source, "audio.mp3", _ear(""), never) is source


@pytest.mark.asyncio
async def test_a_failed_request_leaves_its_hole_only(source):
    heard = _ear("alors voilà")
    calls = itertools.count()

    async def flaky(path):
        if next(calls) == 0:
            raise RuntimeError("503")
        return await heard(path)

    filled = await fill_holes(source, "audio.mp3", heard, flaky)
    assert len(filled.words) == len(source.words) + 2

    async def broken(_):
        raise RuntimeError("503")

    assert await fill_holes(source, "audio.mp3", broken, heard) is source


@pytest.mark.asyncio
async def test_a_late_answer_is_not_waited_for(monkeypatch, source):
    monkeypatch.setattr(asr_holes, "STEP_SECONDS", 0.05)
    stopped = []

    async def slow(_):
        try:
            await asyncio.sleep(30)
        finally:
            stopped.append(True)

    assert await fill_holes(source, "audio.mp3", slow, slow) is source
    assert stopped == [True, True]


@pytest.mark.asyncio
async def test_a_source_full_of_pauses_has_its_longest_holes_heard(monkeypatch, source):
    monkeypatch.setattr(asr_holes, "MAX_HOLES", 1)
    source.words[-3:] = _say("treize quatorze quinze", 12.05)
    seen = []
    await fill_holes(source, "audio.mp3", _ear("", seen), _ear(""))
    assert seen == [4.9]


# --- in the transcription step ----------------------------------------------


@pytest.fixture
def step(monkeypatch, tmp_path):
    """transcribe() with a fake ASR; ``step(on, fill)`` runs it."""
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"mp3")
    transcript = Transcript(text="un deux", words=_say("un deux", 0.0), language="fr",
                            asr_backend="openrouter")

    async def extract(*_):
        return str(audio)

    async def heard(*_a, **_k):
        return transcript

    async def run(on, fill):
        monkeypatch.setattr(transcribe, "get_settings", lambda: SimpleNamespace(
            asr_backend="openrouter", ffmpeg_bin="ffmpeg", openai_api_key="sk",
            openrouter_transcribe_model="openai/whisper-large-v3",
            openai_transcribe_model="whisper-1", asr_fallback_to_openai=True,
            asr_fill_holes=on, asr_holes_model="second/ear"))
        monkeypatch.setattr(asr_holes, "fill_holes", fill)
        ctx = JobContext(job_id="j", user_id="u", campaign={}, source_url="",
                         target_clip_count=1, workdir=str(tmp_path))
        ctx.model_trace = {"fallback_used": False,
                           "stages": {"transcription": {"calls": [], "status": ""}}}
        result = await transcribe.transcribe("video.mp4", trace_ctx=ctx)
        return result, ctx.model_trace["stages"]["transcription"]["calls"]

    monkeypatch.setattr(transcribe, "_extract_audio", extract)
    monkeypatch.setattr(transcribe, "_transcribe_openrouter", heard)
    return SimpleNamespace(run=run, transcript=transcript, audio=audio)


@pytest.mark.asyncio
async def test_off_the_transcript_is_the_asrs(step):
    async def never(*_):
        raise AssertionError("ASR_FILL_HOLES is off")

    result, calls = await step.run(False, never)
    assert result is step.transcript
    assert [c["operation"] for c in calls] == ["transcribe"]


@pytest.mark.asyncio
async def test_on_the_holes_are_heard_by_both_models(monkeypatch, step):
    asked = []

    async def request(path, _settings, language, model):
        asked.append((path, language, model))
        return {"words": [{"word": " oui", "start": 0.0, "end": 0.2}]}

    async def fill(transcript, audio_path, again, other):
        assert transcript is step.transcript and step.audio.exists()
        assert _texts([*await again("a.wav"), *await other("a.wav")]) == "oui oui"
        return Transcript(text="rempli", words=[])

    monkeypatch.setattr(transcribe, "_openrouter_stt", request)
    result, calls = await step.run(True, fill)
    assert result.text == "rempli" and not step.audio.exists()
    assert asked == [("a.wav", "fr", "openai/whisper-large-v3"), ("a.wav", "fr", "second/ear")]
    assert [(c["operation"], c["requested_model"], c["status"]) for c in calls] == [
        ("transcribe", "openai/whisper-large-v3", "succeeded"),
        ("fill_holes", "second/ear", "succeeded")]


@pytest.mark.asyncio
async def test_a_failure_costs_neither_the_transcript_nor_a_fallback(step):
    async def fail(*_):
        raise OSError("disk full")

    result, calls = await step.run(True, fail)
    assert result is step.transcript and not step.audio.exists()
    assert [c["status"] for c in calls] == ["succeeded", "failed"]
    assert not any(c["fallback"] for c in calls)
