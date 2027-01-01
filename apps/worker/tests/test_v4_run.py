"""The editor V4 from the episode to its timelines, with a scripted model. No network."""

import asyncio
import json
import re

import pytest
from montage_story import EPISODE
from v4_story import material

from app.pipeline.tracks import looks
from app.pipeline.v4 import dress as dressing
from app.pipeline.v4 import headline, ideas, music, opening, rules, run, timeline
from app.pipeline.v4.asking import TRUST
from app.pipeline.v4.door import Away
from app.providers.base import ProviderError

# Three invented stories, twelve sentences of six words each.
DOG = [
    "Ma grand-mère vivait seule au village.",
    "Chaque soir elle fermait trois verrous.",
    "Un matin la porte était ouverte.",
    "Il y avait du sang partout.",
    "Mon père a appelé les gendarmes.",
    "Ils ont fouillé toute la maison.",
    "Un chien blessé dormait sous l'évier.",
    "Elle l'avait recueilli pendant la nuit.",
    "Il est resté chez elle ensuite.",
    "Dix ans couché devant sa porte.",
    "Elle ne fermait plus ses verrous.",
    "Le village en parle encore aujourd'hui.",
]
DEBT = [
    "Mon premier patron dormait au bureau.",
    "Il devait quarante mille euros partout.",
    "Un huissier a sonné un lundi.",
    "Il a pris nos trois ordinateurs.",
    "On a travaillé sur du papier.",
    "Une cliente a tout vu passer.",
    "Elle a payé la dette entière.",
    "Personne n'a compris pourquoi elle payait.",
    "C'était la propre femme de l'huissier.",
    "Ils ont divorcé six mois après.",
    "Elle dirige la boîte avec lui.",
    "Il dort encore souvent au bureau.",
]
STORIES = (EPISODE, DOG, DEBT)
NAMES = ("boutique", "grand-mère", "patron")
TITLES = (
    ["Leur boutique a failli couler", "Bastien vend de la porcelaine", "Odile garde la boutique",
     "Deux associés sans un client"],
    ["Trois verrous pour une grand-mère", "Du sang chez une grand-mère",
     "Les gendarmes fouillent un village", "La porte ouverte de grand-mère"],
    ["Patron ruiné à 40.000 euros", "Un huissier embarque trois ordinateurs",
     "Le patron qui dort au bureau", "Trois ordinateurs saisis un lundi"],
)
M = material([line for story in STORIES for line in story])


def words(story, first, last=None):
    """From one sentence of a story to another, as word numbers of the episode."""
    last = first if last is None else last
    return {"from": 72 * story + 6 * first, "to": 72 * story + 6 * last + 5}


