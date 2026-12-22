import json

import numpy as np
import pytest

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline.effects.acoustic import (
    SilenceRules,
    envelope,
    find_silences,
    refine_word_clock,
    removed_energy_ok,
    threshold_db,
)
from app.pipeline.effects.captions import CaptionWord, plan_caption_groups
from app.pipeline.effects.elision import fuse_caption_words
from app.pipeline.effects.hookwriter import (
    HookCandidate,
    HookContext,
    hook_violations,
    layout_lines,
    tournament,
)
from app.pipeline.effects.moments import validate_moment
from app.pipeline.effects.opening import (
    dependent_opening,
    plan_opening,
    start_options,
    validate_teaser,
)
from app.pipeline.effects.phrases import build_phrases, punctuation_marks
from app.pipeline.effects.review_v2 import write_blind_review_v2
from app.pipeline.effects.rhythm import (
    Boundary,
    ZoomWindow,
    boundaries,
    contained,
    plan_ruptures,
    project_face,
    step_zoom_filter,
)
from app.pipeline.effects.settings_v2 import HooksLabSettings
from app.pipeline.effects.timing import WordSelection, plan_timing

TRANSCRIPT = (
    "le bus. j'ai dormi dehors pendant deux ans, sans personne. "
    "un jour il m'a appelé, et tout a changé."
)


def _transcript():
    texts = TRANSCRIPT.replace(".", "").replace(",", "").split()
    words = [TranscriptWord(w, i * 0.5, i * 0.5 + 0.45) for i, w in enumerate(texts)]
    sentences = [
        TranscriptSentence("Le bus.", 0.0, 0.95),
        TranscriptSentence("J'ai dormi dehors pendant deux ans, sans personne.", 1.0, 4.95),
        TranscriptSentence("Un jour il m'a appelé, et tout a changé.", 5.0, 9.45),
    ]
    return Transcript(TRANSCRIPT, words, language="fr", sentences=sentences)


def test_phrases_from_aligned_punctuation_and_clauses():
    t = _transcript()
    marks = punctuation_marks(t)
    sentences = build_phrases(t, marks)
    assert [(p.first_word, p.last_word, p.terminal) for p in sentences] == [
        (0, 1, True),
        (2, 9, True),
        (10, 18, True),
    ]
    clauses = build_phrases(t, marks, clause_level=True)
    assert len(clauses) == 5 and clauses[1].text.endswith("ans,")


@pytest.mark.parametrize(
    ("pieces", "expected"),
    [
        (["quelqu", "un"], "quelqu\u2019un"),
        (["c", "'est"], "c\u2019est"),
        (["presqu", "île"], "presqu\u2019île"),
        (["là", "-bas"], "là-bas"),
        (["aujourd", "'hui"], "aujourd\u2019hui"),
        (["j'", "ai"], "j\u2019ai"),
        (["Sous", "-titrage"], "Sous-titrage"),
    ],
)
def test_elisions_are_joined_for_display(pieces, expected):
    words = tuple(CaptionWord(i, w, i * 0.3, i * 0.3 + 0.3) for i, w in enumerate(pieces))
    fused, fusions = fuse_caption_words(words)
    assert [w.text for w in fused] == [expected]
    assert fusions[0].first_word_id == 0 and fused[0].end_s == pytest.approx(0.6)


def test_elisions_never_join_across_a_cut_or_a_reorder():
    apart = (CaptionWord(0, "quelqu", 0, 0.3), CaptionWord(1, "un", 1.0, 1.3))
    assert len(fuse_caption_words(apart)[0]) == 2
    reordered = (CaptionWord(5, "quelqu", 0, 0.3), CaptionWord(2, "un", 0.3, 0.6))
    assert len(fuse_caption_words(reordered)[0]) == 2
    plain = (CaptionWord(0, "le", 0, 0.3), CaptionWord(1, "bus", 0.3, 0.6))
    assert [w.text for w in fuse_caption_words(plain)[0]] == ["le", "bus"]


