"""Captions proofread by ear: strict rules on the words, no freedom on the clock."""

import asyncio
import itertools
import json
import shutil
import wave
from dataclasses import replace

import httpx
import pytest

from app.golden.budget import Budget
from app.models import MontageCandidate, MontageSegment, Transcript, TranscriptWord
from app.pipeline import caption_proof
from app.pipeline.caption_proof import proofread_captions, sounds_like, spread
from app.pipeline.clip_render import prepare_candidate_edit
from app.providers import openrouter
from app.providers.base import LLMCallResult, ProviderError
from app.providers.openrouter import OpenRouterProvider

SPOKEN = (
    "Alors voilà, c'est pour ça que mots art étou ils sont tous là. "
    "On a rendez -vous demain matin avec dix personnes et il veut pas venir. "
    "Le projet parmitou les autres avance bien depuis deux ans maintenant."
).split()


def transcript(tokens=SPOKEN):
    return Transcript(
        text=" ".join(tokens),
        words=[TranscriptWord(token, i * 0.3, i * 0.3 + 0.25) for i, token in enumerate(tokens)],
        language="fr",
    )


def prepared_edit(spoken, *windows, captioned=None):
    """The real compiler's edit over the word ranges ``windows``."""
    windows = windows or ((0, len(spoken.words) - 1),)
    segments = [
        MontageSegment(role="hook", start=spoken.words[a].start, end=spoken.words[b].end)
        for a, b in windows
    ]
    return prepare_candidate_edit(
        MontageCandidate("t", "h", segments, "r", 50, {}), spoken,
        source_duration_seconds=60.0, framings=[("fit_blur", 0.5)] * len(segments),
        source_captioned=captioned, min_clip_seconds=1,
    )


def fix(first, last, heard, said, *, confidence=0.96, name=False):
    return {"from": first, "to": last, "heard": heard, "said": said,
            "name": name, "confidence": confidence}