class Model:
    """Answers every step the way a careful editor would. `silent`: steps whose answer is of no
    use; `refuses`: a word the second reader refuses to see in a clip."""

    def __init__(self, *, silent=(), refuses=None):
        self.silent, self.refuses, self.asked = set(silent), refuses, []
        self.told = {}  # step -> the first words of its instructions

    async def __call__(self, step, system, text, about):
        self.asked.append((step.name, about))
        self.told.setdefault(step.name, set()).add(system.split("\n\n")[0])
        if step.name in self.silent:
            raise ProviderError("half an answer", kind="truncated")
        return getattr(self, step.name)(text)

    def scout(self, text):
        return {
            "moments": [
                {
                    "from": f"U{12 * n + 1:04d}",
                    "to": f"U{12 * n + 12:04d}",
                    "scene": f"scène {n}",
                    "form": "histoire",
                    "force": 9 - n,
                }
                for n in range(3)
            ]
        }

    def split(self, text):
        rows = self.scout(text)["moments"]
        return {"passages": [{**row, "what": row["scene"]} for row in rows]}

    def duel(self, text):
        rows = re.findall(r"### Paire (\d+)\nA : (.*)\n\nB : (.*)", text)
        return {
            "pairs": [
                {"n": int(n), "won": "A" if len(a) >= len(b) else "B", "sure": 2}
                for n, a, b in rows
            ]
        }

    def plain(self, text):
        cuts = []
        for place in _data(text)["endroits"]:
            story = int(place["de_quoi_ca_parle"][-1])
            cuts.append({"place": place["place"], "title": "droit", "keep": [words(story, 0, 6)]})
        return {"cuts": cuts}

    def ideas(self, text):
        story = int(_data(text)["repere"]["scene"][-1])
        return {"ideas": [{"form": "verdict", "title": "idée",
                           "voice": [words(story, 3), words(story, 0, 2)]}]}

    def opening(self, text):
        heard = _data(text)["clip_pour_l_instant"]["on_entend"]
        story = next(n for n, name in enumerate(NAMES) if name in heard)
        voices = [[words(story, 3), words(story, 0, 2), words(story, 4, 6)],
                  [words(story, 2), words(story, 0, 1), words(story, 3, 6)]]
        return {
            "answer": words(story, 6),
            "strongest": [words(story, 3), words(story, 2)],
            "openings": [{"kind": f"début {k}", "voice": voice} for k, voice in enumerate(voices)],
        }

    def cut(self, text):
        now = _data(text)["on_entend_pour_l_instant"]
        numbers = [re.findall(r"(\d+)·", line) for line in now.splitlines()]
        return {"voice": [{"from": int(n[0]), "to": int(n[-1])} for n in numbers if n]}

    def check(self, text):
        fine = not (self.refuses and self.refuses in _data(text)["clip"])
        return {"true": fine, "clear": True, "joins": True, "problem": "faux"}

    def title(self, text):
        # a line of their own story, never the sentence the clip begins with
        rows = []
        for clip in _data(text)["clips"]:
            story = next(n for n, name in enumerate(NAMES) if name in clip["on_entend"])
            rows.append({"id": clip["id"], "textes": [{"texte": t} for t in TITLES[story]]})
        return {"clips": rows}

    def pick(self, text):
        clips = _data(text)["clips"]
        return {"clips": [{"id": c["id"], "faux": [], "machine": [], "ordre": sorted(c["textes"])}
                          for c in clips]}

    def dress(self, text):
        numbers = [int(n) for n in re.findall(r"(?<!\d)(\d+)·", _data(text)["clip"])]
        return {
            "pictures": [
                {"at": str(n), "show": "live", "size": ("medium", "close")[k % 2], "move": "push"}
                for k, n in enumerate(numbers[::6])
            ],
            "strip_until": "6",
        }


class Distracted(Model):
    """Its second reader is absent-minded the first `times` it is asked. `says` is given the texts
    of a clip and what a careful reader answers about them, and returns what this one answers:
    None when it forgets the clip. `shown`: what it was asked to read, each time."""

    def __init__(self, says, *, times=1):
        super().__init__()
        self.says, self.times, self.shown = says, times, []

    def pick(self, text):
        clips = {clip["id"]: clip["textes"] for clip in _data(text)["clips"]}
        self.shown.append({name: sorted(texts.values()) for name, texts in clips.items()})
        answer = super().pick(text)
        if len(self.shown) <= self.times:
            said = [self.says(clips[clip["id"]], clip) for clip in answer["clips"]]
            answer["clips"] = [clip for clip in said if clip]
        return answer


def _data(text):
    return json.loads(text[: text.rindex("}") + 1])


def any_title(model, text):
    """For a clip that no longer says the word its story is known by."""
    clips = _data(text)["clips"]
    return {"clips": [{"id": c["id"], "textes": [{"texte": t} for t in TITLES[0]]} for c in clips]}


def edited(model, *, stories=2, versions=2, **more):
    papers = {}
    desk = run.Desk(M, model, {"sujet": "essai"}, keep=papers.__setitem__, **more)
    return asyncio.run(run.edit(desk, stories=stories, versions=versions)), papers


# The longest answers seen, thinking included, in tokens: 1,150 questions of the lab and the videos
# of the first customers. One that grows longer goes up here first, then in run.py.
LONGEST = {
    "scout": 13_337, "split": 4_407, "duel": 946, "plain": 14_753, "ideas": 7_204,
    "opening": 10_549, "cut": 8_340, "check": 903, "title": 8_130, "pick": 2_319, "dress": 12_264,
}


