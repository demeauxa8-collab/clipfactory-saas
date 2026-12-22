"""The montage editor: what an edit must respect, and what code repairs. No model call."""

import json
from dataclasses import replace

import pytest
from montage_story import EPISODE, example_transcript, silences, talk

from app.models import Transcript, TranscriptWord
from app.pipeline import montage_editor as me
from app.pipeline.clauses import build_clauses
from app.pipeline.editorial import USER_SUFFIX
from app.pipeline.moment_scout import Moment
from app.pipeline.phrases import punctuation_marks
from app.pipeline.treatments import REJECTIONS, ShotTreatment, ZoomKey, check_treatment
from app.providers.base import LLMCallResult

SHOP = talk(EPISODE)
MARKS = punctuation_marks(SHOP)
MOMENT = Moment(rank=0, first=0, last=9, kind="argent", question="Que veut ce client ?",
                why="Une commande énorme.", screen="Une boutique", stop=8)
# "Il a commandé deux cents boîtes.": the answer is "deux cents boîtes".
ANSWER = (33, 35)


def plan(first, last, **tools):
    return {"from": first, "to": last, "role": "tension", **tools}


# The answer's sentence opens the clip, cut right before the answer, then the
# story starts over and ends on the whole sentence. No two plans touch.
TEASER = plan(24, 32, hold=500, out="rewind")
STORY = [TEASER, plan(0, 5), plan(12, 17), plan(24, 35)]


def answer(plans, *, structure="fin_au_debut", reveal=ANSWER, **more):
    return {"structure": structure, "title": "La commande", "why": "On veut savoir.",
            "reflection": {"question": "Que veut-il ?"}, "plans": plans,
            "hooks": ["Un seul client revient.\nIl change tout."],
            "reveal": {"from": reveal[0], "to": reveal[1]} if reveal else None, **more}


def parse(payload, *, transcript=SHOP, moment=MOMENT, structure="fin_au_debut", allowed=None,
          **options):
    return me.parse_edit(
        payload, moment=moment, structure=structure, transcript=transcript,
        allowed=allowed or [(0, len(transcript.words) - 1)],
        marks=punctuation_marks(transcript), **options,
    )


def refusal(payload, **options):
    with pytest.raises(me.EditRejection) as error:
        parse(payload, **options)
    assert len(error.value.detail) > 20  # the model is told what to change
    return error.value.reason


def assert_renderable(edit, *, wide=False, source_captioned=False):
    """The renderer's own rules accept every tool of the edit."""
    mode = "fit_blur" if wide else "face_crop"
    fitted = me.fit_treatments(edit, framings=[(mode, 0.5)] * len(edit.plans),
                               source_captioned=[source_captioned] * len(edit.plans))
    for number, (item, treatment) in enumerate(zip(edit.plans, fitted, strict=True), 1):
        check_treatment(treatment, first_word_id=item.first, last_word_id=item.last,
                        is_last_shot=number == len(fitted), wide=wide,
                        source_captioned=source_captioned)


# --- the prompt's own example -------------------------------------------------


def test_the_example_given_to_the_model_passes_every_rule():
    transcript = example_transcript()
    edit = parse(me.EXAMPLE_EDIT, transcript=transcript, allowed=[(100, 207)],
                 pauses=silences(transcript))
    assert edit.structure == "fin_au_debut" and edit.reveal == (204, 207)
    assert [(p.first, p.last) for p in edit.story] == [(166, 173), (100, 139), (140, 162),
                                                       (163, 207)]
    assert edit.story[1].skips == [(117, 123)]                  # "il s'appelait, euh, je sais plus"
    assert "conseiller, (…) il me dit" in edit.excerpt
    assert len(edit.hooks) == me.HOOK_VARIANTS  # none gives the answer or invents a number
    assert edit.notes == []                                     # nothing to repair or to add
    assert me.AIM_SECONDS[0] <= edit.duration_seconds <= me.AIM_SECONDS[1]
    assert edit.plans[0].hold_ms == 400 and edit.plans[0].out == "rewind"
    assert_renderable(edit)