class FakeEar:
    def __init__(self, *corrections, payload=None, error=None):
        self.payload = payload if payload is not None else {"corrections": list(corrections)}
        self.error = error
        self.calls = []

    async def audio_json(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return LLMCallResult(self.payload, tokens_in=2000, tokens_out=1000, model="m")


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    settings = caption_proof.get_settings().model_copy(update={"caption_proof_enabled": True})
    monkeypatch.setattr(caption_proof, "get_settings", lambda: settings)

    async def audio(source, ranges, workdir):
        return b"RIFF"

    monkeypatch.setattr(caption_proof, "_audio", audio)
    return settings


async def proofread(ear, prepared=None, spoken=None, names=None):
    spoken = spoken or transcript()
    prepared = prepared or prepared_edit(spoken)
    after, record = await proofread_captions(
        prepared, source="s.mp4", transcript=spoken, workdir="/tmp",
        names={} if names is None else names, provider=ear)
    return prepared, after, record


def shown(prepared):
    return [word for cue in prepared.captions.cues for word in cue.words]


def text(prepared):
    return " ".join(word.text for word in shown(prepared))


def reasons(record):
    return [one["reason"] for one in record["refused"]]


async def test_off_by_default_sends_nothing(monkeypatch, enabled):
    assert type(enabled).model_fields["caption_proof_enabled"].default is False
    off = enabled.model_copy(update={"caption_proof_enabled": False})
    monkeypatch.setattr(caption_proof, "get_settings", lambda: off)
    ear = FakeEar(fix(7, 9, "mots art étou", "Mozart et tout", name=True))
    before, after, record = await proofread(ear)
    assert after is before and record is None and ear.calls == []


async def test_a_mangled_name_is_corrected_and_no_time_moves():
    ear = FakeEar(fix(7, 9, "mots art étou", "Mozart et tout", name=True))
    before, after, record = await proofread(ear)
    assert "pour ça que Mozart et tout ils sont" in text(after)
    assert [(w.timeline_in_ms, w.timeline_out_ms, w.word_id) for w in shown(after)] == [
        (w.timeline_in_ms, w.timeline_out_ms, w.word_id) for w in shown(before)]
    assert after.edl is before.edl and after.qc is before.qc
    assert record["corrections"] == [{
        "word_ids": [6, 7, 8], "heard": "mots art étou", "said": "Mozart et tout",
        "confidence": 0.96}]
    # 2,000 tokens in and 1,000 out at the lock's gemini-3.8-flash price.
    assert (record["status"], record["changed_words"], record["cost_usd"]) == ("ok", 3, 0.00525)


async def test_the_model_gets_numbered_words_and_the_names_of_the_job():
    ear = FakeEar()
    before, after, record = await proofread(ear, names={"mosar": "Mozart"})
    sent = ear.calls[0]
    assert after is before and record["changed_words"] == 0
    assert "\n1 Alors\n2 voilà,\n" in sent["user_text"]
    assert "Mozart" in sent["user_text"] and "language: fr" in sent["user_text"]
    assert sent["audio_wav"] == b"RIFF"


async def test_two_tokens_merge_and_the_first_takes_the_time_of_both():
    ear = FakeEar(fix(16, 17, "rendez -vous", "rendez-vous"))
    before, after, _ = await proofread(ear)
    old = {w.word_id: w for w in shown(before)}
    merged = next(w for w in shown(after) if w.text == "rendez-vous")
    assert (merged.timeline_in_ms, merged.timeline_out_ms) == (
        old[15].timeline_in_ms, old[16].timeline_out_ms)
    assert len(shown(after)) == len(shown(before)) - 1


async def test_a_merge_across_two_cues_leaves_no_empty_cue():
    spoken = transcript("demain matin on va sortir dans Paris avec para plu ie".split())
    before, after, _ = await proofread(
        FakeEar(fix(9, 11, "para plu ie", "parapluie")), prepared_edit(spoken), spoken)

    def cues(prepared):
        return [" ".join(word.text for word in cue.words) for cue in prepared.captions.cues]

    assert cues(before) == ["demain matin on", "va sortir dans", "Paris avec para", "plu ie"]
    assert cues(after) == ["demain matin on", "va sortir dans", "Paris avec parapluie"]
    assert after.captions.cues[2].timeline_out_ms == before.captions.cues[3].timeline_out_ms
    assert after.captions.cues[2].cue_id == before.captions.cues[2].cue_id


async def test_a_word_the_plan_does_not_show_as_heard_is_left_alone():
    spoken = transcript()
    edit = prepared_edit(spoken)
    cues = tuple(replace(cue, words=tuple(
        replace(word, text="███") if word.word_id == 7 else word for word in cue.words
    )) for cue in edit.captions.cues)
    edit = replace(edit, captions=replace(edit.captions, cues=cues))
    _, after, _ = await proofread(
        FakeEar(fix(7, 9, "mots art étou", "Mozart et tout", name=True)), edit, spoken)
    assert "que mots ███ étou ils" in text(after)


async def test_a_split_token_shares_its_time_by_length():
    ear = FakeEar(fix(30, 30, "parmitou", "parmi tous"))
    before, after, _ = await proofread(ear)
    whole = next(w for w in shown(before) if w.text == "parmitou")
    first, second = (w for w in shown(after) if w.word_id == whole.word_id)
    assert (first.text, second.text) == ("parmi", "tous")
    assert first.timeline_in_ms == whole.timeline_in_ms
    assert second.timeline_out_ms == whole.timeline_out_ms
    length = whole.timeline_out_ms - whole.timeline_in_ms
    assert first.timeline_out_ms == second.timeline_in_ms == (
        whole.timeline_in_ms + round(length * 5 / 9))


async def test_only_the_words_that_differ_change_and_keep_their_punctuation():
    spoken = transcript(
        "Bon alors le blaquefridet, c'est demain. Près moi un sac pour les courses".split())
    _, after, record = await proofread(FakeEar(
        fix(2, 5, "alors le blaquefridet c'est", "alors le Black Friday c'est", name=True),
        fix(7, 8, "Près moi", "prête moi"),
    ), prepared_edit(spoken), spoken)
    assert text(after) == (
        "Bon alors le Black Friday, c'est demain. Prête moi un sac pour les courses")
    assert [one["heard"] for one in record["corrections"]] == ["blaquefridet,", "Près"]


async def test_a_sign_stays_with_its_word():
    spoken = transcript(
        ["et", "là", "tu", "dis", "« mots", "art", "étou ?", *"et puis voilà c'est fini".split()])
    _, after, _ = await proofread(
        FakeEar(fix(5, 7, "mots art étou", "Mozart et tout", name=True)),
        prepared_edit(spoken), spoken)
    assert [w.text for w in shown(after)][4:7] == ["« Mozart", "et", "tout ?"]
    _, after, _ = await proofread(
        FakeEar(fix(7, 7, "étou", "et tout")), prepared_edit(spoken), spoken)
    assert [w.text for w in shown(after)][6:8] == ["et", "tout ?"]


async def test_a_mangled_name_may_sound_less_alike_than_a_misheard_word():
    spoken = transcript("et là tu vois nappe au long qui arrive avec son cheval blanc".split())
    edit = prepared_edit(spoken)
    _, after, _ = await proofread(
        FakeEar(fix(5, 7, "nappe au long", "Napoléon", name=True)), edit, spoken)
    assert "tu vois Napoléon qui arrive" in text(after)
    _, after, record = await proofread(
        FakeEar(fix(5, 7, "nappe au long", "Napoléon")), edit, spoken)
    assert after is edit and reasons(record) == ["sounds_different"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (fix(7, 9, "mots art étou", "Mozart et tout", name=True, confidence=0.89), "unsure"),
        (fix(7, 9, "mots art étou", "les milliardaires américains"), "sounds_different"),
        (fix(7, 9, "mots art étou", "un film sur Napoléon", name=True), "sounds_different"),
        (fix(10, 12, "ils sont tous", "ils sont vraiment tous"), "added_or_dropped_words"),
        (fix(1, 2, "Alors voilà", "voilà"), "added_or_dropped_words"),
        (fix(21, 21, "dix", "six"), "number_or_negation"),
        (fix(24, 26, "il veut pas", "il veut bas", confidence=0.9), "number_or_negation"),
        (fix(24, 26, "il veut pas", "il veut"), "added_or_dropped_words"),
        (fix(16, 17, "rendez vous", "Rendez Vous,"), "same_words"),
        (fix(90, 91, "ils sont", "ils ont"), "unknown_words"),
        (fix(4, 6, "mots art étou", "Mozart et tout", name=True), "unknown_words"),
        (fix(0, 1, "Alors", "alors"), "unknown_words"),
        (fix(9, 7, "mots art étou", "Mozart et tout", name=True), "unknown_words"),
        (fix(12, 13, "tous là.", "tousensembledanslamaisonla"), "sounds_different"),
        (fix(7, 9, "mots art étou", ""), "added_or_dropped_words"),
        ({"from": "7", "heard": "mots", "said": "maux", "confidence": 1}, "unknown_words"),
        (fix(7, 7, "mots", "maux", confidence=float("nan")), "unsure"),
    ],
)
async def test_a_doubtful_change_leaves_the_asr_words(change, reason):
    before, after, record = await proofread(FakeEar(change))
    assert after is before
    assert record["corrections"] == [] and reasons(record) == [reason]


