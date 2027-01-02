"""Which face carries which name (pipeline/shot_names.py and shot_calls.py).

Every talk here is made up, and so is everybody in it. Most of these tests ask for nothing: a
name under the wrong face is worse than no name at all, so what must fail is a wrong link.
"""

from itertools import pairwise
from types import SimpleNamespace

import pytest

from app.pipeline.shot_calls import Name, calls, find_name, sentences_of, sounds, text_of
from app.pipeline.shot_names import SURE, _Formula, _host_scores, call_by_name, name_them

HOST = {"name": "Solenne Kermadec", "role": "host"}
GUEST = {"name": "Idriss Valcourt", "role": "guest"}
MAUD = {"name": "Maud Verlinden", "role": "guest"}
ONE, TWO, THREE = "personne 1", "personne 2", "personne 3"
OFF = "?"  # a voice nobody on screen owns


class Talk:
    """``lines``: who says it, then what is said, one line after the other."""

    def __init__(self, *lines, texts=(), doubts=(), shift=0.0):
        self.words, turns, at = [], [], 0.0
        for who, text in lines:
            start = at
            for word in text.split():
                self.words.append({"word": word, "start": round(at, 2), "end": round(at + 0.26, 2)})
                at += 0.3
            turns.append((who, start, at - 0.04, text))
            at += 0.5
        self.lines = turns
        people = sorted({who for who, *_ in turns if who != OFF} | {who for who, *_ in texts})
        self.persons = [{
            "id": who, "seen": 60.0,
            "speaks": sum(b - a for name, a, b, _ in turns if name == who),
            "turns": [[a + shift, b + shift] for name, a, b, _ in turns if name == who],
            "doubts": [[a, b] for name, a, b, text in turns if name == who
                       and any(part in text for part in doubts)],
            "texts": [{"text": text, "from": a, "to": b} for name, text, a, b in texts
                      if name == who],
        } for who in people]

    def names(self, *people):
        links = name_them(self.persons, people, self.words)
        assert all(link["confidence"] >= SURE for link in links.values() if link["name"])
        assert all(link["proofs"] for link in links.values() if link["name"])
        return {who: link["name"] for who, link in links.items()}


ASKED = (  # what the host asks and what is answered, without any name
    (TWO, "Comment est-ce que tout a commencé ?"),
    (ONE, "J'ai ouvert un atelier dans la cave de ma tante, et personne n'y croyait."),
    (TWO, "Et combien de temps ça a duré ?"),
    (ONE, "Trois ans, avec une seule machine et beaucoup de poussière partout."),
    (TWO, "Qu'est-ce qui a tout changé ?"),
    (ONE, "Un hôtel a commandé deux cents lampes le même jour, on a dormi sur place."),
    (TWO, "Et aujourd'hui, vous êtes combien ?"),
    (ONE, "Quarante, et nous cherchons encore du monde pour le printemps prochain."),
)


def interview(*more, first=(), **kwargs):
    return Talk((TWO, "Bienvenue sur la chaîne, on parle de lumière aujourd'hui."), *first, *ASKED,
                *more, **kwargs)


# --- what gives a name ----------------------------------------------------------


def test_the_host_and_the_guest_get_their_names():
    talk = interview((TWO, "Merci beaucoup Idriss."), (ONE, "Merci à toi, c'était un plaisir."))
    links = name_them(talk.persons, [HOST, GUEST], talk.words)
    assert (links[ONE]["name"], links[TWO]["name"]) == ("Idriss Valcourt", "Solenne Kermadec")
    assert (links[ONE]["role"], links[TWO]["role"]) == ("guest", "host")
    # Every link says why, with a moment to go and listen to.
    called = next(proof for proof in links[ONE]["proofs"] if proof["kind"] == "first_name")
    said = next(start for who, start, _, text in talk.lines if text.startswith("Merci beaucoup"))
    assert called["at"] == pytest.approx(said + 0.6, abs=0.1) and "Idriss" in called["text"]
    assert {proof["kind"] for proof in links[TWO]["proofs"]} >= {"questions", "welcome", "page"}


CALLED_TWICE = (
    (TWO, "Idriss, tu dormais où pendant ces trois années ?"),
    (ONE, "Sur place, entre deux cartons, avec une couverture de déménageur qui sentait le "
          "gasoil et un réveil posé sur la machine, parce que le four sonnait toutes les heures."),
    (TWO, "Je reviens au bruit. Dis-moi, Idriss, tu le supportais comment avec tous ces cartons ?"),
    (ONE, "Je montais le son de la radio, et ma tante ne s'est jamais plainte de rien, ni du bruit "
          "ni de la poussière, elle disait que la maison n'avait jamais été aussi vivante."),
)