def test_layout_lines_balances_and_refuses_overflow():
    assert layout_lines("Il dormait dans les bus") == ("Il dormait dans les bus",)
    lines = layout_lines("Il dormait dans les bus, puis un appel a tout changé")
    assert lines == ("Il dormait dans les bus,", "puis un appel a tout changé")
    assert all(len(line) <= 38 for line in lines)
    assert layout_lines("Au lycée, il revendait des baskets tellement il voulait partir") == (
        "Au lycée, il revendait des baskets",
        "tellement il voulait partir",
    )
    assert layout_lines("x" * 39) is None
    assert layout_lines(" ".join(["mot"] * 30)) is None


def _violations(text, support="dormi dehors pendant deux ans"):
    return hook_violations(
        text,
        payoff_text="un jour il m'a appelé et tout a changé grâce à son associé",
        setup_text="j'ai dormi dehors pendant deux ans sans personne",
        transcript_text=TRANSCRIPT,
        support=support,
    )


@pytest.mark.parametrize(
    ("text", "issue"),
    [
        ("Il a dormi dehors pendant deux ans…", "ellipsis"),
        ("Salut, voici mon histoire de galère", "greeting"),
        ("Deux ans dehors 😱", "emoji"),
        ("Deux ans dehors #motivation", "hashtag"),
        ("Deux ans dehors, et puis un appel de", "truncated"),
        ("DEUX ANS À DORMIR DEHORS SANS PERSONNE", "shouting"),
        ("Un appel de son associé a tout changé", "reveals_payoff"),
        (
            "Il a dormi deux ans dans la rue et personne autour de lui ne le savait vraiment",
            "too_long",
        ),
    ],
)
def test_hook_rules_are_enforced_by_code(text, issue):
    assert issue in _violations(text)


def test_hook_numbers_must_be_spoken_in_the_clip():
    assert "invented_number" in _violations("3 ans à dormir dehors, seul")
    assert "invented_number" not in _violations("Deux ans à dormir dehors, seul")


def test_hook_support_must_be_a_verbatim_quote():
    assert _violations("Deux ans à dormir dehors, seul") == []
    assert "unsupported" in _violations("Deux ans à dormir dehors, seul", support="il a tout perdu")
    assert "unsupported" in _violations("Deux ans à dormir dehors, seul", support="")


def _context():
    return HookContext("c1", "un entrepreneur", TRANSCRIPT, "setup", "payoff", "Le bus.", 9.5)


def test_tournament_reads_each_match_in_both_orders():
    calls = []

    def chat(*, system, user, schema, item, stage):
        calls.append(item)
        # Always prefers the text containing "seul", whatever its position.
        first = user.split("Accroche A : « ")[1].split(" »")[0]
        return {"winner": "A" if "seul" in first else "B", "margin": 2, "reason": "x"}

    pool = [
        HookCandidate("Deux ans dehors, sans un appel", "histoire", "p", "s"),
        HookCandidate("Deux ans à dormir dehors, seul", "transformation", "p", "s"),
        HookCandidate("Le jour où son téléphone a sonné", "secret", "p", "s"),
        HookCandidate("Rejeté…", "secret", "p", "s", violations=["ellipsis"]),
    ]
    winner, matches = tournament(chat, _context(), pool)
    assert winner.text == "Deux ans à dormir dehors, seul"
    assert len(matches) == 2 and len(calls) == 4
    assert {c.split(":")[1] for c in calls} == {"ab", "ba"}
    with pytest.raises(ValueError):
        tournament(chat, _context(), [pool[3]])


def test_dependent_openings():
    assert dependent_opening("Et donc là il me dit")
    assert dependent_opening("Du coup j'ai arrêté")
    assert not dependent_opening("J'ai dormi dehors pendant deux ans")
    # Impersonal "il" stands alone; pronouns are left to the model's judgement.
    assert not dependent_opening("Il y a des soirs je dormais dans les bus")


def test_teaser_snaps_to_real_boundaries():
    from app.pipeline.effects.opening import snap_teaser

    t = _transcript()
    marks = punctuation_marks(t)
    # Words 0.05 s apart: only punctuation marks are boundaries ("bus." 1, "ans," 7).
    # "j'ai dormi dehors pendant" ends glued to "deux": moved to end on "ans,".
    assert snap_teaser(t, 2, 5, marks=marks, payoff_first=10, min_s=1.2, max_s=3.0) == (2, 7)
    # A start in mid-clause moves back to the previous boundary.
    assert snap_teaser(t, 3, 7, marks=marks, payoff_first=10, min_s=1.2, max_s=3.0) == (2, 7)
    # Nothing valid inside the limits: the proposal is returned untouched.
    assert snap_teaser(t, 6, 8, marks=marks, payoff_first=10, min_s=1.2, max_s=2.5) == (6, 8)