@pytest.mark.parametrize("name", LONGEST)
def test_no_answer_is_cut_short_even_if_all_of_it_is_thinking(name):
    step = getattr(run, name.upper())
    for_thinking = {"high": 0.8, "medium": 0.5}[step.effort]
    assert step.max_tokens * for_thinking >= LONGEST[name]


class Paid(Model):
    """Its clips are for a campaign: a reader holds them to the rules of its brief."""

    def hold_rules(self, text):
        asked = _data(text)
        return {"clips": [
            {"id": clip["id"], "regles": [
                {"n": int(n), "verdict": "non" if "patron" in clip["on_entend"] else "oui",
                 "mots": "patron" if "patron" in clip["on_entend"] else None}
                for n in asked["regles"]
            ]}
            for clip in asked["clips"]
        ]}


HELD = [rules.Rule("30 s max", rules.LENGTH, None, 30), rules.Rule("No bosses", rules.CLIP)]


def test_every_clip_of_a_campaign_is_read_against_its_rules_in_one_question():
    model = Paid()
    told, papers = edited(model, stories=3, rules=HELD)
    clips = [clip for story in told for clip in story.versions]
    assert [step for step, _ in model.asked].count("hold_rules") == 1
    assert len(clips) == 6 and papers["rules"]
    for clip in clips:
        wrong = "patron" in clip.words.heard
        expected = rules.Verdict("broken", "patron") if wrong else rules.Verdict("kept")
        assert clip.held == {2: expected}
        assert clip.words.top == clip.titles[0]


def test_without_a_rule_to_read_nobody_is_asked_anything_more():
    for held in ([], HELD[:1]):
        model = Paid()
        told, papers = edited(model, rules=held)
        assert "hold_rules" not in dict(model.asked) and "rules" not in papers
        assert not any(clip.held for story in told for clip in story.versions)


def test_rules_nobody_could_read_cost_no_clip():
    told, _ = edited(Paid(silent={"hold_rules"}), rules=HELD)
    assert len(told) == 2 and not any(clip.held for story in told for clip in story.versions)


def test_a_length_the_campaign_refuses_comes_after_every_other():
    """The bolder ideas say four sentences, the plain cuts seven: the judge prefers the longer."""
    free, _ = edited(Model(), stories=1)
    long = free[0].idea.voice.duration
    held, _ = edited(Model(), stories=1, rules=[rules.Rule("…", rules.LENGTH, None, long - 2)])
    assert held[0].idea.voice.duration < long - 2
    # nothing else to tell: a clip its campaign refuses is better than none
    [told], _ = edited(Model(), stories=1, rules=[rules.Rule("…", rules.LENGTH, None, 1)])
    assert told.versions and told.idea.voice.duration == long


def test_an_episode_becomes_stories_with_two_versions_each():
    told, papers = edited(Model())
    assert len(told) == 2
    for story in told:
        assert len(story.versions) == 2
        first, second = (v.cut.voice.spoken[0].word for v in story.versions)
        assert first != second
        for version in story.versions:
            assert timeline.faults(version.timeline) == [] and version.left_to_fix == []
            assert version.record()["opens_on"].startswith("début")
    assert {"places", "scripts", "duels", "chosen"} <= set(papers)
    assert sum(name.startswith("timeline/") for name in papers) == 4
    for place in papers["places"]:  # with its time and its first words, for whoever has no clock
        assert place["at"] < place["until"] and place["scene"]
        first = M.units[int(place["from"][1:]) - 1]
        assert place["at"] == first.start and place["heard"].startswith(first.text)


BEAT = music.Beat("dur", "/m/dur.mp3", "ose", 140.0, (16.0,))


def test_the_look_changes_neither_what_is_asked_nor_what_is_cut():
    (plain, papers), (chosen, others) = edited(Model()), edited(Model(), look="surligne")
    lines = [[v.timeline for story in told for v in story.versions] for told in (plain, chosen)]
    assert {line.pop("look") for line in lines[1]} == {"surligne"}
    assert {line.pop("look") for line in lines[0]} == {looks.DEFAULT}
    assert lines[0] == lines[1] and papers.keys() == others.keys()