def test_a_first_name_said_twice_is_enough_when_the_page_says_no_role():
    talk = interview(*CALLED_TWICE, (TWO, "Merci infiniment Idriss."), (ONE, "Merci à vous."))
    names = talk.names("Solenne Kermadec", "Idriss Valcourt")
    assert names == {ONE: "Idriss Valcourt", TWO: ""}
    # Said once, in two words that may be the neighbour's, it is not enough.
    once = interview((TWO, "Merci Idriss."), (ONE, "Merci à vous."))
    assert once.names("Solenne Kermadec", "Idriss Valcourt") == {ONE: "", TWO: ""}


def test_the_sentence_after_a_name_may_say_that_it_is_a_call():
    talk = interview((TWO, "Idriss, une question. Tu dormais où pendant ces trois années ?"),
                     (ONE, "Sur place, entre deux cartons."))
    link = name_them(talk.persons, [HOST, GUEST], talk.words)[ONE]
    assert [proof["text"] for proof in link["proofs"] if proof["kind"] == "first_name"] == [
        "Idriss, une question."]


def test_a_name_heard_with_another_spelling_is_the_same_name():
    talk = interview((TWO, "Merci Matilde."), (ONE, "Merci à toi."))
    guest = SimpleNamespace(name="Mathilde Hazebrouck", role="guest")
    assert talk.names(HOST, guest)[ONE] == "Mathilde Hazebrouck"
    assert sounds("mathilde") == sounds("matilde") and sounds("julie") != sounds("julien")


def test_a_banner_names_the_one_who_is_alone_under_it():
    banner = (ONE, "IDRISS VALCOURT Créateur de lampes", 8.0, 12.0)
    both = "Idriss Valcourt", "Maud Verlinden"
    named = {ONE: "Idriss Valcourt", TWO: ""}
    assert interview(texts=[banner]).names(*both) == named
    # It stays a moment too long, over the next shot; as long over both, it is a title.
    assert interview(texts=[banner, (TWO, banner[1], 12.0, 12.6)]).names(*both) == named
    assert not any(interview(texts=[banner, (TWO, banner[1], 12.0, 14.0)]).names(*both).values())
    # Never sure on its own as when people also say it.
    link = name_them(interview(texts=[banner]).persons, both, interview().words)[ONE]
    assert SURE <= link["confidence"] < 0.98
    assert link["proofs"][0]["says"] == (
        "le nom est écrit à l'image pendant que personne 1 y est seul")


def test_a_banner_says_what_nobody_is_saying_at_that_time():
    said = (ONE, "Les gens écrivent toujours Idriss Valcourt avec un seul s, c'est comme ça.")
    talk = interview(said)
    start = next(at for _, at, _, text in talk.lines if text == said[1])

    def named(at):
        shown = [(ONE, "IDRISS VALCOURT", at, at + 4.0)]
        return interview(said, texts=shown).names("Idriss Valcourt", "Maud Verlinden")[ONE]

    assert named(8.0) == "Idriss Valcourt"
    assert named(start) == ""  # the caption of what is said


def test_a_name_of_four_letters_is_read_with_what_follows_it():
    banner = (ONE, "NORA Créatrice de lampes en papier plié à la main", 8.0, 12.0)
    assert interview(texts=[banner]).names("Nora", "Maud Verlinden")[ONE] == "Nora"


@pytest.mark.parametrize("short", ["Ben", "Al", "Mister K", "D.", "\N{FIRE}"])
def test_a_name_too_short_to_be_looked_for_never_stops_a_video(short):
    """One letter, a word people say all the time, or no letter at all: nobody can tell when it is
    said or written, so nothing is proved by it. The page may still say who it is."""
    banners = [(ONE, "IDRISS VALCOURT", 8.0, 12.0), (TWO, short, 14.0, 17.0)]
    talk = interview(texts=banners)
    assert talk.names("Idriss Valcourt", short) == {ONE: "Idriss Valcourt", TWO: ""}
    host = {"name": short, "role": "host"}
    assert talk.names("Idriss Valcourt", host) == {ONE: "Idriss Valcourt", TWO: short}