def test_the_prompt_has_no_hole_left_and_shows_valid_json():
    prompt = me.editor_system_prompt("fr")
    assert "{structures}" not in prompt and "{{" not in prompt
    shown = prompt.split("Montage :\n")[1].split("\n\nRéponds")[0]
    assert json.loads(shown) == me.EXAMPLE_EDIT
    assert all(name in prompt for name in me.STRUCTURES)


# --- suspense -----------------------------------------------------------------


def test_the_end_opens_the_clip_and_the_answer_lands_last():
    edit = parse(answer(STORY))
    assert edit.bounds == [(24, 32), (0, 5), (12, 17), (24, 35)]
    assert "deux cents boîtes" in edit.excerpt.split(" … ")[-1]
    assert "deux cents" not in edit.excerpt.split(" … ")[0]
    assert not edit.approved and edit.hook is None  # nothing passes before the check
    assert_renderable(edit)


@pytest.mark.parametrize("plans,options,reason", [
    ([], {}, "no_plans"),
    ([plan(0, 5)] * 15, {}, "too_many_plans"),
    ([plan(0, 500)], {}, "unknown_word"),
    ([plan("a", 5)], {}, "unknown_word"),
    ([plan(9, 3)], {}, "reversed_range"),
    ([plan(3, 3), plan(0, 23)], {}, "plan_too_short"),
    ([plan(24, 35), *STORY[1:]], {}, "opening_gives_it_away"),
    ([plan(24, 35, hide=[33]), *STORY[1:]], {"structure": "mot_cache"}, None),  # valid
    ([TEASER, plan(0, 5), plan(12, 23)], {}, "answer_missing"),
    (STORY, {"reveal": None}, "no_answer"),
    ([plan(0, 5), plan(12, 23), plan(24, 35)], {}, "opening_not_from_later"),
    ([plan(18, 32), plan(0, 5), plan(24, 35)], {}, "opening_too_long"),
    (STORY, {"structure": "mot_cache"}, "nothing_hidden"),
    ([plan(24, 35, hide=[33]), plan(0, 5), plan(12, 23)],
     {"structure": "mot_cache"}, "hidden_word_never_revealed"),
    ([TEASER, plan(0, 5), plan(12, 17, hide=[14]), plan(24, 35)], {}, "hidden_word_misplaced"),
    ([plan(18, 41, hide=[18, 19, 20, 21, 22, 23, 30]), plan(0, 5), plan(18, 35)],
     {"structure": "mot_cache"}, "too_many_hidden_words"),
    ([plan(0, 5), plan(12, 23), plan(0, 5)], {"structure": "aveu_direct"}, "repeats_itself"),
    ([plan(0, 5), plan(12, 17)], {"structure": "aveu_direct"}, "duration_out_of_bounds"),
])
def test_what_breaks_the_suspense_or_the_story_is_refused(plans, options, reason):
    payload = answer(plans, **options)
    if reason is None:
        assert parse(payload).plans[0].hidden == [33]
    else:
        assert refusal(payload) == reason


def test_a_teaser_may_share_the_start_of_the_answer_but_never_its_last_word():
    """"We made..." opens, "a sale at 69 euros" waits: the secret is kept."""
    shared = [plan(24, 33), *STORY[1:]]                         # "... commandé deux"
    assert parse(answer(shared, reveal=(31, 35))).bounds[0] == (24, 33)
    assert refusal(answer([plan(24, 34), *STORY[1:]], reveal=(31, 35))) == (
        "opening_gives_it_away")                                # most of the answer
    assert refusal(answer([plan(35, 41), *STORY[1:]], reveal=(33, 35))) == (
        "opening_gives_it_away")                                # its last word alone


def test_a_bleep_inside_the_answer_keeps_the_secret():
    edit = parse(answer([plan(24, 35, hide=[33, 34]), *STORY[1:]], structure="mot_cache"))
    assert edit.plans[0].hidden == [33, 34]
    assert me.edit_lines(edit, SHOP)[0].count("[BIP]") == 2
    assert "deux" not in edit.excerpt.split(" … ")[0]
    assert_renderable(edit)


def test_the_model_may_choose_another_structure_but_not_invent_one():
    plans = [plan(0, 5), plan(12, 23), plan(24, 35)]
    assert parse(answer(plans, structure="aveu_direct")).structure == "aveu_direct"
    assert refusal(answer(plans, structure="nouvelle idée")) == "opening_not_from_later"


