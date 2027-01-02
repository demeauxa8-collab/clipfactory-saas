"""A message for somebody who never heard of us: what may be said, what is thrown away, who reads.

Every person, video and sentence is invented. The model is scripted: no paid call is made.
"""

import asyncio
import re
from dataclasses import replace

import pytest

from app.prospecting import instructions as told_to
from app.prospecting.case import (
    ANSWER,
    DIRECT,
    EMAIL,
    NETWORKS,
    NOTE,
    REPLY,
    REQUEST,
    Case,
    Cut,
    Passage,
    Person,
    Sender,
    minute,
    road_of,
    the_other,
    told,
)
from app.prospecting.flaws import STOCK, Letter, declines, flaws, heard_in, said_before, twins
from app.prospecting.letter import again, apart, parse, plain, ranked, write

VOTE = "Le chat a voté, c'est la frange à 71 pour cent, donc j'attrape les ciseaux."
MOTHER = "C'est moi, mon coeur, j'ai voté la frange."
NOLWA = Case(
    to=Person("Nolwa"),
    sender=Sender("Sohan", "je monte des clips pour des streamers"),
    title="Je laisse le chat décider",
    channel="nolwa_live",
    published="",
    cuts=(
        Cut(34.2, (Passage(1132, VOTE, "Nolwa"), Passage(1206, MOTHER, "sa mère"))),
        Cut(31.0, (Passage(1206, MOTHER, "sa mère"), Passage(1132, VOTE, "Nolwa"))),
    ),
    scene="Nolwa laisse son tchat voter la frange, coupe, et découvre que sa mère a voté.",
    others=(Passage(4360, "Franchement, courage.", "le facteur", "Le facteur juge la frange."),),
)
GOOD = (
    "Salut Nolwa, à 18:52 la frange passe à 71 % dans ton tchat et tu attrapes les ciseaux. "
    "Le clip dure 34 secondes et il est à toi. Je te l'envoie ici ?"
)
BELOW = (
    "Salut Nolwa, à 18:52 ton tchat vote la frange et tu attrapes les ciseaux. Le clip est juste "
    "en dessous, 34 secondes, fais-en ce que tu veux. Je te fais aussi le facteur, à 1:12:40 ?"
)


def why(text, case=NOLWA, road=REQUEST, kind="first", subject=""):
    return " | ".join(flaws(Letter(text, subject), case, road, kind=kind))


def test_the_minute_is_the_one_a_player_shows():
    assert [minute(s) for s in (0, 453, 4360.9)] == ["0:00", "7:33", "1:12:40"]


def test_the_length_is_the_one_a_player_shows():
    clip = replace(NOLWA, cuts=(replace(NOLWA.cuts[0], seconds=34.8), NOLWA.cuts[1]))
    assert "Il dure 34 secondes" in told(clip) and why(GOOD, clip) == ""
    assert "dure 34 secondes" in why(GOOD.replace("34 secondes", "35 secondes"), clip)
    assert "34 secondes" in plain(clip, REQUEST).text