def test_every_proof_can_be_read_and_checked():
    thanks = (ONE, "Merci de m'avoir invité, vraiment, ça me touche.")
    talk = interview((TWO, "Merci Idriss."), first=[thanks])
    links = name_them(talk.persons, [HOST, GUEST], talk.words)

    def said(who, kind):
        return [(proof["says"], proof["text"], proof["at"]) for proof in links[who]["proofs"]
                if proof["kind"] == kind]

    def when(text):
        return round(next(start for _, start, _, line in talk.lines if text in line), 2)

    first = "Comment est-ce que tout a commencé ?"
    assert said(TWO, "questions") == [
        ("pose 4 des 4 questions auxquelles l'autre répond", first, when(first))]
    assert said(ONE, "questions") == [
        ("répond : personne 2 pose 4 des 4 questions", first, when(first))]
    welcome = "Bienvenue sur la chaîne, on parle de lumière aujourd'hui."
    assert said(TWO, "welcome") == [("parle en hôte", welcome, when(welcome))]
    assert said(ONE, "welcome") == [("remercie de l'invitation", thanks[1], when(thanks[1]))]
    assert said(ONE, "page") == [
        ("la page donne à Idriss Valcourt le rôle « invité »", "", None)]
    assert said(ONE, "first_name") == [(
        "personne 2 l'appelle par son nom, et c'est l'autre qui écoute", "Merci Idriss.",
        pytest.approx(when("Merci Idriss") + 0.3))]


def test_what_speaks_for_somebody_else_is_said_too():
    talk = interview(*CALLED_TWICE, (ONE, "Et toi, Idriss, tu dormais où ?"), (TWO, "Chez moi."))
    link = name_them(talk.persons, [HOST, GUEST], talk.words)[ONE]
    assert [proof["says"] for proof in link["against"]] == [
        "personne 1 dit ce nom à quelqu'un d'autre"]
    assert len([proof for proof in link["proofs"] if proof["kind"] == "first_name"]) == 2


def test_who_is_the_guest_is_only_said_when_the_host_is_known():
    links = name_them(interview().persons, [HOST, GUEST], interview().words)
    assert (links[TWO]["role"], links[ONE]["role"]) == ("host", "guest")
    three = Talk((ONE, "Il a plu toute la nuit, tu as vu ?"), (TWO, "Oui, partout."),
                 (THREE, "Chez moi aussi, tu sais."), (ONE, "Tu habites loin ?"), (TWO, "Non."))
    assert {link["role"] for link in name_them(three.persons, [], three.words).values()} == {None}


def test_only_the_people_who_talk_are_weighed():
    """A street film has twenty faces: weighing every way to name them all would take hours."""
    passers = [f"personne {n}" for n in range(4, 24)]
    talk = Talk(*THREE_PEOPLE, *((who, "Je passais par là.") for who in passers))
    people = HOST, GUEST, MAUD, *(f"Inconnu Numéro{n}" for n in range(12))
    names = talk.names(*people)
    assert names[TWO] == "Solenne Kermadec" and names[ONE] in ("Idriss Valcourt", "")
    assert names[THREE] in ("Maud Verlinden", "") and not any(names[who] for who in passers)
    link = name_them(talk.persons, people, talk.words)["personne 9"]
    assert link == {"name": "", "confidence": 0.0, "role": None, "proofs": []}


def test_a_presentation_counts_at_the_opening_only():
    """Later on, "je reçois" may be about any other day."""
    present = (TWO, "Aujourd'hui je reçois Idriss Valcourt."), (ONE, "Bonjour à tous.")
    long = [line for _ in range(14) for line in ASKED]  # more than five minutes

    def proofs(*lines):
        talk = Talk(*lines)
        link = name_them(talk.persons, [HOST, GUEST], talk.words)[ONE]
        return [proof["says"] for proof in link["proofs"] if proof["kind"] == "introduction"]

    assert proofs(*present, *long) == ["personne 2 le présente"]
    assert proofs(*long, *present) == []


# --- the traps ------------------------------------------------------------------


def test_an_absent_who_is_quoted_gets_no_face():
    absent = {"name": "Thibault Arnoux", "role": "other"}
    talk = interview(
        (ONE, "Thibault Arnoux m'a tout appris, Thibault travaillait la nuit."),
        (TWO, "Tu connais Thibault depuis longtemps ?"),
        (ONE, "Il me disait toujours : Thibault, tu en fais trop, alors tu imagines."),
        (TWO, "Thibault, si tu nous regardes, on t'embrasse."),
        (ONE, "Merci Thibault, si tu nous écoutes."),
        (TWO, "Merci Idriss."), (ONE, "Merci à toi."),
    )
    assert talk.names(HOST, GUEST, absent) == {ONE: "Idriss Valcourt", TWO: "Solenne Kermadec"}
    links = name_them(talk.persons, [absent], talk.words)
    assert {link["name"] for link in links.values()} == {""}
    assert "maybe" not in links[ONE] and "maybe" not in links[TWO]


