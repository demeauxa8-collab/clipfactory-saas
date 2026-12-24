"""Which face carries which name (pipeline/shot_names.py and shot_calls.py).

Every talk here is made up, and so is everybody in it. Most of these tests ask for nothing: a
name under the wrong face is worse than no name at all, so what must fail is a wrong link.
"""

from itertools import pairwise
from types import SimpleNamespace

import pytest

from app.pipeline.shot_calls import Name, calls, find_name, sentences_of, sounds
from app.pipeline.shot_names import SURE, call_by_name, name_them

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


def test_a_name_heard_with_another_spelling_is_the_same_name():
    talk = interview((TWO, "Merci Matilde."), (ONE, "Merci à toi."))
    guest = SimpleNamespace(name="Mathilde Hazebrouck", role="guest")
    assert talk.names(HOST, guest)[ONE] == "Mathilde Hazebrouck"
    assert sounds("mathilde") == sounds("matilde") and sounds("julie") != sounds("julien")


def test_a_banner_names_the_one_who_is_alone_under_it():
    banner = (ONE, "IDRISS VALCOURT Créateur de lampes", 8.0, 12.0)
    assert interview(texts=[banner]).names("Idriss Valcourt", "Maud Verlinden") == {
        ONE: "Idriss Valcourt", TWO: ""}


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
    for talk in (Talk(*lines), Talk(*lines, texts=[(TWO, "ATELIER", 3.0, 4.0)])):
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
])
def test_a_name_is_only_a_proof_when_its_owner_is_there(text, kinds):
    words = [{"word": word, "start": k * 0.3, "end": k * 0.3 + 0.2}
             for k, word in enumerate(text.split())]
    sentences = sentences_of(words)
    found = [call for before, sentence, after in zip(
        ((), *sentences), sentences, (*sentences[1:], ()), strict=False)
        for call in calls(sentence, Name.of("Nora Quillivic"), before=before, after=after)]
    assert [call.kind for call in found] == kinds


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