# --- endings ------------------------------------------------------------------


def direct(*plans, **more):
    return answer(list(plans), structure="aveu_direct", reveal=None, **more)


def test_an_ending_mid_sentence_moves_to_the_nearest_real_stop():
    edit = parse(direct(plan(0, 11), plan(18, 27)))             # "... un client"
    assert edit.bounds[-1] == (18, 29) and "ending_extended" in edit.notes
    edit = parse(direct(plan(0, 11), plan(18, 30)))             # "... revenu. Il"
    assert edit.bounds[-1] == (18, 29) and "ending_trimmed" in edit.notes


def test_an_ending_never_borrows_words_past_a_silence():
    flat = [TranscriptWord(f"mot{i}", i * 0.5, i * 0.5 + 0.4) for i in range(24)]
    late = [TranscriptWord(f"mot{i}", i * 0.5 + 3.0, i * 0.5 + 3.4) for i in range(24, 40)]
    voices = Transcript("x", [*flat, *late], language="fr")
    edit = parse(direct(plan(0, 22)), transcript=voices)
    assert edit.bounds == [(0, 23)]                             # the pause, not the next voice
    endless = Transcript("x", [TranscriptWord(f"mot{i}", i * 0.5, i * 0.5 + 0.45)
                               for i in range(80)], language="fr")
    assert refusal(direct(plan(0, 30)), transcript=endless) == "ending_not_clean"


def test_the_clip_stops_when_the_answer_has_landed():
    """Seven seconds of chat after the answer let people leave."""
    edit = parse(answer([*STORY[:3], plan(24, 47)]))
    assert edit.bounds[-1] == (24, 35) and "ending_trimmed" in edit.notes


def test_tools_leave_with_the_words_that_were_trimmed():
    edit = parse(answer([*STORY[:3], plan(
        24, 47, zoom=[{"at": 33, "to": 1.2, "how": "punch"}, {"at": 44, "to": 1.0, "how": "cut"}],
        sound=[{"at": 45, "kind": "impact"}], big=[46],
    )]))
    last = edit.plans[-1]
    assert [key.at_word_id for key in last.zooms] == [33]
    assert last.sounds == [] and last.big == []


def test_a_loop_ends_where_it_leads_back_to_its_opening():
    edit = parse(answer([plan(24, 35), plan(0, 15)], structure="boucle", reveal=None))
    assert edit.bounds[-1] == (0, 15) and "ending_extended" not in edit.notes


def test_the_clip_stops_once_the_answer_has_landed():
    """A moral or a summary after the answer is where people leave."""
    preaching = answer([*STORY, plan(42, 53)])
    assert refusal(preaching) == "goes_on_after_the_answer"
    trimmed = parse(preaching, last_try=True)  # no other try: code stops the clip itself
    assert trimmed.bounds == parse(answer(STORY)).bounds and "ending_trimmed" in trimmed.notes
    # A confession does not wait for an answer: it may go on.
    confession = answer([plan(24, 35), plan(42, 53)], structure="aveu_direct")
    assert parse(confession).bounds == [(24, 35), (42, 53)]


# --- the cuts, read aloud -----------------------------------------------------


def dive(*plans):
    return answer(list(plans), structure="plongee", reveal=None)


def test_a_story_may_run_in_one_piece():
    """Nearly half of the real Shorts we measured are one unbroken passage."""
    whole = parse(direct(plan(0, 35)))                            # 18 s
    assert whole.bounds == [(0, 35)] and whole.notes == []