def test_a_guest_who_repeats_what_people_tell_them_does_not_name_the_host():
    talk = interview(
        (ONE, "Ma mère me dit : Idriss, tu travailles trop. Elle me répète Idriss, tu verras."),
        (TWO, "Elle a raison, tu crois ?"), (ONE, "Bien sûr."),
    )
    assert talk.names("Idriss Valcourt") == {ONE: "", TWO: ""}


def test_a_first_name_they_share_says_nothing():
    talk = interview((TWO, "Camille, tu dormais où ?"), (ONE, "Sur place."),
                     (TWO, "Merci Camille."), (ONE, "Merci à toi."))
    both = "Camille Kermadec", "Camille Valcourt"
    assert talk.names(*both) == {ONE: "", TWO: ""}
    # With the roles, the page and the questions tell which Camille is which.
    host, guest = ({"name": name, "role": role} for name, role in zip(
        both, ("host", "guest"), strict=True))
    assert talk.names(host, guest) == {ONE: "Camille Valcourt", TWO: "Camille Kermadec"}


def test_two_guests_with_the_same_first_name_stay_without_a_name():
    talk = interview(
        (THREE, "Moi j'ai commencé bien plus tard, par hasard, dans un garage."),
        (TWO, "Merci Idriss."), (ONE, "Merci à toi."),
        (TWO, "Merci Idriss."), (THREE, "Merci, à très vite."),
    )
    names = talk.names(HOST, GUEST, {"name": "Idriss Montaigu", "role": "guest"})
    assert names == {ONE: "", TWO: "Solenne Kermadec", THREE: ""}


ASKED_BACK = (  # a guest who interviews the host
    (ONE, "Et toi, tu dors combien d'heures ?"), (TWO, "Sept, quand tout va bien chez moi."),
    (ONE, "Tu as toujours voulu faire ça ?"), (TWO, "Depuis mes dix ans, je crois bien."),
    (ONE, "Et ta première émission, c'était quand ?"), (TWO, "Il y a six ans, dans ma cuisine."),
    (ONE, "Tu gagnes ta vie avec ?"), (TWO, "Oui, depuis deux ans, enfin presque."),
    (ONE, "Ça te plaît toujours autant ?"), (TWO, "Plus que jamais, oui, chaque semaine."),
    (ONE, "Et tu comptes continuer ?"), (TWO, "Aussi longtemps que possible, évidemment."),
)


def test_a_guest_who_asks_the_questions_stays_the_guest():
    welcome = "Bienvenue sur la chaîne, je suis ravie de te recevoir."
    thanks = (TWO, "Merci Idriss d'être venu."), (ONE, "Avec grand plaisir.")
    talk = Talk((TWO, "Aujourd'hui je reçois Idriss Valcourt. " + welcome), (ONE, "Merci à toi."),
                *ASKED_BACK, *thanks)
    assert talk.names(HOST, GUEST) == {ONE: "Idriss Valcourt", TWO: "Solenne Kermadec"}
    # With less than that, a doubt, and never the names the wrong way round.
    names = Talk((TWO, welcome), (ONE, "Merci à toi."), *ASKED_BACK, *thanks).names(HOST, GUEST)
    assert names[ONE] != "Solenne Kermadec" and names[TWO] != "Idriss Valcourt"


def test_what_is_said_never_tells_for_certain_who_receives():
    """However many questions and welcomes: the names that are called may still say no."""
    asked = {TWO: [()] * 60}
    formulas = [_Formula(TWO, 9.0, 0.0, "Bienvenue"), _Formula(ONE, -9.0, 1.0, "Merci de…")]
    scores = _host_scores([ONE, TWO], asked, formulas, unseen=1.0)
    assert scores[TWO] == 0.0 and scores[ONE] == scores[OFF] == -5.0


def test_the_questions_alone_do_not_make_a_host():
    # Nobody welcomes anybody and no name is said: the questions would point at the wrong one.
    talk = Talk(*ASKED_BACK, *ASKED_BACK, *ASKED_BACK)
    links = name_them(talk.persons, [HOST, GUEST], talk.words)
    assert {link["name"] for link in links.values()} == {""}
    assert links[ONE]["confidence"] < SURE and links[ONE]["maybe"] == "Solenne Kermadec"


def unseen(lines):
    """The same talk, with a host who stays behind the camera."""
    return [(OFF if who == TWO else who, text) for who, text in lines]