def test_teaser_must_stay_before_the_payoff_and_end_on_a_boundary():
    t = _transcript()
    marks = punctuation_marks(t)
    kwargs = dict(
        clip_first=0,
        clip_last=18,
        payoff_first=10,
        payoff_text="un jour il m'a appelé et tout a changé",
        setup_text="le bus j'ai dormi dehors pendant deux ans sans personne",
        marks=marks,
        min_s=1.2,
        max_s=2.5,
    )
    teaser, issues = validate_teaser(t, 2, 5, **kwargs)  # "j'ai dormi dehors pendant"
    assert teaser is None and "no_boundary_after" in issues
    teaser, issues = validate_teaser(t, 6, 9, **kwargs)  # "deux ans sans personne."
    assert issues == [] and teaser.duration_s == pytest.approx(1.95)
    assert "inside_payoff" in validate_teaser(t, 9, 12, **kwargs)[1]
    assert "is_the_opening" in validate_teaser(t, 0, 3, **kwargs)[1]


def test_plan_opening_rule_keeps_a_hook_start_or_uses_a_valid_teaser():
    t = _transcript()
    marks = punctuation_marks(t)
    phrases = build_phrases(t, marks)
    options = start_options(phrases, t, 0, 18, 10, min_remaining_s=5)
    assert [o.phrase_id for o in options] == [0, 1]

    def chat_factory(first_score, second_score):
        def chat(**_):
            return {
                "starts": [
                    {"phrase_id": 0, "standalone": True, "hook_score": first_score, "why": ""},
                    {"phrase_id": 1, "standalone": True, "hook_score": second_score, "why": ""},
                ],
                "teaser_first_word": 6,
                "teaser_last_word": 9,
                "teaser_why": "",
            }

        return chat

    common = dict(clip_first=0, clip_last=18, payoff_first=10, min_remaining_s=5)
    keep, _ = plan_opening(chat_factory(4, 1), "c", t, phrases, marks, **common)
    assert keep.rule == "first_sentence_is_hook" and keep.start_word == 0 and keep.teaser is None
    moved, _ = plan_opening(chat_factory(1, 4), "c", t, phrases, marks, **common)
    assert moved.start_word == 2 and moved.start_reason == "moved_to_standalone_hook_sentence"
    teaser, _ = plan_opening(chat_factory(1, 2), "c", t, phrases, marks, **common)
    assert teaser.rule == "teaser" and teaser.teaser.first_word == 6


def test_replacement_moment_validation():
    t = _transcript()
    phrases = build_phrases(t, punctuation_marks(t))
    row = {"from_phrase": 1, "to_phrase": 2, "title": "x"}
    moment, verdict = validate_moment(t, phrases, row, [], min_s=5, max_s=20)
    assert verdict == "ok" and moment.payoff_first == 10
    assert validate_moment(t, phrases, row, [(12, 14)], min_s=5, max_s=20)[1] == "overlaps_taken"
    assert validate_moment(t, phrases, row, [], min_s=30, max_s=40)[1].startswith("duration")