def test_a_beat_is_chosen_once_for_all_the_clips_and_the_pictures_know_where_it_falls():
    seen = []

    class Model_(Model):
        def music(self, text):
            clips = _data(text)["clips"]
            assert all(clip["reponse"] in clip["on_entend"] for clip in clips)
            return {"clips": [{"id": clip["id"], "beat": "dur" if n else None}
                              for n, clip in enumerate(clips)]}

        def dress(self, text):
            seen.append(_data(text).get("beat"))
            return super().dress(text)

    model = Model_()
    stories, papers = edited(model, beats={"dur": BEAT})
    clips = [version for story in stories for version in story.versions]
    assert [name for name, _ in model.asked].count("music") == 1
    without, *others = clips
    assert without.beat is None and without.timeline["music"] is None
    assert others and seen.count(None) == 1
    for clip, told in zip(others, filter(None, seen), strict=True):
        voice, falls = clip.cut.voice, clip.timeline["music"]["pieces"][-1]
        _, hit = music.falls_at(voice, clip.marks)
        assert voice.position(told["frappe"]) == hit and falls["at"] == timeline.ms(hit)
        assert voice.position(told["seul"]) == voice.spoken[-1].until
        assert clip.record()["beat"] == "dur" and falls["from"] == 16_000
        assert clip.cut.voice.silences[-1].until == clip.cut.voice.duration
    assert papers["music"]["chosen"] == {clip.name: "dur" for clip in others}


def test_a_clip_nobody_scored_keeps_its_voice_alone():
    """No beat to offer: the question is not even asked, and nothing changes."""
    model = Model()
    plain, _ = edited(model)
    assert "music" not in [name for name, _ in model.asked]
    silent = Model(silent=["music"])
    kept, _ = edited(silent, beats={"dur": BEAT})
    assert "music" in [name for name, _ in silent.asked]
    assert [v.timeline for s in kept for v in s.versions] == [
        v.timeline for s in plain for v in s.versions]


def test_two_stories_of_a_batch_never_say_the_same_words():
    told, _ = edited(Model(), stories=3)
    said = [{w.word for w in story.versions[0].cut.voice.spoken} for story in told]
    assert len(said) == 3
    assert not (said[0] & said[1] or said[1] & said[2] or said[0] & said[2])


def test_a_writer_who_cuts_one_place_too_many_times_stops_nothing():
    class Prolific(Model):
        def plain(self, text):
            place = _data(text)["endroits"][0]
            story = int(place["de_quoi_ca_parle"][-1])
            ends = [(first, last) for first in (0, 1) for last in range(first + 5, 12)]
            return {"cuts": [{"place": place["place"], "title": "droit", "keep": [words(story, *e)]}
                             for e in ends]}

    told, papers = edited(Prolific())
    assert len(told) == 2
    plain = sorted(name for name in papers["scripts"] if name.startswith("d1"))
    assert plain == [f"d1{letter}" for letter in "abcdefgh"]


def test_an_opening_is_held_to_the_marks_it_was_accepted_with():
    """Asked twice, a writer may name another answer the second time: the opening of the first
    try keeps its own."""

    class TwoTries(Model):
        tries = ((6, 3, [[3], [0, 2], [4, 6]]), (9, 2, [[2], [0, 1], [3, 9]]))
        opened = ()

        def opening(self, text):
            heard = _data(text)["clip_pour_l_instant"]["on_entend"]
            story = next(n for n, name in enumerate(NAMES) if name in heard)
            self.opened = (*self.opened, story)
            answer, strong, voice = self.tries[self.opened.count(story) > 1]
            return {"answer": words(story, answer), "strongest": [words(story, strong)],
                    "openings": [{"kind": "début", "voice": [words(story, *x) for x in voice]}]}

    told, _ = edited(TwoTries())
    for story in told:
        answers = {version.marks.answer for version in story.versions}
        assert len(story.versions) == 2 and len(answers) == 2
        for version in story.versions:
            assert opening.said_at(version.cut.voice, version.marks.answer) is not None