async def test_numbers_and_negations_never_change():
    spoken = transcript(
        "fin 1998, avec cent personne qui mangent où non et que je n'arrive pas à 100 €".split())
    # The real model proposed such changes with 0.95 and more: all were wrong.
    before, after, record = await proofread(FakeEar(
        fix(2, 2, "1998", "1996", confidence=0.99),
        fix(4, 5, "cent personne", "sans personne", confidence=0.99),
        fix(7, 9, "mangent où non", "mangeront", confidence=0.99),
        fix(13, 13, "n'arrive", "j'arrive", confidence=0.99),
        fix(16, 16, "100", "cent", confidence=0.99),
    ), prepared_edit(spoken), spoken)
    assert after is before and reasons(record) == ["number_or_negation"] * 5


async def test_a_name_gets_its_capitals_and_nothing_else_does():
    spoken = transcript(
        "on a vu rome, puis naples et puis venise hier, voilà. Rome est belle".split())
    edit = prepared_edit(spoken)
    _, after, record = await proofread(FakeEar(
        fix(3, 7, "vu rome puis naples et", "vu Rome puis Naples et", name=True),
        fix(9, 9, "venise", "Venise", name=True),
        fix(11, 11, "voilà.", "Voilà"),
        fix(12, 12, "Rome", "rome", name=True),
    ), edit, spoken)
    assert text(after) == "on a vu Rome, puis Naples et puis Venise hier, voilà. Rome est belle"
    assert record["changed_words"] == 3 and reasons(record) == ["same_words", "same_words"]