def test_a_host_who_is_only_a_voice_gives_a_name_to_nobody():
    welcome = (TWO, "Bienvenue sur la chaîne, on parle de lumière aujourd'hui.")
    talk = Talk(*unseen([welcome, *ASKED, *CALLED_TWICE]))
    links = name_them(talk.persons, [HOST, GUEST], talk.words)
    assert links[ONE]["name"] == "Idriss Valcourt" and links[ONE]["role"] == "guest"
    assert "une voix hors champ" in links[ONE]["proofs"][0]["says"]
    # Nobody says the name of the guest: the only face never gets the one of the host.
    for lines in (unseen([welcome, *ASKED]), unseen(ASKED)):
        assert Talk(*lines).names(HOST, GUEST)[ONE] in ("Idriss Valcourt", "")
        assert Talk(*lines).names(HOST) == {ONE: ""}


def test_a_host_who_is_only_a_voice_and_has_the_first_name_of_the_guest():
    host, guest = {**HOST, "name": "Idriss Kermadec"}, GUEST
    talk = Talk(*unseen([*ASKED, *CALLED_TWICE]))
    assert talk.names(host, guest)[ONE] in ("Idriss Valcourt", "")
    assert talk.names("Idriss Kermadec", "Idriss Valcourt") == {ONE: ""}
    assert talk.names(host) == {ONE: ""}


def test_two_voices_taken_for_one_name_nobody():
    # The map gave the words of the host, who is not filmed or never moves, to the guest: they
    # would welcome, say goodbye and get the name of the host.
    lines = [(ONE, text) for _, text in (
        (TWO, "Bienvenue sur la chaîne, je suis ravie de te recevoir."), *ASKED, *CALLED_TWICE,
        (TWO, "Abonnez-vous, on se retrouve la semaine prochaine."))]
    for talk in (Talk(*lines), Talk(*lines, texts=[(TWO, "ATELIER", 3.0, 4.0)]),
                 Talk(*lines, (OFF, "Voilà."))):  # one word of a technician
        for people in ((HOST, GUEST), (HOST,), (GUEST,)):
            assert set(talk.names(*people).values()) == {""}
    # What is written over the picture still counts.
    banner = Talk(*lines, texts=[(ONE, "IDRISS VALCOURT", 8.0, 12.0)])
    assert banner.names("Idriss Valcourt", "Maud Verlinden") == {ONE: "Idriss Valcourt"}


def test_somebody_who_sits_there_without_a_word_is_not_named():
    talk = Talk(*unseen([*ASKED, *CALLED_TWICE]), texts=[(TWO, "ATELIER", 3.0, 4.0)])
    names = talk.names(HOST, GUEST, MAUD)
    assert names[TWO] == "" and names[ONE] in ("Idriss Valcourt", "")


THREE_PEOPLE = (
    (TWO, "Bienvenue à tous, on parle de lumière ce soir."),
    (TWO, "Idriss, tu as commencé dans une cave, raconte-nous."),
    (ONE, "C'était la cave de ma tante, et personne n'y croyait vraiment."),
    (TWO, "Et toi Maud, tu faisais quoi à ce moment-là ?"),
    (THREE, "Je vendais des journaux à la gare, très loin de tout ça."),
    (TWO, "Qu'est-ce qui vous a réunis ?"),
    (ONE, "Une panne d'électricité dans tout le quartier, un soir de décembre."),
    (TWO, "Maud, tu te souviens de ce soir-là ?"),
    (THREE, "Comme si c'était hier, on ne voyait plus rien du tout."),
    (TWO, "Merci Idriss."), (ONE, "Merci à toi pour ce moment."),
)


def test_three_people_each_get_their_own_name():
    everybody = {ONE: "Idriss Valcourt", TWO: "Solenne Kermadec", THREE: "Maud Verlinden"}
    assert Talk(*THREE_PEOPLE).names(HOST, GUEST, MAUD) == everybody
    # In any order, and with somebody the page only mentions.
    assert Talk(*THREE_PEOPLE).names("Thibault Arnoux", MAUD, GUEST, HOST) == everybody


def test_two_hosts_may_receive_together():
    """One of them leads, the other sits with the guest: both links stay likely."""
    talk = Talk(*THREE_PEOPLE)
    links = name_them(talk.persons, [HOST, MAUD | {"role": "host"}, GUEST], talk.words)
    assert links[ONE]["name"] == "Idriss Valcourt"
    likely = {who: links[who]["maybe"] for who in (TWO, THREE)}
    assert likely == {TWO: "Solenne Kermadec", THREE: "Maud Verlinden"}
    assert all(0.8 < links[who]["confidence"] < SURE for who in likely)