def test_a_second_cut_may_put_back_what_the_first_one_wrongly_took_out():
    """What a cut may add is counted from the opening that won, not from the cut just refused."""

    class Clumsy(Model):
        def cut(self, text):
            data = _data(text)
            now = data["on_entend_pour_l_instant"].splitlines()[:-1]
            first, middle, *last = ([int(n) for n in re.findall(r"(\d+)·", x)] for x in now)
            if "refuse_parce_que" not in data:  # the first cut loses the answer
                self.end = {**getattr(self, "end", {}), first[0]: last[0]}
                return {"voice": [{"from": x[0], "to": x[-1]} for x in (first, middle)]}
            end = self.end[first[0]]  # the second one gives it back, and trims a sentence
            return {"voice": [{"from": x[0], "to": x[-1]} for x in (first, middle[:-6], end)]}

    told, papers = edited(Clumsy())
    for version in (v for story in told for v in story.versions):
        assert len(version.cut.voice.spoken) == 36, papers[f"voice/{version.name}"][-1]["refused"]


def test_an_opening_that_borrows_the_words_of_another_story_does_not_make_a_second_clip_of_them():
    """A passage comes with some air around it, and the next story may live in that air."""

    class Neighbour(Model):
        def opening(self, text):
            if NAMES[2] not in _data(text)["clip_pour_l_instant"]["on_entend"]:
                return super().opening(text)
            voice = [words(1, 6), words(1, 4, 5), words(1, 7, 9)]
            return {"answer": words(1, 9), "strongest": [words(1, 6)],
                    "openings": [{"kind": "emprunté", "voice": voice}]}

        title = any_title

    told, _ = edited(Neighbour())
    assert len(told) == 2
    first, second = ([v.cut.voice for v in story.versions] for story in told)
    assert all(ideas.alike(a, b) <= ideas.MAX_SAME_WORDS for a in first for b in second)


def test_the_stories_come_out_best_first_whatever_order_they_were_chosen_in():
    """Two verdicts and a story: the second verdict is the last one chosen, and not the weakest."""
    shortest = min(range(3), key=lambda n: len(" ".join(STORIES[n][:4])))

    class TwoAlike(Model):
        def ideas(self, text):
            answer = super().ideas(text)
            story = int(_data(text)["repere"]["scene"][-1])
            answer["ideas"][0]["form"] = "histoire" if story == shortest else "verdict"
            return answer

    told, papers = edited(TwoAlike(silent=["plain"]), stories=3)
    assert [story.name for story in told] != [chosen["id"] for chosen in papers["chosen"]]
    assert [story.strength for story in told] == sorted((s.strength for s in told), reverse=True)


def test_a_story_nobody_opened_again_is_told_as_it_was_written():
    told, _ = edited(Model(silent=["opening"]))
    assert len(told) == 2
    for story in told:
        assert [version.record()["opens_on"] for version in story.versions] == ["comme avant"]
        assert story.versions[0].cut.pieces == story.idea.pieces


def test_of_two_tries_at_the_pictures_the_one_with_less_to_fix_is_kept():
    class WorseAgain(Model):
        def dress(self, text):
            answer = super().dress(text)
            if "a_corriger" in _data(text):
                answer["pictures"] = answer["pictures"][:1]  # one picture for the whole clip
            else:
                answer["rewind"] = "S9"  # a silence the clip does not have
            return answer

    told, papers = edited(WorseAgain())
    for version in (v for story in told for v in story.versions):
        assert len(version.dress.pictures) > 1 and len(version.left_to_fix) == 1
    asked = [papers[name]["asked_to_correct"] for name in papers if name.startswith("dress/")]
    assert asked and all("S9" in str(problems) for problems in asked)


def test_two_versions_that_begin_alike_once_they_are_cut_are_one_version():
    """A cut may take out the very sentence that made an opening another one."""

    class Levels(Model):
        def cut(self, text):
            answer = super().cut(text)
            *_, last = answer["voice"]
            if last["to"] - last["from"] == 23:  # the second opening: nothing but its end is kept
                answer["voice"] = [last]
            return answer

        title = any_title

    told, _ = edited(Levels())
    assert len(told) == 2
    for story in told:
        voices = [version.cut.voice for version in story.versions]
        assert voices and not any(
            opening.same_start(a, b) for n, a in enumerate(voices) for b in voices[:n]
        )