def test_what_is_skipped_leaves_the_plan_and_nothing_else():
    edit = parse(direct(plan(0, 35, skip=[[6, 11], [18, 23]])))
    assert edit.story[0].skips == [(6, 11), (18, 23)]
    assert edit.bounds == [(0, 5), (12, 17), (24, 35)]
    assert edit.excerpt.count("(…)") == 2 and "Personne ne" not in edit.excerpt
    # One range alone, or a digression at an edge, reads the same way.
    assert parse(direct(plan(0, 35, skip=[6, 11]))).bounds == [(0, 5), (12, 35)]
    assert parse(direct(plan(0, 35, skip=[[0, 5]]))).bounds == [(6, 35)]
    assert parse(direct(plan(0, 35, skip=[[30, 35]]))).bounds == [(0, 29)]
    # A crumb between two skips is not heard, words that do not exist do not leave.
    assert parse(direct(plan(0, 35, skip=[[6, 10], [12, 17]]))).story[0].skips == [(6, 17)]
    lost = parse(direct(plan(0, 35, skip=[[40, 47], ["x", 3], [9, 8]])))
    assert lost.story[0].skips == [] and lost.notes.count("skip_dropped") == 3
    assert refusal(direct(plan(0, 5, skip=[[0, 5]]), plan(12, 35))) == "nothing_left"


def test_a_bare_hesitation_never_plays():
    words = [replace(w, word="euh,") if i == 9 else w for i, w in enumerate(SHOP.words)]
    edit = parse(direct(plan(0, 35)), transcript=replace(SHOP, words=words))
    assert edit.bounds == [(0, 8), (10, 35)] and "euh" not in edit.excerpt


def test_a_tool_put_on_a_skipped_word_goes_to_the_next_one_heard():
    edit = parse(direct(plan(0, 35, skip=[[6, 11]], zoom={"at": 8, "to": 1.2, "how": "cut"},
                             big=[9], sound={"at": 10, "kind": "impact"})))
    assert [k.at_word_id for k in edit.story[0].zooms] == [12]
    # "Le" carries nothing: the hit and the big word land on "premier".
    assert edit.story[0].sounds[0].at_word_id == 13 and edit.story[0].big == [13]


def test_a_story_cut_to_pieces_is_sent_back():
    long = talk(EPISODE * 3)
    holes = [[i, i + 1] for i in range(4, 100, 4)]
    assert refusal(direct(plan(0, 101, skip=holes)), transcript=long) == "too_many_cuts"


def test_a_cut_never_leaves_a_word_waiting_for_the_next_one():
    # "On a ouvert la" / "Il a commandé...": the first speaker never said that.
    assert refusal(dive(plan(0, 3), plan(30, 41))) == "cut_breaks_the_sentence"
    # The same word is fine when the cut only skips a stumble in the sentence...
    assert parse(dive(plan(0, 3), plan(5, 11), plan(18, 35)))
    # ...inside one plan too: seven words are a cut, one is a stumble.
    assert refusal(dive(plan(0, 35, skip=[[4, 10]]))) == "cut_breaks_the_sentence"
    assert parse(dive(plan(0, 35, skip=[[4, 4]])))
    # ...and right before the answer, where the sentence is cut on purpose.
    assert parse(answer([plan(42, 52, hold=400, out="rewind"), plan(12, 17), plan(18, 23),
                         plan(42, 53)], reveal=(53, 53)))


def test_the_editor_is_told_where_the_transcript_is_deaf_and_never_ends_there():
    holes = frozenset({35})
    text = me.extract_text([(24, 41)], build_clauses(SHOP, MARKS), SHOP, MARKS, holes)
    assert "35·boîtes. [inaudible]" in text
    assert parse(answer(STORY), holes=holes).bounds[-1] == (24, 41)  # the next clean ending


# --- plans and tools ----------------------------------------------------------


def test_plans_that_follow_each_other_are_one_shot_unless_the_picture_stops():
    joined = parse(direct(plan(0, 5, zoom={"at": 2, "to": 1.1}), plan(6, 11, big=[8]),
                          plan(18, 29)))
    assert joined.bounds == [(0, 11), (18, 29)]
    assert joined.plans[0].big == [8] and joined.plans[0].zooms[0].at_word_id == 2
    held = parse(direct(plan(0, 5, hold=400), plan(6, 11), plan(18, 29)))
    assert held.bounds == [(0, 5), (6, 11), (18, 29)]