def test_among_three_people_a_guest_nobody_calls_stays_without_a_name():
    lines = [(who, text.replace("Maud, ", "").replace(" Maud", "").replace("Idriss, ", "").replace(
        " Idriss", " beaucoup")) for who, text in THREE_PEOPLE]
    names = Talk(*lines).names(HOST, GUEST, MAUD)
    assert names[ONE] == names[THREE] == "" and names[TWO] in ("Solenne Kermadec", "")


def test_a_caption_or_the_title_of_the_show_is_not_a_banner():
    people = "Idriss Valcourt", "Maud Verlinden"
    said = (TWO, "Je lisais Idriss Valcourt dans le journal hier matin.")
    at = interview(said).lines[-1][1]
    caption = [(TWO, "IDRISS VALCOURT", at, at + 2)]
    assert interview(said, texts=caption).names(*people) == {ONE: "", TWO: ""}
    title = [(who, "Maud Verlinden", 1.0, 20.0) for who in (ONE, TWO)]
    assert interview(texts=title).names(*people) == {ONE: "", TWO: ""}
    # Laid over the guest for a moment, inside a long text that speaks of somebody else.
    long = [(ONE, "Le livre que tout le monde a lu après Maud Verlinden et ses lampes", 5.0, 9.0)]
    assert interview(texts=long).names(*people) == {ONE: "", TWO: ""}


def test_nothing_is_proved_while_nobody_knows_who_speaks():
    lines = *CALLED_TWICE, (TWO, "Merci Idriss."), (ONE, "Merci à toi.")
    assert interview(*lines).names("Idriss Valcourt")[ONE] == "Idriss Valcourt"
    assert interview(*lines, doubts=("Idriss",)).names("Idriss Valcourt") == {ONE: "", TWO: ""}
    # A doubt of an instant is not one about the whole sentence.
    talk = interview(*lines)
    for person in talk.persons:
        person["doubts"] = [[start, start + 0.1] for start, _ in person["turns"]]
    assert talk.names("Idriss Valcourt")[ONE] == "Idriss Valcourt"


@pytest.mark.parametrize("said", [
    ((TWO, "Idriss, tu dormais où ?"), (ONE, "Sur place."), (TWO, "Merci Idriss."),
     (ONE, "Merci à toi.")),
    CALLED_TWICE,
])
def test_a_page_with_the_roles_the_wrong_way_round_loses_against_what_people_say(said):
    names = interview(*said).names({**HOST, "role": "guest"}, {**GUEST, "role": "host"})
    assert names[ONE] in ("Idriss Valcourt", "") and names[TWO] in ("Solenne Kermadec", "")


@pytest.mark.parametrize("late", [-1.5, -1.0, -0.5, 0.5, 1.0, 1.5])
def test_a_map_that_changes_voice_too_soon_or_too_late_gives_no_wrong_name(late):
    # The first words of a turn go to the neighbour: "Idriss, …" seems to be said by Idriss.
    lines = (*CALLED_TWICE, (TWO, "Merci Idriss."), (ONE, "Merci à toi, c'était très bien."),
             (TWO, "Idriss, tu reviens quand tu veux."), (ONE, "Dès que l'atelier respire."))
    for people in ((HOST, GUEST), ("Solenne Kermadec", "Idriss Valcourt"), ("Idriss Valcourt",)):
        names = interview(*lines, shift=late).names(*people)
        assert names[ONE] in ("Idriss Valcourt", "") and names[TWO] in ("Solenne Kermadec", "")


def test_a_name_that_only_opens_the_turns_of_a_late_map_is_not_enough():
    answer = (ONE, "Je ne sais plus très bien, il y avait la poussière, la machine, ma tante, et "
                   "puis un matin tout le quartier est venu voir ce qu'on faisait là-dedans.")
    lines = [line for asked in (
        "Idriss, tu dormais où ?", "Idriss, tu mangeais quoi ?", "Idriss, tu gagnais combien ?",
        "Idriss, tu voyais qui ?", "Idriss, tu rentrais quand ?", "Idriss, tu en es où ?",
    ) for line in ((TWO, asked), answer)]
    assert interview(*lines, shift=1.0).names("Idriss Valcourt") == {ONE: "", TWO: ""}


def test_nobody_is_named_without_people_or_without_words():
    talk = interview()
    assert talk.names() == {ONE: "", TWO: ""}
    assert name_them([], [HOST], talk.words) == {}
    assert {link["name"] for link in name_them(talk.persons, [HOST, GUEST], []).values()} == {""}


# --- how a name is said ---------------------------------------------------------


def spoken(text):
    return sentences_of([{"word": word, "start": k * 0.3, "end": k * 0.3 + 0.2}
                         for k, word in enumerate(text.split())])