def test_a_story_nobody_vouches_for_leaves_its_place_to_the_next():
    told, papers = edited(Model(refuses="verrous"))
    assert len(told) == 2
    assert not any("verrous" in v.record()["heard"] for story in told for v in story.versions)
    refused = [papers[name] for name in papers if name.startswith("voice/")]
    assert any(log[-1]["refused"] == "faux" for log in refused)


def test_a_cut_that_never_comes_leaves_the_opening_as_it_was_written():
    told, _ = edited(Model(silent=["cut"]))
    assert [len(story.versions) for story in told] == [2, 2]


def test_a_clip_whose_pictures_never_come_still_has_some():
    told, _ = edited(Model(silent=["dress"]))
    for version in (v for story in told for v in story.versions):
        assert timeline.faults(version.timeline) == []
        assert max(p.seconds for p in version.dress.pictures) <= dressing.PLAIN_SECONDS[1] + 1


def test_every_clip_wears_its_own_text_written_once_all_the_voices_are_known():
    model = Model()
    told, papers = edited(model, stories=3)
    worn = [v.cut.strip for story in told for v in story.versions]
    assert len(worn) == len(set(worn)) == 6 and all(worn)
    names = [name for name, _ in model.asked]
    assert names.count("title") == names.count("pick") == 1  # six clips, one question
    assert max(n for n, name in enumerate(names) if name == "check") < names.index("title")
    assert names.index("pick") < names.index("dress")
    first = told[0].versions[0]
    assert first.timeline["bands"][0]["text"] == first.cut.strip
    assert first.cut.strip.replace("\n", " ") in first.titles and len(first.titles) == 4
    assert set(papers["titles"]["chosen"]) == {v.name for story in told for v in story.versions}


def test_the_text_at_the_top_may_name_who_the_episode_presents_in_its_own_words():
    given = []

    class Host(Model):
        def scout(self, text):
            return {**super().scout(text), "who": [{"from": "U0004", "to": "U0005"},
                                                   {"from": "U0002", "to": "U0001"}, "Odile"]}

        def title(self, text):
            given.extend(clip["ce_qu_on_sait"] for clip in _data(text)["clips"])
            return super().title(text)

    desk = run.Desk(M, Host(), {}, about="Deux marchands racontent")
    asyncio.run(run.edit(desk, stories=2))
    said = " ".join(M.units[n].text for n in (3, 4))
    assert set(given) == {f"Deux marchands racontent\n{said}"}


def test_a_text_nobody_wrote_or_checked_is_not_worn():
    for step in ("title", "pick"):
        model = Model(silent=[step])
        told, _ = edited(model)
        assert [name for name, _ in model.asked].count(step) == 2
        for version in (v for story in told for v in story.versions):
            assert version.cut.strip == "" and version.timeline["bands"] == []
            assert timeline.faults(version.timeline) == [] and version.left_to_fix == []


def worn(told):
    """The text each version wears, and what its owner may put in its place."""
    return {v.name: (v.cut.strip.replace("\n", " "), v.titles) for s in told for v in s.versions}


def silent_about_o2(texts, clip):
    return None if clip["id"].endswith("o2") else clip


def test_a_reader_who_forgot_a_clip_is_asked_once_more_and_about_that_clip_alone():
    model = Distracted(silent_about_o2)
    told, papers = edited(model, stories=1)
    read, forgotten = sorted(worn(told))
    assert model.shown[1:] == [{forgotten: model.shown[0][forgotten]}]
    assert all(text and text == texts[0] for text, texts in worn(told).values())
    assert papers["titles"]["unread"] == {read: [], forgotten: []}