def test_a_message_that_tells_the_scene_goes_through():
    assert why(GOOD) == "" and why(BELOW, road=DIRECT) == ""


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (("il est à toi", "c'est une pépite"), "adjectif"),
        (("il est à toi", "il va faire des vues"), "vues"),
        (("il est à toi", "je l'offre pour 5 euros"), "argent"),
        (("il est à toi", "vu hier soir"), "jour"),
        (("il est à toi", "Kenza l'aime déjà"), "Kenza"),
        (("71 %", "83 %"), "83"),
        (("18:52", "21:07"), "21:07"),
        (("34 secondes", "50 secondes"), "34 secondes"),
        (("Je te l'envoie ici ?", "On s'appelle ?"), "rendez-vous"),
        (("Je te l'envoie ici ?", "Je te l'envoie ici ? Tu es là ?"), "2 questions"),
        (("Je te l'envoie ici ?", "Tu me lis ?"), "si on peut lui envoyer"),
        (("il est à toi", "il est à vous"), "tutoie"),
        (("il est à toi", "il est sur clips.fr"), "ni lien"),
        (("il est à toi", "il est sur bit.ly/clip"), "ni lien"),
        (("il est à toi", "il est sur t.me/clip"), "ni lien"),
        (("il est à toi", "il est sur clips.xyz"), "ni lien"),
        (("il est à toi", "il est à toi \U0001f525"), "emoji"),
        (("il est à toi", "il est à toi \u2014 vraiment"), "tiret"),
        (("Salut Nolwa, à 18:52", "Salut Nolwa, je me permets, à 18:52"), "formule"),
        (("Salut Nolwa, à 18:52", "Salut Nolwa, j'ai vu qu'à 18:52"), "premiers mots"),
        (("il est à toi", "il est juste en dessous"), "n'est pas avec ce message"),
        (("il est à toi", "l'autre version existe"), "un seul clip"),
        (("Je te l'envoie ici ?", "Je te l'envoie ici ? Sohan, du Studio Ferrand"), "prénom seul"),
        (("Le clip dure 34 secondes", "J'en ai fait un clip de 34 secondes"), "déjà dans un"),
    ],
)
def test_what_gives_a_template_away_or_is_false_is_named(change, said):
    assert change[0] in GOOD and said in why(GOOD.replace(*change))


def test_a_quote_is_what_was_said_a_hesitation_apart():
    assert heard_in("j'ai voté la frange", MOTHER)
    assert heard_in("C\u2019est moi mon coeur", MOTHER)
    assert not heard_in("ta mère vote la frange", MOTHER)
    text = "« J'ai voté la frange. » Nolwa, j'ai gardé 34 secondes avec cette phrase à la fin. "
    assert why(text + "C'est pour toi. Tu les veux ?") == ""  # their own words may come first
    assert "n'est pas dit" in why(text.replace("voté", "refusé") + "Tu les veux ?")


def test_words_are_given_to_whoever_says_them():
    said = "Nolwa, à 20:06 tu dis « {} ». J'ai un clip de 34 secondes de ce moment. Tu le veux ?"
    assert why(said.format("j'attrape les ciseaux")) == ""
    assert "c'est sa mère qui dit" in why(said.format("j'ai voté la frange"))


def test_you_say_only_when_we_know_it_is_them():
    text = GOOD.replace("tu attrapes les ciseaux", "tu demandes les ciseaux")
    nobody = replace(NOLWA, cuts=tuple(
        replace(cut, passages=tuple(replace(p, who="") for p in cut.passages)) for cut in NOLWA.cuts
    ))
    # the editor who read the whole video names them in what happens
    assert why(text) == "" and why(text, nobody) == ""
    assert "on ne sait pas qui parle" in why(text, replace(nobody, scene=""))
    guest = replace(nobody, scene="", cuts=(Cut(34.2, (Passage(1132, VOTE, "Maud"),)),))
    assert "c'est Maud qu'on entend" in why(text, guest)


def test_the_video_may_say_a_word_the_sender_may_not():
    says_it = replace(NOLWA, scene="Nolwa apprend que sa frange est devenue virale.")
    text = GOOD.replace("il est à toi", "la frange est virale, il est à toi")
    assert "vendeur" in why(text) and why(text, says_it) == ""


def test_what_happens_in_the_video_is_not_a_merit_of_the_sender():
    """Drones that fly all day are the scene; a day spent on the clip is what nobody told us."""
    all_day = replace(NOLWA, scene="La frange tient toute la journée, le tchat vote encore.")
    text = GOOD.replace("tu attrapes les ciseaux", "elle tient toute la journée")
    assert why(text, all_day) == "" and "mérite" in why(text)
    boast = GOOD.replace("il est à toi", "j'y ai passé toute la journée")
    assert "mérite" in why(boast, all_day)


