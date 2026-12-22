"""The compile rules of the editing tools: what is refused, and where each tool
lands on the frames of the clip."""

import hashlib
import math
import re
from dataclasses import replace
from itertools import pairwise

import pytest

from app.models import MontageCandidate, MontageSegment, Transcript, TranscriptWord
from app.pipeline import audio_assets, edl_render
from app.pipeline.clip_render import ClipRejected, prepare_candidate_edit, render_prepared_candidate
from app.pipeline.edl import CropSpan
from app.pipeline.edl_captions import render_ass
from app.pipeline.edl_render import EDLRenderError, compile_ffmpeg_render_plan, joint_fades
from app.pipeline.onset import LeadDecision
from app.pipeline.treatment_graph import (
    ShotLight,
    ShotPictures,
    ZoomAnchor,
    own_frames,
    zoom_expression,
)
from app.pipeline.treatments import (
    REJECTIONS,
    CompiledZoom,
    ShotLabel,
    ShotSound,
    ShotTreatment,
    ZoomKey,
    scale_at,
    sound_budget,
)

# Forty words of 440 ms, one every half second.
WORDS = 40


def transcript(**changed: TranscriptWord) -> Transcript:
    words = [changed.get(f"word{i}") or TranscriptWord(f"word{i}", i * 0.5, i * 0.5 + 0.44)
             for i in range(WORDS)]
    return Transcript(" ".join(word.word for word in words), words)


def edit(*treatments, spans=((4, 9), (20, 25), (10, 15)), words=None, **options):
    """Three shots of six words each, out of source order."""
    spoken = words or transcript()
    shots = [MontageSegment("beat", spoken.words[a].start, spoken.words[b].end)
             for a, b in spans]
    options.setdefault("framings", [("face_crop", 0.5)] * len(shots))
    return prepare_candidate_edit(
        MontageCandidate("Edit", None, shots, "why", 80, {}), spoken,
        min_clip_seconds=1, max_clip_seconds=60,
        **{"source_duration_seconds": 20, "min_segment_seconds": 0.4, **options},
        treatments=[t or ShotTreatment() for t in treatments] if treatments else None,
    )


def refusal(*treatments, **options) -> str:
    with pytest.raises(ClipRejected) as caught:
        edit(*treatments, **options)
    return str(caught.value)


def dialogue(prepared, style: str) -> list[str]:
    return [line for line in render_ass(prepared.captions).splitlines()
            if line.startswith("Dialogue") and f",{style}," in line]


# --- no treatment, no change ----------------------------------------------------


def test_an_edit_without_treatments_is_byte_identical():
    """Pinned before the tools existed: graphs and captions of a plain edit."""
    prepared = prepare_candidate_edit(
        MontageCandidate("Beats", None, [
            MontageSegment("setup", 15.0, 16.44),
            MontageSegment("transition", 1.0, 2.44),
            MontageSegment("payoff", 3.0, 13.44),
        ], "A planned edit.", 80, {}),
        transcript(), source_duration_seconds=20, min_segment_seconds=1.0,
        framings=[("face_crop", 0.4), ("fit_blur", 0.5), ("face_crop", 0.62)],
        transitions=["white_dip", "cut"], source_captioned=[False, True, False],
        leads=[LeadDecision("silence", 60, None, 60, 60), LeadDecision("asr", 0, None, 0, 0),
               LeadDecision("acoustic_onset", 0, 2960, 60, 40)],
    )
    plan = compile_ffmpeg_render_plan(prepared.edl, transcript())
    texts = (
        plan.filter_complex,
        plan.audio_filter_complex,
        compile_ffmpeg_render_plan(
            prepared.edl, transcript(), source_has_audio=False).filter_complex,
        render_ass(prepared.captions, hook_text="Ils ont tout perdu\nPuis un client revient",
                   hook_seconds=2.5),
        render_ass(prepared.captions),
    )
    assert [hashlib.sha256(text.encode()).hexdigest()[:16] for text in texts] == [
        "de3cb9c4f1cfabf8", "45e9fff7f226cdbb", "27ae3402f69961ee",
        "3a1c419d1934e2b0", "a000b236980164b8",
    ]
    assert prepared.edl.sounds == () and prepared.audio_plan is None


def test_neutral_treatments_change_nothing():
    plain, neutral = edit(), edit(None, None, None)
    assert neutral.edl == plain.edl
    assert render_ass(neutral.captions) == render_ass(plain.captions)


# --- refusals -------------------------------------------------------------------