def test_a_version_nobody_vouches_for_goes_without_a_text_and_the_other_keeps_its_own():
    """What was checked against one voice says nothing about another one."""
    model = Distracted(silent_about_o2, times=9)
    told, papers = edited(model, stories=1)
    read, forgotten = sorted(told[0].versions, key=lambda version: version.name)
    assert len(model.shown) == 2
    assert read.cut.strip and read.timeline["bands"] and len(read.titles) == headline.OFFERED
    assert (forgotten.cut.strip, forgotten.titles, forgotten.timeline["bands"]) == ("", [], [])
    assert timeline.faults(forgotten.timeline) == [] and forgotten.left_to_fix == []
    assert sorted(papers["titles"]["unread"][forgotten.name]) == model.shown[0][forgotten.name]


def test_only_what_was_forgotten_is_read_again_and_a_false_text_never_comes_back():
    false = {}

    def one_is_false(texts, clip):
        letter = clip["ordre"][0]
        false[clip["id"]] = texts[letter]
        return {**clip, "faux": [letter], "ordre": []}

    model = Distracted(one_is_false)
    told, _ = edited(model)
    first, again = model.shown
    assert again == {name: [t for t in texts if t != false[name]] for name, texts in first.items()}
    for name, (text, titles) in worn(told).items():
        assert text and false[name] not in titles and len(titles) == 3


def test_a_reader_who_kept_one_text_or_called_them_all_false_is_not_asked_again():
    keeps_one = Distracted(lambda texts, clip: {**clip, "ordre": clip["ordre"][:1]})
    for text, titles in worn(edited(keeps_one)[0]).values():
        assert text and titles == [text]  # the ones it forgot are not on offer either
    keeps_none = Distracted(lambda texts, clip: {**clip, "faux": sorted(texts)})
    assert all(clip == ("", []) for clip in worn(edited(keeps_none)[0]).values())
    assert len(keeps_one.shown) == len(keeps_none.shown) == 1


def test_however_many_clips_were_forgotten_they_cost_one_question(monkeypatch):
    monkeypatch.setattr(headline, "PER_CALL", 2)
    model = Distracted(lambda texts, clip: None, times=3)
    told, _ = edited(model, stories=3)
    assert [len(clips) for clips in model.shown] == [2, 2, 2, 6]
    assert all(text for text, _ in worn(told).values())


def test_a_writer_whose_texts_are_refused_is_told_why_and_asked_again():
    asked = []

    class Machine(Model):
        def title(self, text):
            asked.append(_data(text)["clips"])
            answer = super().title(text)
            if len(asked) == 1:
                for clip in answer["clips"]:
                    clip["textes"] = [{"texte": "Personne ne s'y attendait"}]
            return answer

    told, _ = edited(Machine())
    assert len(asked) == 2 and all(v.cut.strip for story in told for v in story.versions)
    assert "textes_refuses" not in asked[0][0]
    assert all("usé" in clip["textes_refuses"][0] for clip in asked[1])


def test_the_passages_are_compared_while_the_scout_still_reads():
    compared = asyncio.Event()

    class Slow(Model):
        async def __call__(self, step, system, text, about):
            if step.name == "duel":
                compared.set()
            if step.name == "scout":
                await asyncio.wait_for(compared.wait(), 5)
            return await super().__call__(step, system, text, about)

    told, papers = edited(Slow(), stories=1)
    assert len(told) == 1 and len(papers["sorted"]) == 3


def test_the_scout_or_the_split_alone_is_enough():
    for one in ("scout", "split"):
        told, _ = edited(Model(silent=[one]), stories=1)
        assert len(told) == 1


def test_an_episode_is_only_called_empty_when_everybody_answered():
    class Bored(Model):
        def scout(self, text):
            return {"moments": []}

        def split(self, text):
            return {"passages": []}

    with pytest.raises(run.NothingToEdit):
        edited(Bored())
    with pytest.raises(run.NothingToEdit):
        edited(Model(refuses="e"))  # a letter of every clip
    for silent in (["scout", "split"], ["duel"], ["plain", "ideas"], ["check"]):
        with pytest.raises(run.Unanswered) as stopped:
            edited(Model(silent=silent))
        assert isinstance(stopped.value.__cause__, ProviderError)