def test_zooms_keep_their_kind_and_stay_inside_what_the_renderer_accepts():
    edit = parse(direct(
        plan(0, 11, zoom=[{"at": 2, "to": 9, "how": "punch"}, {"at": 3, "to": 1.1, "how": "cut"},
                          {"at": 6, "to": 1.12, "how": "slow"}, {"at": 99, "to": 1.2}], speed=3),
        plan(18, 41, zoom=[{"at": 41, "to": 1.2, "how": "slow"}], speed=1.2),
    ))
    first, last = edit.plans
    assert [(k.at_word_id, k.scale, k.ease_ms) for k in first.zooms] == [
        (2, me.MAX_SCALE, me.PUNCH_MS), (6, 1.12, round(2900 / me.MAX_SPEED))]
    assert first.speed == me.MAX_SPEED and "zoom_dropped:too_close" in edit.notes
    # A slow push asked on the very last word is as short as the renderer allows.
    assert last.zooms[-1].ease_ms == 600
    assert_renderable(edit)


def test_a_hit_lands_on_the_word_that_carries_the_meaning():
    """« la boutique »: a zoom on « la » points at nothing."""
    shot = parse(direct(plan(0, 11, zoom={"at": 3, "to": 1.2, "how": "punch"}, big=[3],
                             sound={"at": 3, "kind": "impact"}), plan(18, 29))).plans[0]
    assert (shot.zooms[0].at_word_id, shot.big, shot.sounds[0].at_word_id) == (4, [4], 4)
    # Weak words are not the same in every language.
    words = [TranscriptWord(w, i * 0.5, i * 0.5 + 0.4) for i, w in enumerate(("car", "l'or"))]
    assert me.is_weak(0, Transcript("", words, language="fr"))
    assert not me.is_weak(0, Transcript("", words, language="en"))
    assert not me.is_weak(1, Transcript("", words, language="fr"))
    assert not me.is_weak(0, Transcript("", words, language=None))


def test_tools_beyond_the_budget_are_dropped_not_refused():
    edit = parse(direct(
        plan(0, 5, hold=5000, out="rewind", label={"at": 0, "text": "Lyon, 2019"},
             sound=[{"at": 1, "kind": "impact"}, {"at": 3, "kind": "gong"}]),
        plan(12, 17, hold=100, out="flash", label={"at": 12, "text": "Le premier hiver"},
             sound=[{"at": 13, "kind": "riser"}, {"at": 15, "kind": "shutter"}]),
        plan(18, 23, hold=300, out="flash", label={"at": 18, "text": "La boutique"}),
        plan(30, 35, out="flash", sound=[{"at": 33, "kind": "impact"}]),
        plan(42, 47, hold=300, out="whip"),
    ))
    assert [p.hold_ms for p in edit.plans] == [me.MAX_HOLD_MS, me.MIN_HOLD_MS, 0, 0, 0]
    # The tape only goes back from an opening taken from later, and nothing
    # follows the last shot.
    assert [p.out for p in edit.plans] == ["hard_cut", "flash", "flash", "hard_cut", "hard_cut"]
    assert [s.kind for p in edit.plans for s in p.sounds] == ["impact", "riser", "shutter"]
    # "2019" is never said, and the third label is one too many.
    assert [p.label.text if p.label else None for p in edit.plans] == [
        None, "Le premier hiver", None, None, None]
    assert {"hold_dropped", "rewind_dropped", "flash_dropped", "sound_dropped"} <= set(edit.notes)
    assert_renderable(edit)


def test_a_jump_back_in_time_always_reads_as_one():
    edit = parse(answer([plan(24, 32), *STORY[1:]]))
    assert edit.plans[0].out == "rewind" and "rewind_added" in edit.notes


def test_a_label_has_time_to_be_read_and_never_states_an_unsaid_number():
    late = parse(direct(plan(0, 11, label={"at": 11, "text": "Dans la boutique"}), plan(18, 29)))
    assert late.plans[0].label.at_word_id == 0                  # its word came too late
    hurried = {"at": 12, "text": "Le premier mois, à Lyon"}
    short = parse(direct(plan(0, 11), plan(12, 13, label=hurried),
                         plan(18, 29)))
    assert short.plans[1].label is None and "label_dropped:no_time_to_read" in short.notes
    invented = parse(direct(plan(0, 11, label={"at": 0, "text": "Lyon, 2019"}), plan(18, 29)))
    assert invented.plans[0].label is None
    assert "label_dropped:unspoken_number" in invented.notes
    for text in ("😱 incroyable", "x", "un texte beaucoup trop long pour une étiquette"):
        dropped = parse(direct(plan(0, 11, label={"at": 0, "text": text}), plan(18, 29)))
        assert dropped.plans[0].label is None and "label_dropped:format" in dropped.notes