@pytest.mark.parametrize("treatment,code", [
    (ShotTreatment(speed=1.5), "speed"),
    (ShotTreatment(speed=float("nan")), "speed"),
    (ShotTreatment(look="sepia"), "look"),
    (ShotTreatment(transition_out="xfade"), "transition"),
    (ShotTreatment(hold_ms=100), "hold_duration"),
    (ShotTreatment(hold_ms=1500), "hold_duration"),
    (ShotTreatment(zooms=(ZoomKey(3, 1.1),)), "zoom_word"),
    (ShotTreatment(zooms=(ZoomKey(4, 1.31),)), "zoom_scale"),
    (ShotTreatment(zooms=(ZoomKey(4, 0.9),)), "zoom_scale"),
    (ShotTreatment(zooms=(ZoomKey(4, 1.1, 400),)), "zoom_ease"),
    (ShotTreatment(zooms=(ZoomKey(6, 1.1), ZoomKey(5, 1.2))), "zoom_order"),
    (ShotTreatment(zooms=(ZoomKey(6, 1.1), ZoomKey(6, 1.2))), "zoom_order"),
    (ShotTreatment(zooms=(ZoomKey(6, 1.1, 900), ZoomKey(6, 1.2))), "zoom_order"),
    (ShotTreatment(zooms=(ZoomKey(6, 1.1), ZoomKey(6, 1.2, 160))), "zoom_order"),
    (ShotTreatment(zooms=tuple(ZoomKey(4, 1.1) for _ in range(9))), "too_many_zooms"),
    (ShotTreatment(muted_word_ids=(10,)), "muted_word"),
    (ShotTreatment(muted_word_ids=(4, 5, 6, 7, 8, 9)), "muted_every_word"),
    (ShotTreatment(muted_word_ids=(4, 5, 6, 7, 8)), "muted_too_long"),
    (ShotTreatment(emphasis_word_ids=(10,)), "emphasis_word"),
    (ShotTreatment(emphasis_word_ids=(5,), muted_word_ids=(5,)), "emphasis_on_muted_word"),
    (ShotTreatment(labels=(ShotLabel("x" * 29, 4),)), "label_text"),
    (ShotTreatment(labels=(ShotLabel("two\nlines", 4),)), "label_text"),
    (ShotTreatment(labels=(ShotLabel("fire \U0001f525", 4),)), "label_text"),
    (ShotTreatment(labels=(ShotLabel("a label", 10),)), "label_word"),
    (ShotTreatment(labels=(ShotLabel("a label", 4, 300),)), "label_duration"),
    (ShotTreatment(labels=(ShotLabel("said too late", 9),)), "label_too_short_to_read"),
    (ShotTreatment(labels=(ShotLabel("one", 4), ShotLabel("two", 5))), "label_overlap"),
    (ShotTreatment(sounds=(ShotSound("airhorn", 4),)), "sound_kind"),
    (ShotTreatment(sounds=(ShotSound("impact", 30),)), "sound_word"),
    (ShotTreatment(sounds=(ShotSound("riser", 4),)), "riser_without_room"),
    (ShotTreatment(sounds=(ShotSound("pop", 4),) * 5), "too_many_sounds"),
    (ShotTreatment(picture_from_ms=-1), "picture_bounds"),
    (ShotTreatment(picture_from_ms=18_000), "picture_bounds"),
    (ShotTreatment(picture_from_ms=3_000), "picture_is_the_voice"),
    (ShotTreatment(zooms=[ZoomKey(4, 1.1)]), "malformed"),
])
def test_what_cannot_be_done_is_refused_by_name(treatment, code):
    assert code in REJECTIONS
    assert refusal(treatment, None, None) == f"segment_0:{code}"


def test_the_refusal_names_the_shot():
    assert refusal(None, ShotTreatment(speed=2.0), None) == "segment_1:speed"


def test_one_treatment_per_segment():
    assert refusal(None, None) == "treatment_count_mismatch"


def test_the_last_shot_neither_holds_nor_leaves():
    assert refusal(None, None, ShotTreatment(hold_ms=500)) == "segment_2:hold_on_last_shot"
    assert refusal(None, None, ShotTreatment(transition_out="whip")) == (
        "segment_2:transition_on_last_shot")


def zooms(*keys: ZoomKey, **changed: TranscriptWord):
    """Frames, scales and eases of the moves of a first shot, words 4 to 9."""
    prepared = edit(ShotTreatment(zooms=keys), None, None, words=transcript(**changed))
    return [(z.at_frame, z.ease_frames, z.start, z.target)
            for z in prepared.edl.shots[0].treatment.zooms]


# Said 90 ms after the word before it.
QUICK = {"word7": TranscriptWord("word7", 3.09, 3.44)}


def test_two_jumps_in_a_blink_are_refused():
    for first, second in ((0, 0), (0, 160), (160, 0)):
        keys = ShotTreatment(zooms=(ZoomKey(6, 1.1, first), ZoomKey(7, 1.2, second)))
        assert refusal(keys, None, None, words=transcript(**QUICK)) == (
            "segment_0:zoom_keys_too_close")