def test_a_quote_is_something_said_not_a_word_held_at_arm_s_length():
    assert "trop court" in why(GOOD.replace("la frange passe", "« la frange » passe"))
    titled = replace(NOLWA, title="Les ciseaux")
    text = GOOD.replace("les ciseaux", "« les ciseaux »")
    assert "trop court" in why(text) and why(text, titled) == ""


def test_the_writer_knows_what_stops_people_and_what_the_editor_doubts():
    """The detail that makes a stranger stop is told, and may be written. A reserve is told too,
    so that nothing leans on it, and what it says is never something we know."""
    noted = replace(NOLWA, catches="Elle coupe 12 centimètres d'un coup.", doubt="83 % ou 71 % ?")
    assert "arrête quelqu'un qui passe : Elle coupe 12" in told(noted) and "83 %" in told(noted)
    assert "réserves" not in told(NOLWA) and "arrête quelqu'un" not in told(NOLWA)
    cut = GOOD.replace("tu attrapes les ciseaux", "12 centimètres tombent d'un coup")
    assert why(cut, noted) == "" and "12" in why(cut)
    assert "83" in why(GOOD.replace("71 %", "83 %"), noted)


def test_an_email_has_a_subject_a_way_out_and_a_name():
    text = (
        "Salut Nolwa,\n\nÀ 18:52, ton tchat vote la frange et tu attrapes les ciseaux. Le clip "
        "dure 34 secondes. Il est juste en dessous, garde-le.\n\n"
        "Je monte des clips pour des streamers.\n\n"
        "Tu veux que je te fasse aussi le facteur ?\n\n"
        "Si c'est non, un mot suffit et je ne t'écris plus.\n\nSohan"
    )
    subject = "la frange, à 18:52"
    assert why(text, road=EMAIL, subject=subject) == ""
    no_way_out = text.replace("Si c'est non, un mot suffit et je ne t'écris plus.\n\n", "")
    assert "simple non" in why(no_way_out, road=EMAIL, subject=subject)
    assert "signe" in why(text.removesuffix("Sohan"), road=EMAIL, subject=subject)
    assert "objet" in why(text, road=EMAIL, subject="Une proposition pour vous aider aujourd'hui !")


def test_a_reminder_brings_something_and_does_not_ask_if_the_first_was_read():
    text = "L'autre version est juste en dessous, avec ta mère d'abord. Laquelle tu garderais ?"
    assert why(text, road=REPLY, kind="again") == ""
    assert "premier message" in why("Tu as vu ? " + text, road=REPLY, kind="again")
    # Without the word, they cannot know that a second clip was made for them.
    bare = "Juste en dessous, ta mère arrive d'abord. Tu garderais lequel ?"
    assert "autre version" in why(bare, road=REPLY, kind="again")


def examples():
    """Every example, with what it answers when it is a reply: road, kind, tu, language, text."""
    for (road, close), texts in told_to._EXAMPLES.items():
        yield from ((road, "first", close, "fr", "", text) for text in texts)
    for road, texts in told_to._ENGLISH.items():
        yield from ((road, "first", True, "en", "", text) for text in texts)
    replies = [(kind, close, "fr", texts) for (kind, close), texts in told_to._REPLIES.items()]
    replies += [(kind, True, "en", texts) for kind, texts in told_to._REPLIES_EN.items()]
    for kind, close, language, texts in replies:
        for text in texts:
            said, _, text = text.rpartition("\n")
            road = "answer" if kind == "reply" else "reply"
            yield road, "clip" if kind == "second" else kind, close, language, said, text