# --- written hooks ------------------------------------------------------------


def test_a_written_hook_never_gives_the_answer_nor_an_unsaid_number():
    edit = parse(answer(STORY, hooks=[
        "Il commande 200 boîtes", "Un client leur doit 5 000 euros", "Un client revient",
    ]))
    assert edit.hooks == ["Un client revient"]
    assert "hook_dropped:gives_the_answer" in edit.notes
    # Without a secret to keep, the number may be shown.
    assert "Il commande 200 boîtes" in parse(
        direct(plan(0, 5), plan(12, 35), hooks=["Il commande 200 boîtes"])).hooks


# --- one structure per clip ----------------------------------------------------


def test_clips_of_one_episode_do_not_share_their_structure():
    moments = [replace(MOMENT, rank=i) for i in range(5)]
    chosen = me.assign_structures(moments)
    assert len(set(chosen)) == 5 and chosen[0] == "mot_cache"   # money: hide the amount
    assert me.assign_structures(moments[:1], used=["mot_cache"]) == ["fin_au_debut"]
    unknown = replace(MOMENT, kind="promo")
    assert me.assign_structures([unknown]) == [me._KIND_STRUCTURES["histoire"][0]]


# --- what the editor reads ------------------------------------------------------


def test_the_extract_is_whole_clauses_around_the_moment_and_its_links():
    long = talk(EPISODE * 6)                                    # 72 clauses, 3 s each
    units = build_clauses(long)
    moment = replace(MOMENT, first=20, last=22, links=((60, 60),))
    ranges = me.extract_ranges(moment, units, long)
    starts = {unit.from_word for unit in units}
    ends = {unit.to_word for unit in units}
    assert len(ranges) == 2 and all(a in starts and b in ends for a, b in ranges)
    words = long.words
    assert 30 <= words[20 * 6].start - words[ranges[0][0]].start <= me.CONTEXT_SECONDS
    near = me.extract_ranges(replace(moment, links=((23, 24),)), units, long)
    assert len(near) == 1                                       # touching passages are one


def test_a_very_long_moment_gets_less_context_not_a_longer_prompt():
    fast = Transcript("x", [TranscriptWord("oui", i * 0.12, i * 0.12 + 0.1)
                            for i in range(3000)], language="fr")
    units = build_clauses(fast, {i: "." for i in range(9, 3000, 10)})
    moment = replace(MOMENT, first=100, last=140)
    (first, last), = me.extract_ranges(moment, units, fast)
    assert last - first + 1 <= me.MAX_EXTRACT_WORDS


def test_the_editor_sees_word_numbers_and_where_the_voice_stops():
    transcript = example_transcript()
    marks = punctuation_marks(transcript)
    units = build_clauses(transcript, marks)
    text = me.extract_text([(100, 162)], units, transcript, marks)
    assert "107·ans, /" in text and "139·mois. //" in text
    assert "100·Quand 101·j'ai" in text and "99·" not in text


def test_the_request_carries_the_refusal_or_the_viewer_words():
    def ask(**more):
        text = me.editor_request(MOMENT, structure="mot_cache", taken=["boucle"],
                                 brief={"ton": "direct"}, extract="[0.0] 0·On", **more)
        return json.loads(text.removesuffix(USER_SUFFIX))

    first = ask()
    assert first["structure_demandee"] == "mot_cache"
    assert first["structures_des_autres_clips"] == ["boucle"]
    assert not {"refuse_parce_que", "retour_d_un_spectateur", "ton_montage_precedent"} & set(first)
    again = ask(previous=[plan(0, 5)], refusal="Trop court.")
    assert again["refuse_parce_que"] == "Trop court." and again["ton_montage_precedent"]
    watched = ask(previous=[plan(0, 5)], viewer="Il serait parti à 4 s.")
    assert watched["retour_d_un_spectateur"].startswith("Il serait parti") and watched["consigne"]