def test_a_push_leaves_from_the_scale_of_a_cut():
    # On the same word, or on the one said right after it.
    assert zooms(ZoomKey(6, 1.1), ZoomKey(6, 1.2, 1_200)) == [(30, 36, 1.1, 1.2)]
    assert zooms(ZoomKey(6, 1.1), ZoomKey(7, 1.2, 1_200), **QUICK) == [
        (30, 0, 1.1, 1.1), (33, 36, 1.1, 1.2)]


def test_a_push_waits_for_the_punch_to_land():
    landed_then_pushed = [(30, 5, 1.0, 1.1), (35, 36, 1.1, 1.2)]
    assert zooms(ZoomKey(6, 1.1, 160), ZoomKey(6, 1.2, 1_200)) == landed_then_pushed
    assert zooms(ZoomKey(6, 1.1, 160), ZoomKey(7, 1.2, 1_200), **QUICK) == landed_then_pushed


def test_a_push_takes_over_from_the_one_before_it():
    first, second = zooms(ZoomKey(4, 1.1), ZoomKey(4, 1.2, 6_000), ZoomKey(6, 1.12, 1_200))
    assert first == (0, 180, 1.1, 1.2)
    assert second[0] == 30 and 1.1 < second[2] < 1.12 and second[3] == 1.12


def test_a_cut_in_the_first_frames_opens_the_shot():
    early = {"word5": TranscriptWord("word5", 2.1, 2.44)}
    assert zooms(ZoomKey(5, 1.1), **early) == [(0, 0, 1.1, 1.1)]
    assert zooms(ZoomKey(5, 1.1, 160), **early) == [(3, 5, 1.0, 1.1)]


@pytest.mark.parametrize("framing,captioned", [("fit_blur", False), ("face_crop", True)])
def test_wide_and_source_captioned_shots_zoom_less(framing, captioned):
    options = dict(framings=[(framing, 0.5)] * 3, source_captioned=[captioned, False, False])
    edit(ShotTreatment(zooms=(ZoomKey(4, 1.12),)), None, None, **options)
    assert refusal(ShotTreatment(zooms=(ZoomKey(4, 1.13),)), None, None, **options) == (
        "segment_0:zoom_scale")


@pytest.mark.parametrize("treatment,code", [
    (ShotTreatment(muted_word_ids=(5,)), "muted_on_source_captions"),
    (ShotTreatment(emphasis_word_ids=(5,)), "emphasis_on_source_captions"),
    (ShotTreatment(labels=(ShotLabel("a label", 4),)), "label_on_source_captions"),
])
def test_burned_in_captions_would_give_the_word_away(treatment, code):
    assert refusal(treatment, None, None, source_captioned=[True, False, False]) == (
        f"segment_0:{code}")


def test_a_label_never_shares_the_screen_with_the_hook():
    early = ShotTreatment(labels=(ShotLabel("a label", 5),))
    hook = "Ils ont tout perdu\nPuis un client revient"
    assert refusal(early, None, None, hook_text=hook) == "segment_0:label_under_hook"
    later = edit(None, ShotTreatment(labels=(ShotLabel("a label", 21),)), None, hook_text=hook)
    assert later.captions.labels[0].timeline_in_ms > 2_500


async def test_the_renderer_checks_the_hook_again(tmp_path):
    prepared = edit(ShotTreatment(labels=(ShotLabel("a label", 5),)), None, None)
    with pytest.raises(ClipRejected, match="segment_0:label_under_hook"):
        await render_prepared_candidate(
            prepared=prepared, source="source.mp4", transcript=transcript(),
            out_path=str(tmp_path / "clip.mp4"), source_sha256="0" * 64,
            hook_text="Ils ont tout perdu\nPuis un client revient",
        )


def test_a_missing_or_altered_sound_pack_rejects_the_clip(monkeypatch):
    def broken():
        raise audio_assets.AudioAssetError("checksum mismatch")

    monkeypatch.setattr("app.pipeline.clip_render.shipped_sfx_pack", broken)
    impact = ShotTreatment(sounds=(ShotSound("impact", 5),))
    assert refusal(impact, None, None) == "sound_pack_unavailable"
    edit(ShotTreatment(zooms=(ZoomKey(4, 1.1),)), None, None)  # nothing to play: not opened


# --- camera ---------------------------------------------------------------------


def _evaluate(expression: str, on: int) -> float:
    """FFmpeg's expression language, for the functions a zoom uses."""
    memory: dict[int, float] = {}

    def store(slot, value):
        memory[slot] = value
        return 0

    text = re.sub(r"\bif\(", "pick(", expression).replace(";", " or ")
    return eval(text, {"__builtins__": {}}, {
        "on": on, "min": min, "pow": math.pow, "st": store, "ld": lambda slot: memory[slot],
        "pick": lambda test, yes, no: yes if test else no,
        "lt": lambda a, b: a < b, "lte": lambda a, b: a <= b,
    })