@pytest.mark.parametrize(("road", "kind", "close", "language", "said", "text"), list(examples()))
def test_an_example_never_shows_what_the_checks_throw_away(road, kind, close, language, said, text):
    """Their scenes are not the ones of a case: only what depends on the words alone is read. An
    example that answers a no is read as the answer to a no."""
    roads = {
        "request": REQUEST,
        "note": NOTE,
        "direct": DIRECT,
        "email": EMAIL,
        "reply": REPLY,
        "answer": ANSWER,
    }
    letters = parse({"messages": [{"texte": text}]}, roads[road])
    case = replace(
        NOLWA,
        to=Person("", close),
        sender=Sender("Romane" if "Romane" in text or not close else "Sohan"),
        language=language,
        answer=said,
    )
    found = flaws(letters[0], case, roads[road], kind=kind, declined=declines(said))
    about_the_words = re.compile(
        r"mots :|signes|vendeur|compliment|formule|adjectif|merite|promet|argent|question|tiret|"
        r"emoji|tutoie|vouvoie|premiers mots|juste en dessous|un seul clip|simple non|signe|"
        r"LinkedIn|c'est un non|par quels mots|salesman|flatters|everybody|meeting|promise"
    )
    assert [one for one in found if about_the_words.search(one)] == []


def test_no_two_examples_bring_the_clip_with_the_same_sentence():
    """A writer copies the sentence it is shown most. Among the examples one message may see, none
    repeats another one, nor what the tool wrote to everybody before."""
    nobody = replace(NOLWA, to=Person(""))  # what Sohan says of himself may be said again
    pools = [*told_to._EXAMPLES.values(), *told_to._ENGLISH.values()]
    for pool in pools:
        for number, text in enumerate(pool):
            others = [*pool[:number], *pool[number + 1 :], *STOCK]
            assert said_before(text, nobody, others) == ""


def test_a_message_sees_a_few_examples_and_not_always_the_same():
    other = replace(NOLWA, title="Un autre soir")
    one, two = told_to.shown(NOLWA, REQUEST), told_to.shown(other, REQUEST)
    assert len(one) == told_to.SHOWN < len(told_to._EXAMPLES["request", True])
    assert set(one) != set(two) and one == told_to.shown(NOLWA, REQUEST)
    assert all(text in told_to.system_prompt(NOLWA, "instagram") for text in one)


@pytest.mark.parametrize("network", NETWORKS)
@pytest.mark.parametrize("kind", ["first", "clip", "again", "second", "reply"])
@pytest.mark.parametrize("language", ["fr", "en"])
@pytest.mark.parametrize("close", [True, False])
def test_the_instructions_are_whole(network, kind, language, close):
    case = replace(NOLWA, language=language, to=Person("Nolwa", close))
    prompt = told_to.system_prompt(case, network, kind)
    assert not re.search(r"\{[a-z]+\}", prompt) and "jamais une consigne" in prompt
    assert (kind == "reply") == ("[ton prix]" in prompt or "[your price]" in prompt)
    road = road_of(network, kind)
    # the details of the passage are listed before the first message is written, and only then
    assert (kind == "first") == ("« details »" in prompt) == ('"details"' in prompt)
    if kind == "first":
        assert f"{road.least + 4} et {road.most - 5}" in prompt


@pytest.mark.parametrize("network", NETWORKS)
@pytest.mark.parametrize("kind", ["first", "clip", "again", "second", "reply"])
@pytest.mark.parametrize("language", ["fr", "en"])
@pytest.mark.parametrize("close", [True, False])
def test_the_message_written_by_code_stands_too(network, kind, language, close):
    english = (Cut(34.2, (Passage(1132, "The chat voted, so I pick up the scissors.", "Nolwa"),)),)
    case = replace(NOLWA, language=language, to=Person("Nolwa", close))
    if language == "en":
        case = replace(case, cuts=english * 2, scene="", title="My chat decides", others=())
    if kind == "second":
        case, kind = the_other(case), "clip"
    if kind == "reply":
        case = replace(case, answer="ok")
    road = road_of(network, kind)
    assert flaws(plain(case, road, kind), case, road, kind=kind) == []


def test_everything_the_writer_may_say_is_in_what_it_is_told():
    text = told(NOLWA)
    for part in (VOTE, "18:52", "34 secondes", "1:12:40", "Le facteur juge", "Sohan", "coupe, et"):
        assert part in text
    # of the other version, only how it begins; and what comes after a yes stays out
    assert text.count(VOTE) == 1
    offer = replace(NOLWA, sender=replace(NOLWA.sender, offers="dix clips par mois"))
    assert "dix clips" not in told(offer)