async def test_the_editor_call_is_bounded():
    seen = {}

    class Provider:
        async def chat_json(self, **kwargs):
            seen.update(kwargs)
            return LLMCallResult(payload={}, tokens_in=1, tokens_out=1, model="m")

    await me.call_editor(Provider(), "editor-model", request="{}", language="fr")
    assert seen["model"] == "editor-model" and seen["max_tokens"] == me.EDITOR_MAX_TOKENS
    assert seen["system"] == me.editor_system_prompt("fr")


# --- fitting the tools to the picture --------------------------------------------

LOADED = [
    plan(24, 35, hide=[33], out="rewind", hold=500, big=[26],
         zoom=[{"at": 26, "to": 1.3, "how": "punch"}], label={"at": 24, "text": "La boutique"}),
    plan(0, 5, big=[3]), plan(12, 17, zoom=[{"at": 12, "to": 1.25, "how": "slow"}]),
    plan(24, 35, sound=[{"at": 33, "kind": "impact"}], big=[34]),
]


def test_a_full_width_picture_takes_a_smaller_zoom_and_keeps_its_own_words():
    edit = parse(answer(LOADED, structure="mot_cache"))
    close = me.fit_treatments(edit, framings=[("face_crop", 0.5)] * 4,
                              source_captioned=[False] * 4)
    assert close[0].zooms[0].scale == 1.3 and close[0].labels and close[1].emphasis_word_ids
    wide = me.fit_treatments(edit, framings=[("fit_blur", 0.5)] * 4, source_captioned=[False] * 4)
    assert max(k.scale for t in wide for k in t.zooms) == 1.12
    captioned = me.fit_treatments(edit, framings=[("face_crop", 0.5)] * 4,
                                  source_captioned=[True] * 4)
    assert max(k.scale for t in captioned for k in t.zooms) == 1.12
    assert not any(t.labels or t.emphasis_word_ids for t in captioned)
    assert_renderable(edit)
    assert_renderable(edit, wide=True)


def test_a_tool_the_renderer_refuses_is_dropped_and_the_clip_lives():
    edit = parse(answer(LOADED, structure="mot_cache"))
    treatments = edit.treatments
    relaxed = me.relax_treatments(treatments, "segment_0:label_too_short_to_read")
    assert relaxed[0].labels == () and relaxed[0].zooms == treatments[0].zooms
    assert relaxed[1:] == treatments[1:]
    assert me.relax_treatments(relaxed, "segment_0:label_too_short_to_read") is None  # no loop


@pytest.mark.parametrize("reason", [
    "segment_0:muted_on_source_captions",   # showing the word would give the answer away
    "segment_0:muted_too_long", "segment_9:look", "sound_pack_unavailable",
    "segment_0:partial_boundary_word", "final_duration_out_of_bounds:4.000", "",
])
def test_a_refusal_that_is_not_about_a_spare_tool_still_refuses_the_clip(reason):
    assert me.relax_treatments([ShotTreatment(look="mono", zooms=(ZoomKey(3, 1.1),))],
                               reason) is None


def test_every_refusal_of_the_renderer_has_a_decision():
    """A new code in the renderer must be sorted here, not discovered in production."""
    droppable = {code for _, codes in me._TOOL_REFUSALS for code in codes}
    assert droppable <= REJECTIONS
    assert REJECTIONS - droppable == {
        "malformed", "sound_pack_unavailable", "picture_bounds", "picture_is_the_voice",
        "muted_word", "muted_every_word", "muted_too_long", "muted_on_source_captions",
    }


# --- what is kept ----------------------------------------------------------------


def test_an_edit_can_be_read_back_and_saved():
    edit = parse(answer(LOADED, structure="mot_cache"))
    lines = me.edit_lines(edit, SHOP)
    assert lines[0].startswith("1. [0:12, 5.9 s] Et puis un client est revenu Il a commandé [BIP]")
    assert "image figée 0.5 s" in lines[0] and "retour en arrière" in lines[0]
    record = me.edit_record(edit)
    assert json.loads(json.dumps(record)) == record
    assert record["method"] == "montage_v3" and record["moment"]["from"] == "U0001"
    assert [p["words"] for p in record["plans"]] == [[24, 35], [0, 5], [12, 17], [24, 35]]
    assert [p["part"] for p in record["plans"]] == [0, 1, 2, 3] and len(record["story"]) == 4