@pytest.mark.parametrize("fps", [30, 60])
def test_the_filter_draws_the_curve_the_compiler_computed(fps):
    zooms = (CompiledZoom(0, 0, 1.06, 1.06), CompiledZoom(20, 5, 1.06, 1.2),
             CompiledZoom(40, 90, 1.2, 1.1), CompiledZoom(140, 24, 1.1, 1.14))
    expression = zoom_expression(zooms, fps=fps)
    for frame in range(170):
        # `on` counts from 1 on the first frame. Branches not taken still read
        # a slot, so the evaluator fills it first.
        drawn = _evaluate(f"st(0,0);{expression}", frame + 1)
        assert drawn == pytest.approx(scale_at(zooms, frame, fps=fps), abs=1e-5), frame


def test_a_punch_lands_fast_and_a_push_never_stops():
    punch = (CompiledZoom(0, 5, 1.0, 1.2),)
    steps = [scale_at(punch, frame, fps=30) for frame in range(6)]
    assert steps[1] - 1.0 > 0.6 * 0.2 and steps[4] == steps[5] == pytest.approx(1.2)
    push = (CompiledZoom(0, 90, 1.0, 1.1),)
    moves = [scale_at(push, f + 1, fps=30) - scale_at(push, f, fps=30) for f in range(88)]
    assert min(moves) > 0 and max(moves) < 2 * 0.1 / 90


def test_a_key_starts_where_the_camera_is():
    prepared = edit(
        ShotTreatment(zooms=(ZoomKey(4, 1.2, 3000), ZoomKey(6, 1.0, 160))), None, None)
    push, back = prepared.edl.shots[0].treatment.zooms
    assert (push.at_frame, push.ease_frames, push.start) == (0, 90, 1.0)
    assert back.at_frame == 30 and back.target == 1.0
    assert back.start == pytest.approx(scale_at((push,), 29, fps=30), abs=1e-5)


def test_the_first_word_opens_the_shot():
    leads = [LeadDecision("silence", 60, None, 60, 60)] * 3
    prepared = edit(ShotTreatment(zooms=(ZoomKey(4, 1.1),)), None, None, leads=leads)
    shot = prepared.edl.shots[0]
    assert shot.word_occurrences[0].timeline_in_frame == 2
    assert shot.treatment.zooms[0].at_frame == 0


@pytest.mark.parametrize("center,expected", [(0.5, 0.5), (0.95, 0.842), (0.02, 0.063)])
def test_the_anchor_follows_a_face_against_the_edge(center, expected):
    prepared = edit(ShotTreatment(zooms=(ZoomKey(4, 1.1),)), None, None,
                    framings=[("face_crop", center)] * 3)
    graph = compile_ffmpeg_render_plan(
        prepared.edl, transcript(), source_aspect=16 / 9).filter_complex
    x0 = float(re.search(r"perspective=x0='st\(1,[^;]*\);([\d.]+)\+", graph)[1])
    y0 = float(re.search(r":y0='st\(1,[^;]*\);([\d.]+)\+", graph)[1])
    assert x0 / 1080 == pytest.approx(expected, abs=0.001)
    assert y0 / 1920 == pytest.approx(0.40)


# --- time -----------------------------------------------------------------------


def test_a_hold_and_a_rewind_push_everything_after_them():
    plain = edit().edl
    held = edit(ShotTreatment(hold_ms=500), ShotTreatment(transition_out="rewind"), None).edl
    assert [s.timeline_out_frame - s.spoken_out_frame for s in held.shots] == [15, 12, 0]
    assert held.duration_frames == plain.duration_frames + 27
    for before, after, shift in zip(plain.shots, held.shots, (0, 15, 27), strict=True):
        assert [o.timeline_in_frame + shift for o in before.word_occurrences] == [
            o.timeline_in_frame for o in after.word_occurrences]
        assert after.timeline_in_ms == round(after.timeline_in_frame * 1000 / 30)
    # Inside its frozen frames a hold keeps drifting in, and stops with them.
    drift = held.shots[0].treatment.zooms[-1]
    assert (drift.at_frame, drift.ease_frames) == (held.shots[0].spoken_out_frame, 15)
    assert drift.target > drift.start


def test_the_voice_fades_where_it_ends_not_where_the_shot_does():
    prepared = edit(ShotTreatment(hold_ms=600), None, None)
    spoken = prepared.edl.shots[0].spoken_out_frame / 30
    fade = joint_fades(prepared.edl, transcript())[0].out_ms / 1000
    audio = compile_ffmpeg_render_plan(prepared.edl, transcript()).audio_filter_complex
    start = float(re.search(r"afade=t=out:st=([\d.]+)", audio)[1])
    assert start + fade == pytest.approx(spoken, abs=1e-6)


def test_speed_and_transition_replace_the_ones_of_the_shot():
    prepared = edit(ShotTreatment(speed=1.2, transition_out="flash"), None, None,
                    transitions=["white_dip", "white_dip"])
    first, second, _ = prepared.edl.shots
    assert (first.speed, first.transition_out) == (1.2, "flash")
    assert second.transition_out == "white_dip"  # None keeps the joint already chosen
    assert first.timeline_out_frame == round(2.94 * 30 / 1.2)