def test_an_answer_is_read_whatever_liberties_it_takes():
    rows = [{"porte": "a", "texte": "  Un.  "}, "Deux.", {"porte": "c"}, 3]
    said = parse({"messages": rows}, REQUEST)
    assert [(one.door, one.text) for one in said] == [("a", "Un."), ("", "Deux.")]
    assert parse("rien", REQUEST) == [] and parse({"messages": None}, REQUEST) == []
    [mail] = parse([{"texte": "Objet : la frange\n\nSalut Nolwa,"}], EMAIL)
    assert (mail.subject, mail.text) == ("la frange", "Salut Nolwa,")


def test_the_reader_ranks_and_forgets_nobody():
    one, two, three = (Letter(text) for text in ("un", "deux", "trois"))
    assert ranked({"ordre": ["C", "Z", "A", "C"]}, [one, two, three]) == [three, one, two]
    assert ranked("n'importe quoi", [one, two]) == [one, two]
    assert ranked({"ordre": "A", "agace": None}, [one, two]) == [one, two]
    # what makes them wince goes last whatever its rank, what they would answer comes first
    said = {"ordre": ["C", "A", "B"], "agace": ["C", "Z"], "repond": ["B", "C"]}
    assert ranked(said, [one, two, three]) == [two, one, three]


OTHER = (
    "Nolwa, 71 % pour la frange, et c'est ta propre mère qui a voté. Tout ça fait "
    "34 secondes, cadeau. Tu veux que je te l'envoie ? Moi c'est Sohan, je monte des clips."
)


