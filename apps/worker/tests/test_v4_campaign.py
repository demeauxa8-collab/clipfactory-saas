"""The campaign of a video: who is in it, and what the code refuses to believe. No network."""

import asyncio
import json
import time
from dataclasses import replace

import pytest
from v4_story import material

from app.pipeline.v4 import campaign as c
from app.pipeline.v4.asking import TRUST
from app.pipeline.v4.material import named
from app.providers.base import ProviderError

INFO = {
    "title": "Odile Marchetti raconte la faillite de sa boutique",
    "channel": "Basile Quéré",
    "channel_follower_count": 1_200_000,
    "upload_date": "20260314",
    "description": "Mon invitée a tout perdu à 40 ans.\nPromo : https://exemple.test/x?ref=1\n"
    "Contact : bonjour@exemple.test",
    "chapters": [{"title": "La boutique", "start_time": 0}, {"title": ""}, "abîmé"],
}
PAGE = c.Page.from_info(INFO)
M = replace(material(), turns=[(0.0, 11.0, "personne 1"), (11.0, 40.0, "personne 2")])
READ = "https://www.exemple.test/portrait/odile?utm_source=x"
ANSWER = {
    "people": [
        {
            "name": "Basile Quéré",
            "role": "host",
            "voice": "personne 2",
            "known_for": "Il reçoit ceux qui ont tout perdu",
            "facts": [{"says": "1,2 million de personnes le suivent.", "source": "page"}],
        },
        {
            "name": "Odile Marchetti",
            "role": "guest",
            "voice": "personne 1",
            "known_for": "La porcelaine de Limoges",
            "facts": [
                {"says": "Elle a tout perdu à 40 ans.", "source": "page"},
                {"says": "Ils ont perdu dix mille euros.", "source": "video"},
                {"says": "Elle a revendu sa maison.", "source": "https://exemple.test/portrait/odile/"},
            ],
        },
    ],
    "stars": ["Basile Quéré"],
    "audience": "Ceux qui n'osent pas se lancer.",
    "works": [{"says": "Le jour où l'huissier a sonné.", "source": READ}],
    "words": ["faillite", "faillite", "repartir de zéro"],
    "avoid": ["Rire de la faillite."],
}


def read(answer=ANSWER, *, links=(READ,), given=None, page=PAGE, m=M):
    return c.parse(answer, page=page, m=m, given=given or {}, links=links)


def person(**more):
    return {**ANSWER["people"][0], **more}


def test_the_page_comes_without_what_it_sells():
    assert PAGE.title == INFO["title"] and PAGE.published == "2026-03-14"
    assert PAGE.chapters == ("La boutique",)
    assert "40 ans" in PAGE.about and "http" not in PAGE.about and "@" not in PAGE.about
    assert "abonnes" not in c.Page.from_info({"channel_follower_count": None}).record()
    assert c.Page.from_info({}).record() == {}


def test_every_step_reads_who_to_put_forward():
    found = read()
    assert found.stars == ("Basile Quéré",)
    assert found.names == {"personne 1": "Odile Marchetti", "personne 2": "Basile Quéré"}
    brief = found.brief()
    assert brief["a_mettre_en_avant"] == ["Basile Quéré"]
    assert brief["personnes"][0] == "Basile Quéré · reçoit · Il reçoit ceux qui ont tout perdu"
    assert brief["mots_du_public"] == ["faillite", "repartir de zéro"]


def test_somebody_nobody_names_is_not_in_the_video():
    found = read({**ANSWER, "people": [person(name="Ursule Vandamme"), person()],
                  "stars": ["Ursule Vandamme", "basile quéré", "Basile Quéré"]})
    assert [p.name for p in found.people] == ["Basile Quéré"]
    assert found.stars == ("Basile Quéré",)


def test_a_name_the_transcription_misspelt_is_still_somebody():
    heard = replace(M, transcript=replace(M.transcript, text="Je reçois Odile Marcheti ce soir"))
    alone = c.Page(title="Une faillite")
    kept = read({**ANSWER, "people": [person(name="Odile Marchetti")]}, page=alone, m=heard)
    assert [p.name for p in kept.people] == ["Odile Marchetti"]
    assert read({**ANSWER, "people": [person(name="Odile Marchetti")]}, page=alone).people == ()


def test_one_voice_is_one_person():
    found = read({**ANSWER, "people": [person(), person(name="Odile Marchetti")]})
    assert [p.voice for p in found.people] == ["personne 2", ""]
    assert read({**ANSWER, "people": [person(voice="personne 7")]}).names == {}