def said_of(name, text, **more):
    """Every time this name puts its owner in the room."""
    sentences = spoken(text)
    return [call for before, sentence, after in zip(
        ((), *sentences), sentences, (*sentences[1:], ()), strict=False)
        for call in calls(sentence, Name.of(name), before=before, after=after, **more)]


@pytest.mark.parametrize(("text", "kinds"), [
    ("Merci Nora.", ["called"]),
    ("Alors Nora, tu as commencé quand ?", ["called"]),
    ("Et donc toi, Nora, raconte.", ["called"]),
    ("Aujourd'hui je reçois Nora Quillivic.", ["presented"]),
    ("Elle c'est Nora Quillivic, elle dessine des ponts.", ["presented"]),
    ("Nora m'a appris à lire.", []),
    ("Je suis allé chez Nora, tu vois le genre.", []),
    ("Nora, elle te ressemble beaucoup.", []),
    ("Bonjour Nora Montaigu.", []),
    ("On m'a dit : Nora, tu exagères.", []),
    ("Nora, Idriss, Maud et toi, bien sûr.", []),
    ("Nora Montaigu, tu la connais ?", []),
    ("Anne-Nora, tu viens ?", []),
    ("Nora ?", []),
    ("Le livre s'appelle Nora, tu l'as lu ?", []),
    ("Nora, si tu nous regardes, bravo.", []),
    ("Nora, un bisou. J'espère que tu nous écoutes.", []),
    # Thanked or greeted, and not only quoted.
    ("Merci beaucoup à toi, ma chère Nora.", ["called"]),
    ("Merci à Nora.", []),
    ("Merci Nora pour ce livre.", []),
    ("Merci Nora pour ton livre.", ["called"]),
    ("Merci Nora, c'est fini.", ["called"]),
    ("Et voilà, on arrive au bout de ces deux heures, merci beaucoup Nora.", ["called"]),
    ("Bonjour Nora on commence.", ["called"]),
    ("Bon Merci Nora.", ["called"]),
    # Another first name, another last name, half of a double one.
    ("Merci Nora-Lise.", []),
    ("Je reçois Anne Nora.", []),
    ("Anne Nora, tu viens ?", []),
    ("Bonjour Nora Quillivic Directrice des ponts.", ["called"]),
    # Spoken to: "tu", or something asked of her, not too far from her name.
    ("Nora, raconte.", ["called"]),
    ("Nora, il pleut.", []),
    ("Nora, je t'écoute.", ["called"]),
    ("Nora, y a-t-il du pain ?", []),
    ("Nora, tu vois, il pleut.", []),
    ("Nora, est-ce que tu viens ?", ["called"]),
    ("Nora, est venue hier avec toi.", []),
    ("Nora, une question. Tu viens d'où ?", ["called"]),
    ("Nora, une question. Il vient d'où ?", []),
    ("Nora, une question sur le prix du pain et celui des légumes frais au marché, tu vois où ?",
     []),
    ("Et toi, Nora ?", ["called"]),
    # Only words that open a sentence come before her name, and not too many of them.
    ("Bon ben alors donc et Nora, tu viens ?", ["called"]),
    ("Bon ben alors oui donc et Nora, tu viens ?", []),
    ("Alors, Nora, vous venez ?", ["called"]),
    ("Ton livre Nora, tu le vends ?", []),
    ("Bon, Idriss, Nora, vous venez ?", []),
    ("Bon, Nora, Idriss, vous venez ?", []),
    # Words that somebody repeats, and words that only look like it.
    ("Elle me dit, Nora, tu exagères.", []),
    ("Il te dit, Nora, tu exagères.", []),
    ("Genre, Nora, tu exagères.", []),
    ("Elle a écrit « Nora, tu exagères » hier.", []),
    ("Ton livre « Les ponts » est beau, Nora, tu restes ?", ["called"]),
    ("Elle me disait. Nora, tu exagères.", []),
    ("Elle me disait souvent ces choses. Nora, tu exagères.", ["called"]),
    ("Elle me dit. Bon alors et donc Nora, tu viens ?", ["called"]),
    ("Ça veut dire quoi, Nora, tu restes ?", ["called"]),
    ("Je te l'ai dit, Nora, tu travailles trop.", ["called"]),
    # Presented.
    ("Nora est avec nous ce soir.", ["presented"]),
    ("Voici Nora Quillivic.", ["presented"]),
    ("Voici Nora.", []),
    # Without a capital anywhere, and with one that is missing here only.
    ("merci nora.", ["called"]),
    ("Merci nora.", []),
])
def test_a_name_is_only_a_proof_when_its_owner_is_there(text, kinds):
    assert [call.kind for call in said_of("Nora Quillivic", text)] == kinds