@pytest.mark.parametrize(
    ("heard", "said"),
    [("le gâteau", "des gâteaux"), ("me parle", "de me parler"), ("de", "des"),
     ("chanson", "chansons"), ("mangé", "à manger")],
)
async def test_grammar_is_not_tidied_up(heard, said):
    spoken = transcript([*"alors là on voit bien que c'est".split(), *heard.split(),
                         *"mais bon on verra plus tard".split()])
    before, after, record = await proofread(
        FakeEar(fix(8, 7 + len(heard.split()), heard, said)), prepared_edit(spoken), spoken)
    assert after is before and reasons(record) == ["grammar"]


async def test_an_accent_may_change_a_word():
    spoken = transcript("dis-moi si tu viens où pas demain soir, enfin voilà quoi".split())
    _, after, _ = await proofread(FakeEar(fix(5, 5, "où", "ou")), prepared_edit(spoken), spoken)
    assert "tu viens ou pas" in text(after)


async def test_a_token_too_long_for_a_caption_is_refused():
    spoken = transcript(
        "voici anticonstitutionnelle ment un mot que personne ne dit jamais ici".split())
    before, after, record = await proofread(FakeEar(
        fix(2, 3, "anticonstitutionnelle ment", "anticonstitutionnellement"),
    ), prepared_edit(spoken), spoken)
    assert "anticonstitutionnellement" in text(after)  # 25 characters: the longest shown
    assert record["changed_words"] == 2
    _, after, record = await proofread(FakeEar(
        fix(2, 3, "anticonstitutionnelle ment", "anticonstitutionnellementt"),
    ), prepared_edit(spoken), spoken)
    assert after is not before and reasons(record) == ["too_long_for_a_caption"]


async def test_a_rewrite_is_refused_as_a_whole():
    changes = [fix(n, n, token, "z" + token.strip(".,")) for n, token in enumerate(SPOKEN, 1)
               if len(token) > 4 and token.strip(".,").isalpha()][:7]
    before, after, record = await proofread(FakeEar(*changes))
    assert after is before
    assert set(reasons(record)) == {"too_many_changes"} and len(record["refused"]) == 7


async def test_overlapping_changes_keep_the_most_certain():
    _, after, record = await proofread(FakeEar(
        fix(9, 9, "étou", "atout", confidence=0.92),
        fix(7, 9, "mots art étou", "Mozart et tout", name=True),
    ))
    assert "Mozart et tout" in text(after) and reasons(record) == ["overlap"]


async def test_a_name_keeps_one_spelling_through_the_job():
    names = {}
    await proofread(FakeEar(
        fix(7, 9, "mots art étou", "Mozart et tout", name=True)), names=names)
    _, after, _ = await proofread(FakeEar(
        fix(7, 9, "mots art étou", "Mosart et tout", name=True)), names=names)
    assert "Mozart et tout" in text(after)
    assert list(names.values()) == ["Mozart"]