@pytest.mark.parametrize(
    ("says", "source", "kept"),
    [
        ("Elle a revendu sa maison.", "http://exemple.test/portrait/odile#haut", True),
        ("Elle a revendu sa maison.", "https://exemple.test/autre", False),
        ("Elle a revendu sa maison.", "https://exemple.test", False),
        ("Elle a revendu sa maison.", "javascript:alert(1)", False),
        ("Elle a revendu sa maison.", "", False),
        ("Elle a tout perdu à 40 ans.", "page", True),
        ("Elle a tout perdu à 50 ans.", "page", False),
        ("Un matin, Ursule est partie.", "video", False),
        ("Ils emploient vingt personnes.", "Video", True),
        ("", "page", False),
    ],
)
def test_a_fact_is_worth_the_page_it_was_read_on(says, source, kept):
    found = read({**ANSWER, "people": [person(facts=[{"says": says, "source": source}])]})
    assert [fact.says for fact in found.people[0].facts] == ([says] if kept else [])


def test_what_was_read_on_the_web_helps_to_choose_and_is_not_published():
    found = read()
    assert "revendu sa maison" in found.dossier() and "huissier" in found.dossier()
    assert "http" not in found.dossier() and "revendu" not in found.about()
    assert "dix mille" not in found.dossier()  # the video itself is already read by everybody
    assert "dix mille euros" in found.about() and "Odile Marchetti · invité" in found.about()
    # Limoges is neither on the page nor in the video: it stays in the brief
    assert "Limoges" not in found.about() and "Limoges" in str(found.brief())


def test_half_of_a_warning_is_never_kept():
    long = "Ne coupe pas sa phrase avant la fin. " + "Elle dit le contraire ensuite, " * 12
    found = read({**ANSWER, "avoid": [long, "x" * 400, "", None]})
    assert found.avoid[0] == "Ne coupe pas sa phrase avant la fin."
    assert found.avoid[1].endswith("…") and len(found.avoid[1]) <= c.LINE
    assert len(found.avoid) == 2


def test_the_owner_has_the_last_word():
    found = read(given={"audience": "Les commerçants", "goal": ""})
    assert found.brief()["audience"] == "Les commerçants" and "goal" not in found.brief()
    fixed = c.corrected(found, {
        "people": [{"name": "Odile Marchetti", "role": "guest", "voice": "personne 1",
                    "facts": [{"says": "Elle a rouvert à Nantes."}]}, "abîmé", {"name": ""}],
        "stars": ["Odile Marchetti"],
        "avoid": [],
    })
    assert [p.name for p in fixed.people] == ["Odile Marchetti"]
    assert fixed.stars == ("Odile Marchetti",) and fixed.avoid == ()
    assert "rouvert à Nantes" in fixed.about()  # what they confirm may be published
    assert fixed.words == found.words  # what they did not touch stays


def test_what_is_kept_reads_back_the_same():
    found = read()
    kept = json.loads(json.dumps(found.record()))
    sources = [f["source"] for p in kept["people"] for f in p["facts"]]
    assert read(kept, links=[*sources, *(w["source"] for w in kept["works"])]) == found


def test_what_is_kept_is_built_again_without_being_checked_again():
    found = read()
    kept = json.loads(json.dumps(found.record()))
    assert c.Campaign.from_record(kept) == replace(found, said="")
    for broken in ({}, {**kept, "people": [{"name": "Odile", "nickname": "?"}]}):
        with pytest.raises((KeyError, TypeError)):
            c.Campaign.from_record(broken)


def test_the_next_video_of_the_channel_starts_from_what_does_not_belong_to_this_one():
    owner = {"people": [{"name": "Basile Quéré", "role": "host", "voice": "personne 2",
                         "facts": [{"says": "Il a tenu une boutique."}]},
                        {**ANSWER["people"][1], "facts": []}]}
    known = c.corrected(read(), owner).beyond_this_video()
    assert [p.voice for p in known.people] == ["", ""]
    assert [f.source for p in known.people for f in p.facts] == [c.OWNER]
    assert read().beyond_this_video().people[1].facts == (
        c.Fact("Elle a revendu sa maison.", READ),
    )  # what the page and the video say is left with them


def test_what_an_earlier_search_found_holds_without_being_found_again():
    known = c.Campaign(
        people=(c.Person("Basile Quéré", facts=(
            c.Fact("Il a tenu une boutique.", c.OWNER), c.Fact("Il vit à Brest.", READ))),),
        works=(c.Fact("Le jour où l'huissier a sonné.", "https://exemple.test/autre"),),
    )
    answer = {
        "people": [person(facts=[
            {"says": "Il a tenu une boutique.", "source": "owner"},
            {"says": "Il vit à Brest.", "source": READ},
            {"says": "Il a tout inventé.", "source": "owner"},
        ])],
        "works": [{"says": "L'huissier.", "source": "https://exemple.test/autre"}],
    }
    found = c.parse(answer, page=PAGE, m=M, given={}, known=known)
    assert found.people[0].facts == known.people[0].facts  # nobody speaks for the owner
    assert [work.says for work in found.works] == ["L'huissier."]
    alone = c.parse(answer, page=PAGE, m=M, given={})
    assert alone.people[0].facts == () == alone.works


@pytest.mark.parametrize(
    "answer", [None, [], "x", {}, {"people": None}, {"people": {"name": "Basile Quéré"}}]
)
def test_what_is_not_an_answer_is_not_a_campaign(answer):
    assert read(answer) is None