def test_silences_refine_the_clock_only_inside_measured_quiet():
    rate = 16_000
    rng = np.random.default_rng(0)
    speech = 0.3 * rng.standard_normal(rate)  # 1 s of "speech"
    quiet = 0.0005 * rng.standard_normal(rate // 2)  # 0.5 s of near silence
    samples = np.concatenate([speech, quiet, speech]).astype(np.float32)
    rules = SilenceRules()
    env = envelope(samples, 10.0, rules)
    limit, _floor, _loud = threshold_db(env, rules)
    silences = find_silences(env, limit, rules)
    assert len(silences) == 1
    start, end = silences[0]
    assert start == pytest.approx(11.0, abs=0.05) and end == pytest.approx(11.5, abs=0.05)
    # Contiguous ASR words hide the pause inside "a".
    words = [TranscriptWord("a", 10.0, 11.4), TranscriptWord("b", 11.4, 12.5)]
    refined, changes = refine_word_clock(words, 0, 1, silences, rules)
    assert len(changes) == 1
    assert refined[0].end < 11.1 and refined[1].start > 11.4
    assert refined[0].start == 10.0 and refined[1].end == 12.5
    assert removed_energy_ok(env, [(refined[0].end + 0.05, refined[1].start - 0.05)], limit) == []
    assert removed_energy_ok(env, [(10.2, 10.6)], limit)


def test_timing_v2_protects_only_the_pause_before_the_payoff_and_supports_a_teaser():
    words = [TranscriptWord(f"w{i}", i * 1.0, i * 1.0 + 0.5) for i in range(12)]
    t = Transcript("", words, language="fr")
    settings = HooksLabSettings()
    body = WordSelection(0, 11, tuple(range(8, 12)))
    plan = plan_timing(t, (body,), settings, protect_before=frozenset({8}))
    cut_after = {int(r.start_s) for r in plan.removals}  # gap after word k starts at k.56
    assert 7 not in cut_after  # gap before the payoff word 8 is kept
    assert 9 in cut_after  # gaps inside the payoff are tightened in v2
    teaser = WordSelection(9, 10)
    both = plan_timing(
        t,
        (teaser, body),
        settings,
        protect_before=frozenset({8}),
        ordered=False,
        tighten_segments=frozenset({1}),
    )
    assert both.spans[0].start_s == 9.0 and both.spans[0].end_s == 10.5
    with pytest.raises(ValueError):
        plan_timing(t, (teaser, body), settings)  # v1 refuses reordering


def test_caption_groups_split_on_teaser_boundary_and_keep_case():
    settings = HooksLabSettings()
    words = tuple(CaptionWord(i, "mot", i * 0.3, i * 0.3 + 0.28) for i in range(6))
    groups = plan_caption_groups(
        words, "", settings, max_words=2, uppercase=False, break_after=frozenset({0})
    )
    assert [len(g.words) for g in groups] == [1, 2, 2, 1]
    assert groups[0].lines == ("mot",)


def test_ruptures_first_before_limit_then_every_few_seconds_and_payoff_zoomed():
    words = tuple(CaptionWord(i, "w.", i * 0.5, i * 0.5 + 0.4) for i in range(60))
    marks = {i: "." for i in range(0, 60, 3)}
    candidates = boundaries(words, (6.02,), marks)
    assert any(c.priority == 0 for c in candidates)
    plan = plan_ruptures(candidates, 30.0, zoom_at=20.0)
    assert plan.times[0] <= 1.5
    gaps = [b - a for a, b in zip(plan.times, plan.times[1:], strict=False)]
    assert all(g >= 1.2 for g in gaps) and max(gaps) <= 5.5
    assert any(a <= 20.0 < b for a, b in plan.zoomed)
    # Tight and wide segments alternate: never a permanent zoom.
    assert all(b - a < 8 for a, b in plan.zoomed)


def test_forced_teaser_cut_counts_as_first_rupture():
    candidates = [Boundary(t, 4, i) for i, t in enumerate(np.arange(0.6, 20, 0.5))]
    plan = plan_ruptures(candidates, 20.0, forced=(1.3,))
    assert plan.times[0] == pytest.approx(1.3)


def test_zoom_filter_and_face_containment():
    window = ZoomWindow(1.0, 2.0, 1.1, 0.5, 0.4)
    graph = step_zoom_filter((window,), 1080, 1920, 30)
    assert graph.startswith("zoompan=") and "between(on,30,59)" in graph
    assert step_zoom_filter((), 1080, 1920, 30) == "null"
    with pytest.raises(ValueError):
        step_zoom_filter((ZoomWindow(0, 1, 2.0, 0.5, 0.5),), 1080, 1920, 30)
    face = project_face(
        {"x": 0.45, "y": 0.2, "width": 0.1, "height": 0.2}, "locked_face", 0.5, 16 / 9
    )
    assert face is not None and contained(face, 1.1, 0.5, 0.3)
    assert not contained((0.0, 0.0, 0.2, 0.2), 1.1, 0.9, 0.9)
    wide = project_face({"x": 0.4, "y": 0.2, "width": 0.1, "height": 0.2}, "fit_blur", 0.5, 16 / 9)
    assert wide[1] > 0.3  # inside the fitted band


def test_blind_page_lists_three_local_versions(tmp_path):
    for name in ("a.mp4", "b.mp4", "c.mp4"):
        (tmp_path / name).write_bytes(b"0")
    page = write_blind_review_v2(
        [{"id": "01", "versions": ["a.mp4", "b.mp4", "c.mp4"]}], tmp_path, "s1"
    )
    html = page.read_text()
    assert '"versions": ["a.mp4", "b.mp4", "c.mp4"]' in html and "Revoir le début" in html
    assert "localStorage" in html and "hooks-montage-ratings.json" in html
    with pytest.raises(ValueError):
        write_blind_review_v2([{"id": "01", "versions": ["a.mp4", "b.mp4"]}], tmp_path, "s1")
    with pytest.raises(ValueError):
        write_blind_review_v2(
            [{"id": "01", "versions": ["a.mp4", "b.mp4", "../x.mp4"]}], tmp_path, "s1"
        )
    assert json.loads(json.dumps({"ok": True}))["ok"]


def test_render_v2_single_encode_with_teaser_zoom_and_title(tmp_path):
    from app.pipeline.effects.overlays import make_hook_title
    from app.pipeline.effects.render import compile_lab_edit, probe_source, run_media
    from app.pipeline.effects.render_v2 import render_v2

    settings = HooksLabSettings()
    source = tmp_path / "source.mp4"
    run_media(
        [
            settings.ffmpeg_bin,
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=640x360:r=30:d=6",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=6",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-shortest",
            str(source),
        ],
        settings,
    )
    words = ["quelqu", "un", "m'a", "dit", "un", "truc", "fou", "hier", "soir", "vraiment"]
    t = Transcript(
        "", [TranscriptWord(w, i * 0.55, i * 0.55 + 0.5) for i, w in enumerate(words)], "fr"
    )
    teaser = WordSelection(4, 6, (), "fit_blur")
    body = WordSelection(0, 9, (8, 9), "fit_blur")
    timing = plan_timing(
        t, (teaser, body), settings, ordered=False, tighten_segments=frozenset({1})
    )
    edl = compile_lab_edit(timing, (teaser, body), t, 6, settings)
    hook = make_hook_title(
        ("Ce qu'il a entendu hier soir",),
        0.0,
        2.5,
        tmp_path / "hook.png",
        font_path=settings.font_path,
        size=58,
        min_size=44,
        y=300,
    )
    result = render_v2(
        source=source,
        transcript=t,
        edl=edl,
        output=tmp_path / "out.mp4",
        settings=settings,
        zoom_windows=(ZoomWindow(0.0, 1.0, 1.15, 0.5, 0.45),),
        hook=hook,
        keyword_text="hier soir",
        break_after=frozenset({6}),
    )
    probe = probe_source(tmp_path / "out.mp4", settings)
    assert (probe["width"], probe["height"]) == (1080, 1920) and probe["has_audio"]
    assert result["caption_fusions"][0]["text"] == "quelqu\u2019un"
    assert abs(result["duration_s"] - edl.duration_frames / edl.fps) <= 0.12
    with pytest.raises(ValueError):
        make_hook_title(
            ("x" * 80,),
            0,
            2,
            tmp_path / "h.png",
            font_path=settings.font_path,
            size=58,
            min_size=44,
            y=300,
        )


def test_hook_title_band_stays_inside_the_safe_zone(tmp_path):
    from app.pipeline.effects.overlays import make_hook_title

    settings = HooksLabSettings()
    for text in (
        "Pourquoi attendre une réponse devenait un enfer",
        "Au lycée, il revendait des baskets tellement il voulait partir",
    ):
        asset = make_hook_title(
            layout_lines(text),
            0,
            4.5,
            tmp_path / "t.png",
            font_path=settings.font_path,
            size=settings.hook_title_size,
            min_size=settings.hook_title_min_size,
            y=settings.hook_title_y,
        )
        assert asset.x >= 90 and asset.x + asset.width <= 990


def test_only_audio_silent_gaps_can_be_tightened(tmp_path):
    import importlib.util
    import sys

    from app.pipeline.effects.render import run_media

    spec = importlib.util.spec_from_file_location(
        "hooks_lab_script", "apps/worker/scripts/hooks_lab.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["hooks_lab_script"] = module
    spec.loader.exec_module(module)
    settings = HooksLabSettings()
    source = tmp_path / "tone.mp4"
    # Tone everywhere except 1.0-1.5 s: the first gap is silent, the second is not.
    run_media(
        [
            settings.ffmpeg_bin,
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc='if(between(t,1,1.5),0,0.4*sin(2*PI*220*t))':s=16000:d=4",
            "-c:a",
            "aac",
            str(source),
        ],
        settings,
    )
    words = [
        TranscriptWord("a", 0.1, 1.0),
        TranscriptWord("b", 1.5, 2.5),
        TranscriptWord("c", 3.0, 3.6),
    ]
    t = Transcript("", words, "fr")
    refinement = module.refine_clock({"source": str(source)}, t, 0, 2, settings)
    refined = module.apply_refinement(t, refinement)
    # The 2.5-3.0 s "gap" is sound all the way: the words grow over it, nothing to cut.
    assert refined.words[1].end == refined.words[2].start
    # The silent 1.0-1.5 s gap stays a pause that may be tightened.
    assert refined.words[1].start - refined.words[0].end > 0.3
    assert 1 not in refinement["unverified_boundaries"]


def test_a_second_transcription_vetoes_cuts_where_it_hears_words(tmp_path):
    import importlib.util
    import sys

    from app.pipeline.effects.render import run_media

    spec = importlib.util.spec_from_file_location(
        "hooks_lab_script_v", "apps/worker/scripts/hooks_lab.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["hooks_lab_script_v"] = module
    spec.loader.exec_module(module)
    settings = HooksLabSettings()
    source = tmp_path / "tone.mp4"
    run_media(
        [
            settings.ffmpeg_bin,
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            # A loud burst in the middle of each gap (quiet edges), a low hum elsewhere.
            "aevalsrc='if(between(t,1.2,1.4)+between(t,2.7,2.9),0.5,0.01)"
            "*sin(2*PI*220*t)':s=16000:d=5",
            "-c:a",
            "aac",
            str(source),
        ],
        settings,
    )
    words = [
        TranscriptWord("a", 0.1, 1.0),
        TranscriptWord("b", 1.6, 2.5),
        TranscriptWord("c", 3.1, 3.6),
    ]

    class Fake:
        def words_inside(self, source, start, end):
            return ["euh"] if start < 1.5 else ["il", "faut", "partir"]

    t = Transcript("", words, "fr")
    refinement = module.refine_clock({"source": str(source)}, t, 0, 2, settings, Fake())
    # Both gaps hold sound; the first only a verbal tic, the second real words.
    assert refinement["unverified_boundaries"] == [2]
    assert refinement["filler_or_breath_gaps"] == [{"before_word": 1, "heard": ["euh"]}]


def test_word_edges_grow_over_sound_left_outside_them():
    from app.pipeline.effects.acoustic import Envelope, extend_over_sound

    # 10 ms frames from 1.0 s: loud until 1.10, quiet until 1.40, loud again.
    db = np.array([-10.0] * 10 + [-50.0] * 30 + [-10.0] * 20)
    env = Envelope(1.0, 0.01, db)
    words = [TranscriptWord("a", 0.5, 1.0), TranscriptWord("b", 1.6, 2.0)]
    grown, edits = extend_over_sound(words, 0, 1, env, -30.0)
    assert edits == 1
    assert grown[0].end == pytest.approx(1.10)
    assert grown[1].start == pytest.approx(1.40)
    # Sound all the way through: the gap closes, nothing left to cut.
    loud = Envelope(1.0, 0.01, np.array([-10.0] * 60))
    closed, _ = extend_over_sound(words, 0, 1, loud, -30.0)
    assert closed[0].end == closed[1].start