@pytest.mark.parametrize("transition", ["whip", "rewind"])
def test_a_moving_cut_needs_pictures_on_both_sides(transition):
    words = transcript(word20=TranscriptWord("word20", 10.0, 10.26))
    leaving = ShotTreatment(transition_out=transition)
    assert refusal(leaving, ShotTreatment(speed=1.3), spans=((4, 9), (20, 20)), words=words,
                   min_segment_seconds=0.1) == "segment_0:shot_too_short_for_transition"


# --- captions -------------------------------------------------------------------


def test_a_muted_word_never_reaches_the_captions():
    prepared = edit(ShotTreatment(muted_word_ids=(6,)), None, None)
    document = render_ass(prepared.captions)
    assert "word5" in document and "word7" in document
    assert "word6" not in document and "word6" not in repr(prepared.captions)
    bar = [line for line in dialogue(prepared, "CFStandard") if "\\p1}" in line]
    assert bar and all("\\p0}" in line for line in bar)


def test_the_same_word_plays_in_clear_in_another_shot():
    prepared = edit(ShotTreatment(muted_word_ids=(6,)), None, None,
                    spans=((4, 9), (20, 25), (4, 9)))
    words = [word for cue in prepared.captions.cues for word in cue.words if word.word_id == 6]
    assert [word.masked for word in words] == [True, False]
    assert words[1].text == "word6"


def test_an_emphasised_word_closes_its_cue_alone_on_its_line():
    prepared = edit(ShotTreatment(emphasis_word_ids=(6, 9)), None, None)
    cues = [[(word.word_id, word.emphasis) for word in cue.words]
            for cue in prepared.captions.cues if cue.shot_id == "segment_00"]
    assert cues == [[(4, False), (5, False), (6, True)], [(7, False), (8, False), (9, True)]]
    landed = [line for line in dialogue(prepared, "CFStandard") if "\\an5" in line]
    assert [line.rsplit("}", 1)[1] for line in landed] == ["word6", "word9"]
    # Absent until it is said, then larger than the caption it belongs to.
    said = (prepared.edl.shots[0].word_occurrences[2].timeline_in_ms - 1) // 10
    assert landed[0].split(",")[1] == f"0:00:{said // 100:02d}.{said % 100:02d}"
    assert int(re.search(r"\\fs(\d+)", landed[0])[1]) > 130


def test_a_short_emphasised_word_stays_long_enough_to_be_read():
    words = transcript(word6=TranscriptWord("riche", 3.0, 3.1),
                       word7=TranscriptWord("word7", 3.1, 3.9))
    prepared = edit(ShotTreatment(emphasis_word_ids=(6,)), None, None, words=words)
    events = [line.split(",", 9) for line in dialogue(prepared, "CFStandard")]
    riche = next(event for event in events if event[9].endswith("riche"))
    after = next(event for event in events if "word7" in event[9])
    assert (riche[1], riche[2], after[1]) == ("0:00:00.99", "0:00:01.39", "0:00:01.39")


def test_captions_stay_lit_while_the_picture_is_held():
    prepared = edit(ShotTreatment(hold_ms=600), None, None)
    last = [cue for cue in prepared.captions.cues if cue.shot_id == "segment_00"][-1]
    assert last.timeline_out_ms == prepared.edl.shots[0].timeline_out_ms
    assert last.words[-1].word_id == 9


def test_a_label_sits_clear_of_the_face_and_of_the_captions():
    label = ShotTreatment(labels=(ShotLabel("Trois ans  plus tôt", 5),))
    face = edit(None, label and None, None, framings=[("face_crop", 0.5)] * 3)
    assert face.captions.labels == ()
    on_face = edit(label, None, None).captions.labels[0]
    on_wide = edit(label, None, None, framings=[("fit_blur", 0.5)] * 3).captions.labels[0]
    assert on_face.text == on_wide.text == "Trois ans plus tôt"
    assert on_face.top_y == 230  # where the written hook was
    assert 1_100 < on_wide.top_y < 1_300 - 100  # above two lines of captions
    band, text = dialogue(edit(label, None, None), "CFOpeningHook")
    assert "\\fad(120,120)" in band and "\\fad(120,120)" in text
    assert text.endswith("Trois ans plus tôt")
    assert "CFOpeningHook" not in render_ass(edit().captions)


# --- sounds ---------------------------------------------------------------------


def _sounds(prepared) -> dict[str, tuple[int, int]]:
    return {s.kind: (s.timeline_in_ms, s.timeline_in_ms + s.duration_ms)
            for s in prepared.edl.sounds}