def test_an_answer_full_of_rubbish_still_gives_what_is_good():
    found = read({
        "people": [None, 3, {"name": None}, person(facts="x", known_for=None, role=[], voice=7)],
        "stars": "Basile Quéré", "works": {"a": 1}, "words": 5, "avoid": "x", "audience": None,
    })
    assert found.people == (c.Person("Basile Quéré"),)
    assert found.stars == ("Basile Quéré",) and found.works == () == found.words == found.avoid


def prepared(*answers, **more):
    """What `prepare` makes of these answers, one after the other, and what it asked."""
    asked = []

    async def ask(system, text, web):
        assert system.startswith(TRUST)
        question = json.loads(text[: text.rindex("}") + 1])
        asked.append((web, "CHERCHE SUR LE WEB" in system, question))
        answer = answers[len(asked) - 1]
        if isinstance(answer, BaseException):
            raise answer
        return answer, [READ]

    made = asyncio.run(c.prepare(M, PAGE, {"goal": "des vues"}, ask, today="2026-12-23", **more))
    return made, asked


def test_a_clip_never_waits_for_the_web():
    silence = ProviderError("half an answer", kind="truncated")
    made, asked = prepared(ANSWER)
    assert made.stars and [web for web, *_ in asked] == [True]
    made, asked = prepared(silence, ANSWER)
    assert made.stars and [(web, told) for web, told, _ in asked] == [(True, True), (False, False)]
    made, asked = prepared("not an answer", silence)
    assert made == c.Campaign(given={"goal": "des vues"}) and made.brief() == {"goal": "des vues"}
    assert made.names == {} and made.about() == made.dossier() == ""
    made, asked = prepared(ANSWER, web=False)
    assert [web for web, *_ in asked] == [False]


def test_a_bug_or_a_cancelled_job_is_not_a_silence():
    for broken in (RuntimeError("a bug"), asyncio.CancelledError()):
        with pytest.raises(type(broken)):
            prepared(broken)


def test_the_question_holds_the_page_the_voices_and_what_is_already_known():
    _, asked = prepared(ANSWER, known=read())
    text = asked[0][2]
    assert text["page_de_la_video"]["chaine"] == "Basile Quéré"
    assert text["etiquettes"] == ["Odile", "personne 1", "personne 2"]
    assert text["deja_su"] and text["fiche_du_client"] == {"goal": "des vues"}
    assert "— personne 1 —" in text["debut_de_la_video"]


def test_people_are_called_by_their_names_everywhere():
    crop = M.shots[1].crops["Odile"]
    before = replace(
        M,
        cameras={"large": "personne 1 à gauche, personne 12 à droite"},
        shots=[replace(M.shots[1], speaks="personne 1", note="on voit personne 1",
                       crops={"personne 1": crop, "personne 12": crop}, smiles={"personne 1": ()},
                       away={"personne 12": {}}, titled={"personne 1": crop["medium"]})],
        faces=[replace(M.faces[0], who="personne 12")],
    )
    after = named(before, {"personne 1": "Odile Marchetti", "personne 9": "Personne", "": "x"})
    shot = after.shots[0]
    assert after.cameras["large"] == "Odile Marchetti à gauche, personne 12 à droite"
    assert shot.speaks == "Odile Marchetti" and shot.note == "on voit Odile Marchetti"
    assert set(shot.crops) == {"Odile Marchetti", "personne 12"}
    assert set(shot.smiles) == set(shot.titled) == {"Odile Marchetti"}
    assert after.faces[0].who == "personne 12"
    assert after.speaker(1.0, 1.4) == "Odile Marchetti"
    assert after.speaker(12.0, 12.4) == "personne 2"
    assert named(before, {}) is before


def test_the_video_is_read_once_however_many_facts_are_checked_against_it(monkeypatch):
    """Three hours of words, read again for every line of the answer, stop everything else."""
    tokens, read_whole = c._tokens, []

    def counted(text):
        if len(text) >= len(M.transcript.text):
            read_whole.append(text)
        return tokens(text)

    monkeypatch.setattr(c, "_tokens", counted)
    says = [f"Ils ont perdu dix mille euros, {n} fois." for n in (0, 1)]
    facts = [{"says": line, "source": "video"} for line in says]
    found = read({"people": [{**person(), "facts": facts}]})
    assert [fact.says for fact in found.people[0].facts] == says
    assert len(read_whole) == 1


def test_the_links_of_a_page_go_and_a_page_of_signs_is_read_at_once():
    page = "Merci à (https://exemple.fr/a?b) et www.exemple.fr, puis odile@exemple.fr. Par @nolwa"
    assert c._LINK.sub("", page).split() == "Merci à et puis Par @nolwa".split()
    began = time.perf_counter()
    for signs in ("@" * 5000, "a@" * 2500, "a" * 5000, "w" * 2500 + "@" * 2500, "@a." * 1600):
        c._LINK.sub("", signs)
    assert time.perf_counter() - began < 1