async def test_a_change_that_would_double_the_word_before_is_refused():
    spoken = transcript("on parle de la gronomie, et puis je... suit content de tout ça".split())
    edit = prepared_edit(spoken)
    before, after, record = await proofread(
        FakeEar(fix(5, 5, "gronomie", "l'agronomie")), edit, spoken)
    assert after is before and reasons(record) == ["repeats_the_word_before"]
    _, after, _ = await proofread(FakeEar(
        fix(4, 5, "la gronomie", "l'agronomie"),
        fix(9, 9, "suit", "suis"),  # no capital after "je...": the ASR wrote none
    ), edit, spoken)
    assert text(after) == "on parle de l'agronomie, et puis je... suis content de tout ça"


async def test_a_name_the_asr_already_wrote_is_left_alone():
    spoken = transcript("on a vu Vega Noire hier. Rin brandt peint et puis Léa Roi".split())
    edit = prepared_edit(spoken)
    _, after, record = await proofread(FakeEar(
        fix(4, 5, "Vega Noire", "VegaNoir", name=True),
        fix(12, 13, "Léa Roi", "Léa Rouat", name=True),
        # "Rin" owes its capital to the sentence it opens.
        fix(7, 8, "Rin brandt", "Rembrandt", name=True),
    ), edit, spoken)
    assert text(after) == "on a vu Vega Noire hier. Rembrandt peint et puis Léa Roi"
    assert reasons(record) == ["already_a_name", "already_a_name"]


async def test_a_refused_name_teaches_no_spelling():
    names = {}
    await proofread(FakeEar(
        fix(7, 9, "mots art étou", "Mozart et tout", name=True, confidence=0.5),
    ), names=names)
    assert names == {}


@pytest.mark.parametrize(
    "ear",
    [
        FakeEar(error=ProviderError("down", kind="http")),
        FakeEar(error=TimeoutError()),
        FakeEar(payload={"text": "voilà"}),
        FakeEar(payload="nonsense"),
    ],
)
async def test_a_failed_call_leaves_the_clip_as_it_was(ear):
    before, after, record = await proofread(ear)
    assert after is before
    assert record["status"] == "failed" and record["error_type"]


async def test_a_slow_answer_is_given_up(monkeypatch):
    monkeypatch.setattr(caption_proof, "CALL_TIMEOUT_SECONDS", 0.01)

    class Slow(FakeEar):
        async def audio_json(self, **kwargs):
            await asyncio.sleep(5)

    before, after, record = await proofread(Slow())
    assert after is before and record["error_type"] == "TimeoutError"


async def test_source_captioned_shots_are_not_sent():
    spoken = transcript()
    ear = FakeEar()
    edit = prepared_edit(spoken, (0, 12), (13, 26), captioned=[True, False])
    await proofread(ear, edit, spoken)
    assert "1 On\n2 a\n3 rendez" in ear.calls[0]["user_text"]
    assert "Alors" not in ear.calls[0]["user_text"]
    edit = prepared_edit(spoken, (0, 12), (13, 26), captioned=[True, True])
    _, _, record = await proofread(ear, edit, spoken)
    assert record is None and len(ear.calls) == 1