def test_tools_carry_their_own_sound():
    prepared = edit(
        ShotTreatment(hold_ms=700, labels=(ShotLabel("a label", 5),)),
        ShotTreatment(transition_out="rewind", muted_word_ids=(22,)),
        ShotTreatment(transition_out="whip"), None,
        spans=((4, 11), (20, 27), (12, 19), (30, 37)),
    )
    edl = prepared.edl
    sounds = _sounds(prepared)
    first, second, third, _ = edl.shots
    assert sounds["pop"][0] == first.word_occurrences[1].timeline_in_ms
    held_from = round(first.spoken_out_frame * 1000 / 30)
    assert sounds["heartbeat"] == (held_from + 100, first.timeline_out_ms)
    assert sounds["rewind"] == (second.timeline_out_ms - 400, second.timeline_out_ms)
    word = second.word_occurrences[2]
    assert sounds["bleep"][0] <= word.timeline_in_ms - 40
    assert sounds["bleep"][1] >= word.timeline_out_ms + 40
    # A whoosh is loudest on the cut itself.
    whoosh_in, whoosh_out = sounds["whoosh"]
    assert (third.timeline_out_ms - whoosh_in) / (whoosh_out - whoosh_in) == (
        pytest.approx(0.43, abs=0.01))
    # At the level measured against a voice, louder where the voice is stopped.
    lifted = {item.sound.kind: item.gain_db - item.asset.asset.mix.max_gain_db
              for item in prepared.audio_plan.tools}
    assert lifted == {"pop": 0, "whoosh": 0, "bleep": 0, "heartbeat": 6, "rewind": 4}


def test_a_heartbeat_asked_under_the_voice_is_not_lifted():
    prepared = edit(None, ShotTreatment(sounds=(ShotSound("heartbeat", 21),)), None)
    (heartbeat,) = prepared.audio_plan.tools
    assert heartbeat.gain_db == heartbeat.asset.asset.mix.max_gain_db


def test_a_riser_stops_dead_on_its_word_from_an_earlier_shot():
    prepared = edit(None, ShotTreatment(sounds=(ShotSound("riser", 21),)), None)
    word = prepared.edl.shots[1].word_occurrences[1].timeline_in_ms
    start, end = _sounds(prepared)["riser"]
    assert end == word and start < prepared.edl.shots[1].timeline_in_ms


def test_a_riser_without_its_full_run_loses_its_head():
    prepared = edit(ShotTreatment(sounds=(ShotSound("riser", 6),)), None, None)
    (riser,) = prepared.edl.sounds
    assert (riser.timeline_in_ms, riser.duration_ms) == (0, 1_000)
    assert riser.skip_ms == 600


def test_a_sound_never_runs_past_the_end():
    prepared = edit(None, None, ShotTreatment(sounds=(ShotSound("impact", 15),)))
    (impact,) = prepared.edl.sounds
    assert impact.timeline_in_ms + impact.duration_ms == prepared.edl.duration_ms


def test_two_sounds_never_crowd_each_other():
    prepared = edit(ShotTreatment(
        labels=(ShotLabel("a label", 6),), sounds=(ShotSound("impact", 6),)), None, None)
    assert [sound.kind for sound in prepared.edl.sounds] == ["impact"]
    (dropped,) = prepared.edl.dropped_sounds
    assert (dropped.kind, dropped.reason) == ("pop", "too_close")


def test_the_budget_keeps_what_matters_and_every_bleep():
    busy = ShotTreatment(
        muted_word_ids=(23,),
        sounds=(ShotSound("pop", 20), ShotSound("shutter", 21), ShotSound("riser", 22),
                ShotSound("impact", 25)),
    )
    prepared = edit(None, busy, None)
    kinds = [sound.kind for sound in prepared.edl.sounds]
    assert sound_budget(prepared.edl.duration_ms) == 3
    assert sorted(kinds) == ["bleep", "impact", "riser", "shutter"]
    (dropped,) = prepared.edl.dropped_sounds
    assert (dropped.kind, dropped.reason) == ("pop", "budget")
    assert sound_budget(1_000) == 1 and sound_budget(90_000) == 10


def test_two_muted_neighbours_share_one_bleep():
    prepared = edit(None, ShotTreatment(muted_word_ids=(22, 23)), None)
    (window,) = prepared.edl.shots[1].treatment.mutes
    assert window.word_ids == (22, 23)
    assert [sound.kind for sound in prepared.edl.sounds] == ["bleep"]


# --- the render boundary --------------------------------------------------------


def test_a_cutaway_has_its_own_decode_window():
    prepared = edit(None, ShotTreatment(picture_from_ms=1_000, speed=1.2), None)
    plan = compile_ffmpeg_render_plan(prepared.edl, transcript())
    picture = plan.inputs[-1]
    shot = prepared.edl.shots[1]
    assert (picture.island_id, picture.source_in_ms) == ("picture_01", 1_000)
    assert picture.duration_ms == math.ceil(
        (shot.timeline_out_frame - shot.timeline_in_frame) * 1000 / 30)
    # Its voice still comes from the words of the shot.
    assert f"[{picture.input_index}:v]" in plan.filter_complex
    assert f"[{picture.input_index}:a]" not in plan.filter_complex
    assert f"[{picture.input_index}:" not in plan.audio_filter_complex