@pytest.mark.parametrize("step", ["scout", "opening", "title", "dress"])
def test_a_provider_that_went_away_stops_everything_instead_of_half_a_clip(step):
    class Alone(Model):
        async def __call__(self, asked, system, text, about):
            if asked.name == step:
                raise Away("nobody there")
            return await super().__call__(asked, system, text, about)

    with pytest.raises(Away):
        edited(Alone())


def test_whoever_follows_the_work_hears_each_part_once_in_order():
    heard = []

    async def enter(name):
        heard.append(name)

    edited(Model(), enter=enter)
    assert heard == ["read", "write", "fight", "tell", "present"]


def test_a_question_that_breaks_stops_the_others_and_is_not_swallowed():
    stopped = []

    class Broken(Model):
        async def __call__(self, step, system, text, about):
            if step.name == "split":
                try:
                    await asyncio.sleep(60)
                except asyncio.CancelledError:
                    stopped.append(step.name)
                    raise
            if step.name == "scout":
                await asyncio.sleep(0)
                raise RuntimeError("a bug, not a silence")

    with pytest.raises(RuntimeError):
        edited(Broken())
    assert stopped == ["split"]


def test_a_job_that_is_cancelled_stops_asking():
    waiting = []

    class Slow(Model):
        async def __call__(self, step, system, text, about):
            waiting.append(step.name)
            try:
                await asyncio.sleep(60)
            finally:
                waiting.remove(step.name)

    async def job():
        desk = run.Desk(M, Slow(), {})
        work = asyncio.create_task(run.edit(desk, stories=1))
        while len(waiting) < 2:
            await asyncio.sleep(0)
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
        assert waiting == []

    asyncio.run(job())


def test_only_a_writer_with_the_web_is_told_to_search():
    seen = []

    class Watched(Model):
        async def __call__(self, step, system, text, about):
            if step.name == "ideas":
                seen.append((step.web, "CHERCHE SUR LE WEB" in system))
            return await super().__call__(step, system, text, about)

    edited(Watched(), stories=1)
    edited(Watched(), stories=1, web=True)
    assert set(seen) == {(False, False), (True, True)}


def test_everybody_who_chooses_is_told_whose_face_stops_a_thumb():
    told = {}

    class Watched(Model):
        async def __call__(self, step, system, text, about):
            told.setdefault(step.name, set()).add("QUI LES GENS RECONNAISSENT" in system)
            return await super().__call__(step, system, text, about)

    edited(Watched(), stories=1)
    assert set().union(*told.values()) == {False}
    told.clear()
    edited(Watched(), stories=1, stars=["Bastien"])
    assert {name for name, seen in told.items() if seen == {True}} == {
        "scout", "plain", "ideas", "opening", "dress"
    }


def test_a_writer_who_forgets_the_known_name_is_asked_again_once():
    asked = []

    class Forgetful(Model):
        def title(self, text):
            asked.append(_data(text)["clips"])
            return super().title(text)

        def pick(self, text):
            assert _data(text)["les_gens_les_reconnaissent"] == ["Bastien Delorme"]
            return super().pick(text)

    told, _ = edited(Forgetful(), stories=3, stars=["Bastien Delorme"])
    assert len(asked) == 2 and len(asked[0]) == 6
    assert len(asked[1]) == 4  # the shop's own texts name him
    assert all("ne nomme Bastien Delorme" in clip["textes_refuses"][-1] for clip in asked[1])
    assert all(v.cut.strip for story in told for v in story.versions)


def test_a_known_face_that_is_missing_is_asked_for():
    asked = []

    class Alone(Model):
        def dress(self, text):
            asked.append(_data(text).get("a_corriger", []))
            return super().dress(text)

    edited(Alone(), stories=1, versions=1, stars=["Bastien"])
    assert asked[0] == [] and "Bastien : les gens reconnaissent" in str(asked[1:])


def test_every_instruction_begins_with_the_words_of_the_founder():
    model = Model()
    edited(model)
    assert all(first == {TRUST} for first in model.told.values())
    assert len(model.told) == 11  # one per step of the editor