async def test_a_change_never_crosses_a_cut_between_shots():
    spoken = transcript()
    edit = prepared_edit(spoken, (0, 12), (13, 26))
    before, after, record = await proofread(
        FakeEar(fix(13, 14, "là. On", "l'allons")), edit, spoken)
    assert after is before and reasons(record) == ["unknown_words"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg is required")
async def test_the_audio_sent_is_the_exact_ranges_16k_mono(tmp_path, monkeypatch):
    monkeypatch.undo()
    source = tmp_path / "source.wav"
    with wave.open(str(source), "wb") as out:
        out.setparams((2, 2, 48_000, 0, "NONE", ""))
        out.writeframes(b"".join(
            int(second * 1000).to_bytes(2, "little", signed=True) * 2 * 48_000
            for second in range(10)))
    ranges = [caption_proof._Range(2.0, 3.0, 0, 3), caption_proof._Range(7.25, 9.0, 8, 12)]
    audio = await caption_proof._audio(str(source), ranges, str(tmp_path))
    (tmp_path / "sent.wav").write_bytes(audio)
    with wave.open(str(tmp_path / "sent.wav")) as sent:
        assert (sent.getframerate(), sent.getnchannels()) == (16_000, 1)
        samples = memoryview(sent.readframes(sent.getnframes())).cast("h")
    assert len(samples) == pytest.approx((1.0 + 0.5 + 1.75 + 0.5) * 16_000, abs=32)
    assert samples[8_000] == pytest.approx(2000, abs=5)
    assert samples[24_000 + 4_000] == pytest.approx(7000, abs=5)
    assert samples[24_000 + 20_000] == pytest.approx(8000, abs=5)
    assert list(tmp_path.glob("proof_*")) == []


async def test_openrouter_sends_the_audio_natively(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '{"corrections": []}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 5}})

    provider = OpenRouterProvider()
    monkeypatch.setattr(provider, "_client", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://example.com"))
    monkeypatch.setattr(openrouter.asyncio, "sleep", lambda *_: None)
    result = await provider.audio_json(
        model="google/gemini-3.8-flash", system="s", user_text="u", audio_wav=b"RIFF",
        reasoning_effort="low")
    assert result.payload == {"corrections": []}
    body = json.loads(requests[0].content)
    assert body["messages"][1]["content"][0] == {
        "type": "input_audio", "input_audio": {"data": "UklGRg==", "format": "wav"}}
    assert body["max_tokens"] >= 6000 and body["reasoning"] == {"effort": "low"}


@pytest.mark.parametrize(
    ("heard", "said"),
    [("mots art étou", "Mozart et tout"), ("c'est", "sait"), ("sans", "cent"),
     ("mais", "mes"), ("bête au vent", "Beethoven"), ("para pluie", "parapluie"),
     ("peut", "peux"), ("un tel ligent", "intelligent"), ("ce", "se"), ("parlent", "parle")],
)
def test_mishearings_sound_alike(heard, said):
    assert sounds_like(heard, said) >= caption_proof.MIN_SOUND


@pytest.mark.parametrize(
    ("heard", "said"),
    [("argent", "fric"), ("beaucoup", "plein"), ("boîte", "entreprise"), ("la", "le"),
     ("je", "tu"), ("euros", "dollars"), ("pas", "plus"), ("ma", "sa")],
)
def test_other_words_do_not(heard, said):
    assert sounds_like(heard, said) < caption_proof.MIN_SOUND


@pytest.mark.parametrize(
    ("heard", "said", "texts"),
    [
        (["rendez", "-vous", "la"], ["rendez-vous", "là"], ["rendez-vous", "", "là"]),
        (["bille", "gaitse", "étou"], "Bill Gates et tout".split(), ["Bill", "Gates", "et tout"]),
        (["parmitou"], ["parmi", "tous"], ["parmi tous"]),
        (["a", "b"], ["c", "d"], ["c", "d"]),
        (["pa", "ra", "pluie"], ["parapluie"], ["parapluie", "", ""]),
    ],
)
def test_said_words_lie_where_they_sound(heard, said, texts):
    assert spread(heard, said) == texts


def test_every_token_gets_exactly_one_text():
    for tokens, words in itertools.product(range(1, 7), repeat=2):
        texts = spread([f"a{i}" for i in range(tokens)], [f"b{i}" for i in range(words)])
        assert len(texts) == tokens and texts[0]
        assert " ".join(filter(None, texts)).split() == [f"b{i}" for i in range(words)]


def test_golden_budget_prices_the_audio_by_its_length(tmp_path):
    budget = Budget("1", tmp_path / "budget.json",
                    {"google/gemini-3.8-flash": {"input": "0.000001", "output": "0.000004"}})
    minute = "A" * (60 * 16_000 * 2 * 4 // 3)
    _, stage, amount = budget.quote({
        "model": "google/gemini-3.8-flash", "max_tokens": 1000,
        "messages": [{"role": "user", "content": [
            {"type": "input_audio", "input_audio": {"data": minute, "format": "wav"}}]}]})
    assert stage == "caption_proof"
    assert 0.004 < float(amount) < 0.02