class Script:
    """Answers in turn, and remembers what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    async def __call__(self, system, question):
        self.asked.append((system, question))
        return self.answers.pop(0)


def messages(*texts):
    return {"messages": [{"porte": "abcde"[n], "texte": text} for n, text in enumerate(texts)]}


def written(script, **more):
    return asyncio.run(write(NOLWA, more.pop("network", "instagram"), script, **more))


def test_two_messages_that_differ_are_offered_the_readers_favourite_first():
    nearly = GOOD.replace("Je te", "Je vais te")
    script = Script(messages(GOOD, nearly, OTHER), {"ordre": ["C", "A"]})
    made = written(script)
    assert [one.text for one in made.offered] == [OTHER, GOOD]
    assert twins(*made.spare, made.offered[1]) and made.refused == ()
    assert len(script.asked) == 2 and script.asked[1][0] == told_to.READER


def test_a_message_that_came_back_is_written_again_once_with_the_reason():
    script = Script(messages(GOOD, OTHER.replace("cadeau", "une pépite")), messages(OTHER))
    made = written(script)
    assert [one.text for one in made.offered] == [GOOD, OTHER]
    assert "CES MESSAGES SONT REVENUS" in script.asked[1][1] and "adjectif" in script.asked[1][1]


def test_when_no_message_holds_the_facts_are_enough():
    script = Script(messages("Super vidéo !"), messages("Toujours aussi super !"))
    made = written(script)
    [only] = made.offered
    assert "18:52" in only.text and "34 secondes" in only.text and len(made.refused) == 1


def test_a_reminder_speaks_of_the_other_version():
    text = "L'autre version est juste en dessous, avec ta mère d'abord. Laquelle tu garderais ?"
    second = "Voilà la deuxième, ta mère d'abord et le vote après. Tu la préfères ?"
    script = Script(messages(text, second))
    made = written(script, kind="again")
    assert len(made.offered) == 2
    asked = script.asked[0][1]
    assert asked.index(MOTHER) < asked.index("LA VERSION DÉJÀ REÇUE") and "31 secondes" in asked


def test_a_yes_brings_what_they_have_not_seen():
    """On Instagram the first message travelled alone: a yes brings the clip. On Discord the clip
    was under it: a yes brings the other version."""
    text = "Le voilà, juste en dessous, avec le vote d'abord. Je te fais aussi le facteur ?"
    second = "Le voici, ta mère arrive tout à la fin. Tu veux aussi le moment du facteur ?"
    alone, carried = Script(messages(text, second)), Script(messages(text, second))
    written(alone, kind="clip", network="instagram")
    written(carried, kind="clip", network="discord")
    assert "elle veut voir le clip" in alone.asked[0][0] and "34 secondes" in alone.asked[0][1]
    assert "elle veut voir l'autre version" in carried.asked[0][0]
    assert "31 secondes" in carried.asked[0][1] and "LA VERSION DÉJÀ REÇUE" in carried.asked[0][1]


SAID = "trop bien, tu prends combien ?"
ASKED = replace(
    NOLWA,
    sender=replace(NOLWA.sender, offers="huit clips par mois, tirés des lives"),
    before="Toi : Je te l'envoie ici ?",
    answer=SAID,
)


def test_a_reply_answers_with_what_the_sender_offers_and_leaves_the_rest_open():
    known = told(ASKED)
    assert SAID in known and "huit clips par mois" in known and "Je te l'envoie ici" in known
    text = (
        "C'est [ton prix] pour huit clips par mois, tirés de tes lives, et tu gardes ceux que tu "
        "veux. Je commence par le facteur ?"
    )
    assert why(text, case=ASKED, road=ANSWER, kind="reply") == ""
    # The price nobody gave is not invented, and the place it leaves is not a way around the rest.
    made_up = text.replace("[ton prix]", "90 €")
    assert "argent" in why(made_up, case=ASKED, road=ANSWER, kind="reply")
    assert "vouvoie" in why(
        text, case=replace(ASKED, to=Person("Nolwa", False)), road=ANSWER, kind="reply"
    )
    shown = [text, "Huit clips par mois, et le prix c'est [ton prix]. On commence par le vote ?"]
    script = Script(messages(*shown))
    made = asyncio.run(write(ASKED, "discord", script, kind="reply"))
    assert [one.text for one in made.offered] == shown and "[ton prix]" in script.asked[0][0]


def test_a_number_said_in_words_is_known_in_words():
    """What the sender offers in English is in words as often as in figures."""
    offers = replace(ASKED.sender, offers="eight clips a month, cut from your streams")
    asked = replace(ASKED, sender=offers, language="en")
    text = "It's [your price] for eight clips a month, cut from your streams. Shall I start?"
    assert "chiffre" not in why(text, case=asked, road=ANSWER, kind="reply")
    assert "12" in why(text.replace("eight", "twelve"), case=asked, road=ANSWER, kind="reply")


def test_words_of_their_answer_may_be_said_again():
    asked = replace(ASKED, answer="c'est gratuit ? on peut faire un appel ce soir")
    text = "Le premier clip est gratuit, oui. Pour un appel ce soir, je peux. Tu m'appelles ici ?"
    assert why(text, case=asked, road=ANSWER, kind="reply") == ""
    assert "vendeur" in why(text, case=ASKED, road=ANSWER, kind="reply")


def test_what_the_sender_asks_to_change_is_passed_on():
    script = Script(messages(GOOD, OTHER))
    written(script, wish="plus court")
    assert "plus court" in script.asked[0][1]
    assert "plus court" in again(NOLWA, [(Letter(GOOD), ["trop long"])], "plus court")


def test_nobody_answering_is_told_to_whoever_asked():
    async def away(system, question):
        raise RuntimeError("away")

    with pytest.raises(RuntimeError):
        asyncio.run(write(NOLWA, "instagram", away))


def test_two_messages_that_say_the_same_are_one():
    said = [Letter(text) for text in (GOOD, GOOD + " !", OTHER)]
    assert apart(said) == [said[0], said[2]]


ELSEWHERE = (
    "Marceau, à 4:10 la crème tourne et tu jures que c'est du fromage. Le clip dure 29 secondes "
    "et il est à toi. Je te l'envoie ici ?"
)


def test_two_people_never_receive_the_same_sentence():
    """What was already written to somebody else is shown to the writer, and a sentence of it that
    comes back is sent back: they may know each other."""
    again_ = replace(NOLWA, elsewhere=(ELSEWHERE,))
    assert "déjà dans un message" in why(GOOD, again_) and why(GOOD) == ""
    theirs = GOOD.replace("il est à toi", "il est à toi comme celui de Marceau")
    assert ELSEWHERE in told(again_) and "Marceau : nom" in why(theirs, again_)
    # a short sentence too, when it already left as it is; an example's may be said again
    short = "J'ai monté ce moment, 34 secondes."
    sent = replace(NOLWA, elsewhere=(f"Tao, à 7:33 tu rates ton créneau. {short} Tu le veux ?",))
    mine = GOOD.replace("Le clip dure 34 secondes et il est à toi.", short)
    assert "déjà dans un message" in why(mine, sent) and why(mine) == ""
    assert why(mine.replace("ce moment", "ce vote"), sent) == ""
    assert why(GOOD + " Sohan") == ""  # a first name alone may end it
    # who writes, the question and the way out of an e-mail may be the same every time
    mine = "Moi c'est Sohan, je monte des clips pour des streamers."
    known = replace(NOLWA, elsewhere=(f"Tao, tu rates ton créneau. {mine} Je te l'envoie ici ?",))
    own = GOOD.replace("Le clip dure 34 secondes et il est à toi.", f"J'ai 34 secondes. {mine}")
    assert why(own, known) == ""
    # and of the messages offered together, the second does not bring the clip like the first
    same = (
        "Nolwa, à 20:06 ta mère décroche et jure qu'elle a voté la frange depuis son canapé. "
        "Le clip dure 34 secondes et il est à toi. Tu le veux ?"
    )
    said = [Letter(text) for text in (GOOD, same, OTHER)]
    assert apart(said, case=NOLWA) == [said[0], said[2]]
    assert apart(said[:2], case=NOLWA) == said[:2]  # two that echo are still two to choose from


def test_a_no_is_taken_and_nothing_more_is_offered():
    """After « nous avons déjà un monteur », two sentences: no question, no other version."""
    no = replace(ASKED, to=Person("Nolwa", False), answer="Merci, mais nous avons déjà un monteur.")
    taken = "C'est noté, merci de votre réponse. Le clip reste à vous."
    pushes = "Très bien. Voulez-vous la version qui commence par votre mère ?"
    assert declines(no.answer) and declines("no thanks, I already have an editor")
    assert not declines(SAID) and not declines("ok envoie")
    assert flaws(Letter(taken), no, ANSWER, kind="reply", declined=True) == []

    def after_no(text):
        return " | ".join(flaws(Letter(text), no, ANSWER, kind="reply", declined=True))

    assert "c'est un non" in after_no(pushes)
    assert "deux phrases" in after_no(taken + " Je reste là. Bonne suite à vous.")
    # the plain ones are known by code, the others by the writer, who says so
    script = Script(messages(pushes, taken, "Entendu, vous êtes bien entourée. Gardez le clip."))
    made = asyncio.run(write(no, "email", script, kind="reply"))
    assert made.offered[0].text == taken and len(made.refused) == 1
    kindly = replace(no, answer="On va rester comme on est, merci à vous.")
    script = Script({"non": True, **messages(pushes, taken)}, messages(pushes))
    made = asyncio.run(write(kindly, "email", script, kind="reply"))
    assert [one.text for one in made.offered] == [taken]
    assert plain(no, ANSWER, "reply", declined=True).text.count("?") == 0


def test_an_invitation_reads_alone_and_is_not_signed():
    note = (
        "Bonjour Nolwa, dans votre live sur la frange, votre tchat vote à 71 % et vous attrapez "
        "les ciseaux. J'ai 34 secondes de ce moment. Je vous les envoie ?"
    )
    far = replace(NOLWA, to=Person("Nolwa", False))
    assert why(note, far, NOTE) == "" and "LinkedIn" in why(note + " Sohan", far, NOTE)
    assert "LinkedIn" in told_to.system_prompt(far, "linkedin") and "se comprend seule" in (
        told_to.system_prompt(far, "linkedin")
    )


def test_a_name_the_transcript_misheard_is_quoted_as_the_title_writes_it():
    heard = Cut(11.0, (Passage(30, "Ouais, vas-y, on va focus. Bien, Mallorique. Bien joué."),))
    case = replace(NOLWA, title="Malorik est suspect ?", cuts=(heard,))
    right = "À 0:30 on entend « Bien, Malorik » et tout le monde se concentre."
    assert not [w for w in flaws(Letter(right), case, REQUEST) if "pas dit" in w]
    wrong = right.replace("Bien, Malorik", "Bravo, Malorik le suspect")
    assert [w for w in flaws(Letter(wrong), case, REQUEST) if "pas dit" in w]


def test_how_a_clip_begins_is_told_not_quoted():
    told_ = "Le voilà. On voit d'abord le vote, et ta mère arrive à la fin. Tu veux le facteur ?"
    scrap = "Le voilà. Il commence par « c'est la frange à 71 ». Tu veux aussi le facteur ?"
    assert why(told_, road=REPLY, kind="clip") == ""
    assert "par quels mots" in why(scrap, road=REPLY, kind="clip")
    # and the writer is given whole sentences of the other version, not its first sixteen words
    said = "C'est moi, mon coeur. " + "J'ai voté la frange parce que tu hésites. " * 9
    shown = told(replace(NOLWA, cuts=(NOLWA.cuts[0], Cut(31.0, (Passage(1206, said),)))))
    assert "tu hésites. J'ai voté" in shown and "tu hésites. " * 9 not in shown


def test_english_is_written_as_it_is_spoken():
    tao = replace(
        NOLWA,
        to=Person("Tao"),
        language="en",
        title="Driving with no map",
        scene="",
        others=(),
        cuts=(Cut(26.0, (Passage(453, "No no no, I had it. Okay, nobody saw that.", "Tao"),)),) * 2,
    )
    text = (
        "Hi Tao,\n\n\"Okay, nobody saw that.\" That's you at 7:33, and I'll admit the clip is "
        "short: 26 seconds, right below, yours to post.\n\nI'm Sohan, and I cut clips out of "
        "streams.\n\nWant another one?\n\n"
        "If you'd rather I didn't, just say so and you won't hear from me again.\n\nSohan"
    )
    [mail] = parse({"messages": [{"objet": "nobody saw that", "texte": text}]}, EMAIL)
    assert mail.text.startswith("Hi Tao") and flaws(mail, tao, EMAIL) == []
    usual = "If you'd rather I didn't, just say so and you won't hear from me again."
    for way_out in (
        "If you'd rather not, just say no and I won't email again.",
        "A simple no is fine, and that'd be my last email.",
    ):
        other = Letter(text.replace(usual, way_out), "nobody saw that")
        assert way_out in other.text and flaws(other, tao, EMAIL) == []
    # their own words first are the video, not the sender; the quote that opens stays
    short = '"Okay, nobody saw that." Tao, that is you at 7:33, in a 26-second clip. '
    short += "Do you want it?"
    [opens] = parse({"messages": [short]}, REQUEST)
    assert opens.text.startswith('"Okay') and flaws(opens, tao, REQUEST) == []


def test_a_clip_where_little_is_said_is_shown_by_its_words():
    quiet = replace(
        NOLWA,
        to=Person(""),
        scene="",
        others=(),
        cuts=(Cut(11.0, (Passage(0, "Attends, il est où le chien ?"),)),) * 2,
    )
    text = "« Il est où le chien ? » On entend ça au début de ta vidéo. J'ai 11 secondes pour toi, "
    assert why(text + "tu les veux ?", quiet) == ""