def test_how_sure_a_call_is():
    def sure(text):
        (call,) = said_of("Nora Quillivic", text)
        return call.sure, call.asks

    assert sure("Merci Nora.") == (1.0, False)
    assert sure("Merci Norah.") == (0.5, False)  # heard, not written as expected
    assert sure("Nora, tu exagères.") == (0.8, False)
    assert sure("Nora, tu exagères ?") == sure("Nora, dis-moi.") == (0.8, True)
    assert sure("Voici Nora Quillivic.") == (0.6, False)
    assert sure("Aujourd'hui je reçois Nora.") == (1.0, False)
    # Later than the opening, somebody who is presented may be anybody.
    assert said_of("Nora Quillivic", "Aujourd'hui je reçois Nora.", opening=False) == []


@pytest.mark.parametrize(("name", "text", "times"), [
    ("Jean-Luc Quillivic", "Merci Jeanluc.", 1),
    ("Mathilde Quillivic", "Merci Mat hilde.", 1),
    ("Dr. Nora Quillivic", "Merci Nora.", 1),
    ("Anne Lise Quillivic", "Merci Anne Lise.", 1),
    ("Léo Quillivic", "Merci Léa.", 0),
    ("Julien Quillivic", "Merci Julie.", 0),
    ("Paul Quillivic", "Merci Paula.", 0),
    ("Clémentine Quillivic", "Merci Blémentine.", 0),
    ("Emmanuelle Quillivic", "Merci Emanuelle.", 1),
])
def test_a_name_is_found_as_it_is_heard(name, text, times):
    assert len(said_of(name, text)) == times


def test_a_sentence_ends_with_its_mark_or_with_a_silence():
    words = [("C'est", 0.0), ("là,", 0.3), ("peut-être", 0.6), ("bien", 3.0), ("sûr.", 3.3),
             ("Oui", 3.6)]
    sentences = sentences_of([{"word": w, "start": at, "end": at + 0.2} for w, at in words])
    assert [text_of(sentence) for sentence in sentences] == ["C'est là, peut-être", "bien sûr.",
                                                             "Oui"]
    long = spoken("un deux trois quatre cinq six sept huit neuf dix onze Nora treize quatorze "
                  "quinze seize dix-sept dix-huit dix-neuf vingt vingt-et-un vingt-deux")[0]
    (found,) = find_name(long, Name.of("Nora Quillivic"))
    assert text_of(long, found.first, found.after) == (
        "… deux trois quatre cinq six sept huit neuf dix onze Nora treize quatorze quinze seize "
        "dix-sept dix-huit dix-neuf vingt vingt …")


def test_a_common_word_is_not_a_name():
    rose = Name.of("Rose Quillivic", ["Le Doc", "R."])
    for text in ("Il a offert une rose à sa mère.", "Le livre est là.", "R est une lettre."):
        words = [{"word": w, "start": k, "end": k + 0.5} for k, w in enumerate(text.split())]
        assert not [found for sentence in sentences_of(words)
                    for found in find_name(sentence, rose)]


# --- writing the names ----------------------------------------------------------


def test_the_names_go_everywhere_in_the_map():
    plans = {
        "cameras": {"A": {"who": "personne 1", "what": "gros plan, personne 1"},
                    "K": {"who": "personne 10", "what": "personne 10 à gauche"}},
        "shots": [{"speaks": "personne 2", "note": "on entend personne 2, hors champ",
                   "crops": {"personne 1": {"wide": [0.5, 0.5, 1.0]}}}],
        "turns": [[0.0, 1.5, "personne 1"]],
    }
    links = {ONE: {"name": "Idriss Valcourt"}, TWO: {"name": "", "maybe": "Solenne Kermadec"}}
    named = call_by_name(plans, links)
    assert named["cameras"]["A"] == {"who": "Idriss Valcourt", "what": "gros plan, Idriss Valcourt"}
    assert named["cameras"]["K"] == plans["cameras"]["K"]
    assert named["shots"][0]["speaks"] == "personne 2"  # not sure enough: it stays as it was
    assert list(named["shots"][0]["crops"]) == ["Idriss Valcourt"]
    assert named["turns"] == [[0.0, 1.5, "Idriss Valcourt"]]
    assert plans["turns"] == [[0.0, 1.5, "personne 1"]]  # the map that was given is untouched


def test_the_lines_of_these_talks_follow_each_other():
    talk = interview()
    assert all(a[2] < b[1] for a, b in pairwise(talk.lines))