def test_a_look_starts_from_the_light_of_its_shot():
    prepared = edit(ShotTreatment(look="mono"), None, None)
    graphs = {
        name: compile_ffmpeg_render_plan(
            prepared.edl, transcript(),
            pictures={"segment_00": ShotPictures(light)}).filter_complex
        for name, light in {"dusk": ShotLight(28, 55, 95), "noon": ShotLight(90, 160, 220)}.items()
    }
    lift = {name: float(re.search(r",0,1\),([\d.]+)\)", graph)[1])
            for name, graph in graphs.items()}
    assert lift["dusk"] < 1 < lift["noon"]


def test_only_a_look_on_a_measured_face_reads_its_light():
    seen = [(CropSpan(((0, 0.5),), (0.4, 0.35)),)] * 3
    shots = [edit(ShotTreatment(look="mono"), ShotTreatment(zooms=(ZoomKey(20, 1.1),)), None,
                  tracks=tracks).edl.shots[0:2] for tracks in (seen, [()] * 3)]
    (measured, plain), (unseen, _) = shots
    assert "part:value=face" in edl_render.shot_probe_filter(measured, fps=30)
    for shot in (plain, unseen):
        assert "part:value=face" not in edl_render.shot_probe_filter(shot, fps=30)


@pytest.mark.parametrize("cuts,own", [
    ({}, (0, None)),
    ({3: 30.0}, (4, None)),
    ({86: 12.0}, (0, 85)),
    ({1: 9.0, 6: 30.0, 85: 12.0, 88: 40.0}, (7, 84)),
    ({9: 30.0, 80: 30.0}, (0, None)),  # long enough to be seen: the editor's business
    ({3: 6.5, 87: 7.0}, (0, None)),  # a hand-held camera
])
def test_the_frames_of_a_shot_stop_where_the_source_cuts(cuts, own):
    scores = [cuts.get(index, 0.4) for index in range(90)]
    assert own_frames(scores, fps=30) == own


def test_a_very_short_shot_keeps_a_picture():
    for cut in range(1, 12):
        first, end = own_frames([20.0 if i == cut else 0.0 for i in range(12)], fps=30)
        assert 0 <= first < (12 if end is None else end) <= 12


def test_leftovers_are_replaced_and_every_frame_kept():
    prepared = edit(ShotTreatment(hold_ms=400), None, None)
    first, second = (shot.shot_id for shot in prepared.edl.shots[:2])
    frames = prepared.edl.shots[0].spoken_out_frame
    graph = compile_ffmpeg_render_plan(prepared.edl, transcript(), pictures={
        first: ShotPictures(first=4, end=frames - 5), second: ShotPictures(),
    }).filter_complex
    assert (
        f",fps=30,trim=start_frame=4:end_frame={frames - 5},setpts=N/(30*TB),"
        "tpad=start_mode=clone:start=4:stop_mode=clone:stop=5[v_raw_0]" in graph)
    assert "fps=30[v_raw_1]" in graph


def test_a_sentence_cut_in_three_is_said_in_one_breath():
    prepared = edit(
        ShotTreatment(transition_out="whip"), ShotTreatment(picture_from_ms=15_000), None,
        spans=((4, 9), (10, 12), (13, 16)))
    shots = prepared.edl.shots
    assert [shot.carries_on for shot in shots] == [False, True, True]
    # Not one millisecond of it said twice, nor lost: the clock is the one of the source.
    for before, shot in pairwise(shots):
        assert shot.source_in_ms == before.source_out_ms
        assert shot.source_in_ms - shots[0].source_in_ms == pytest.approx(
            shot.timeline_in_ms, abs=1)
    plan = compile_ffmpeg_render_plan(prepared.edl, transcript())
    assert plan.audio_filter_complex.count("atrim=start=") == 1
    assert "afade" not in plan.audio_filter_complex
    assert {(fade.out_ms, fade.in_ms) for fade in plan.joint_fades} == {(0, 0)}


@pytest.mark.parametrize("first,second,options", [
    (ShotTreatment(hold_ms=400), None, {}),
    (ShotTreatment(transition_out="rewind"), None, {}),
    (ShotTreatment(speed=1.1), None, {}),
    (ShotTreatment(look="mono"), None, {"spans": ((4, 9), (11, 16))}),
    # A tenth of a second left out between the two shots: a silence nobody wants.
    (ShotTreatment(look="mono"), None, {"words": transcript(
        word10=TranscriptWord("word10", 5.04, 5.44))}),
])
def test_a_real_cut_is_still_one(first, second, options):
    prepared = edit(first, second, **{"spans": ((4, 9), (10, 16)), **options})
    assert not prepared.edl.shots[1].carries_on
    (fade,) = joint_fades(prepared.edl, options.get("words", transcript()))
    assert fade.out_ms >= 8 and fade.in_ms >= 8


def test_a_zoom_never_turns_around_the_face_of_a_leftover():
    ways = (ZoomAnchor(0, 0.2, 0.4), ZoomAnchor(3, 0.5, 0.4), ZoomAnchor(40, 0.6, 0.4),
            ZoomAnchor(81, 0.9, 0.4))
    assert ShotPictures(first=4, end=80).own_anchors(ways) == (
        ZoomAnchor(0, 0.5, 0.4), ZoomAnchor(40, 0.6, 0.4))
    assert ShotPictures().own_anchors(ways) == ways


def test_a_story_without_its_dead_air_fits_the_budget():
    """The busiest montage the editor may ask for: a move on each of two dozen shots."""
    size = [ShotTreatment(zooms=(ZoomKey(first, 1.14 if index % 2 else 1.05),),
                          look="mono" if index < 6 else "none")
            for index, first in enumerate(range(0, 72, 3))]
    long = Transcript("", [TranscriptWord(f"w{i}", i * 0.5, i * 0.5 + 0.44) for i in range(72)])
    prepared = edit(*size, spans=[(first, first + 2) for first in range(0, 72, 3)], words=long,
                    source_duration_seconds=36)
    assert len(prepared.edl.shots) == 24
    compile_ffmpeg_render_plan(prepared.edl, long)


def test_a_shot_cannot_pretend_to_carry_on():
    prepared = edit(ShotTreatment(look="mono"), None, None)
    first, second, third = prepared.edl.shots
    forged = replace(prepared.edl, shots=(first, replace(second, carries_on=True), third))
    with pytest.raises(EDLRenderError, match="carry on"):
        compile_ffmpeg_render_plan(forged, transcript())


def test_the_sound_has_a_graph_of_its_own():
    """Same chains, split in two: together they are the graph of the whole edit."""
    prepared = edit(ShotTreatment(hold_ms=400, muted_word_ids=(7,)), None, None)
    plan = compile_ffmpeg_render_plan(prepared.edl, transcript())
    pictures, sound = (graph.split(";") for graph in (
        plan.video_filter_complex, plan.audio_filter_complex))
    assert sorted(pictures + sound) == sorted(plan.filter_complex.split(";"))
    assert not [line for line in pictures if ":a]" in line or "[a_" in line]
    assert not [line for line in sound if ":v]" in line or "[v_" in line]


def test_the_render_budget_counts_the_tools(monkeypatch):
    everything = ShotTreatment(
        zooms=(ZoomKey(4, 1.1),), look="mono", hold_ms=400, transition_out="rewind",
        picture_from_ms=17_000)
    prepared = edit(everything, ShotTreatment(transition_out="whip"), None)
    compile_ffmpeg_render_plan(prepared.edl, transcript())
    islands = len(prepared.edl.decode_islands)
    # A cutaway opens the source once more.
    monkeypatch.setattr(edl_render, "MAX_RENDER_DECODE_ISLANDS", islands)
    with pytest.raises(EDLRenderError, match="decode-island"):
        compile_ffmpeg_render_plan(prepared.edl, transcript())
    monkeypatch.setattr(edl_render, "MAX_RENDER_DECODE_ISLANDS", islands + 1)
    # Three shots, a camera move, a look, a hold, a tape, a cutaway and a whip.
    monkeypatch.setattr(edl_render, "MAX_RENDER_COMPLEXITY", 3 + 1 + 2 + 1 + 1 + 1 + 1)
    compile_ffmpeg_render_plan(prepared.edl, transcript())
    monkeypatch.setattr(edl_render, "MAX_RENDER_COMPLEXITY", 9)
    with pytest.raises(EDLRenderError, match="complexity"):
        compile_ffmpeg_render_plan(prepared.edl, transcript())


@pytest.mark.parametrize("change", [
    {"hold_frames": -1}, {"look": "sepia"}, {"rewind_frames": 12},
    {"zooms": (CompiledZoom(0, 0, 1.0, 2.0),)},
    {"zooms": (CompiledZoom(5, 0, 1.0, 1.1), CompiledZoom(5, 0, 1.0, 1.2))},
])
def test_a_forged_treatment_never_reaches_ffmpeg(change):
    prepared = edit(ShotTreatment(zooms=(ZoomKey(4, 1.1),)), None, None)
    shot = prepared.edl.shots[0]
    forged = replace(shot, treatment=replace(shot.treatment, **change))
    with pytest.raises(EDLRenderError):
        compile_ffmpeg_render_plan(
            replace(prepared.edl, shots=(forged, *prepared.edl.shots[1:])), transcript())
