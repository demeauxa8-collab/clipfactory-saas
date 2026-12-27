"""The text at the top of a clip: one plain sentence, true, that keeps the answer. No model call."""

import json

import pytest

from app.pipeline.v4 import headline as h

HEARD = (
    "On a perdu dix mille euros. | On a ouvert la boutique seuls. Personne ne croyait à notre "
    "idée. (0,4 s de silence) | Et puis un client est revenu. Il a commandé deux cents boîtes."
)
ABOUT = "Odile et Bastien, marchands de boîtes à Nantes, invités d'une émission"
CLIP = h.Clip("a", HEARD, "Il a commandé deux cents boîtes.", ABOUT)
OTHER = h.Clip("b", "Le mois suivant tout a changé. Aujourd'hui on emploie vingt personnes ici.")


def why(text, clip=CLIP, language="fr"):
    return h.tells(
        text, heard=clip.heard, language=language, answer=clip.answer, about=clip.about
    )


def answer(*texts, clip="a"):
    return {"clips": [{"id": clip, "concret": [], "textes": [{"texte": t} for t in texts]}]}


# --- what passes, what does not -------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Odile ouvre une boutique que personne ne voulait",
        "10.000€ partis dans une boutique",
        "« Personne ne croyait à notre idée »",
        "« On a ouvert la boutique seuls » Bastien",
        "Bastien et Odile à 10.000 balles du mur 😱",
        "Comment on perd 10.000€ dans une boutique à Nantes ?",
    ],
)
def test_one_plain_sentence_about_what_happens_passes(text):
    assert why(text) == []


@pytest.mark.parametrize(
    "text, reason",
    [
        ("Ils ouvrent une boutique, un détail change la suite", "sans le dire"),
        ("Odile ouvre une boutique et elle perd tout", "se répondent"),
        ("Odile ouvre une boutique, son mari rigole", "se répondent"),
        ("Une boutique, pas un musée", "comme une publicité"),
        ("Bastien pleure et là Odile ouvre la porte", "tournure de récit"),
        ("Regarde la boutique jusqu'à la fin", "usé"),
        ("La force du couple dans une boutique", "un thème ou une leçon"),
        ("Le destin glaçant de deux marchands", "un mot de journal"),
        ("Odile — la boutique qui coule", "un tiret long"),
        ("Boutique", "trop court"),
        (" ".join(["boutique"] * 15), "trop long"),
    ],
)
def test_a_turn_of_phrase_of_the_machine_is_refused_with_its_reason(text, reason):
    assert any(reason in told for told in why(text))


def test_the_example_the_editor_used_to_be_given_is_what_is_refused_now():
    old = "il a démissionné devant tout le monde\nson patron a rigolé 🤣"
    assert any("se répondent" in told for told in why(h.clean(old)))


def test_a_break_between_two_sentences_does_not_hide_them():
    assert any("se répondent" in t for t in why(h.clean("Odile ferme la boutique\nil rigole")))


def test_what_somebody_really_said_may_be_two_sentences():
    clip = h.Clip("c", "Il pleut. Vas-y, on ferme, et on verra demain.")
    assert why("« Vas-y, on ferme, et on verra demain »", clip) == []
    assert why("Vas-y, on ferme, et on verra demain", clip) != []


def test_the_first_sentence_heard_is_not_written_too():
    assert why("On a perdu 10.000 euros") == ["il répète la première phrase qu'on entend"]
    assert why("La boutique a perdu 10.000€ avec Odile") == []


def test_the_answer_stays_in_the_clip():
    (told,) = why("Le client aux boîtes de Nantes a commandé")
    assert "il donne la réponse" in told and "commandé" in told
    assert "200" in why("Un client en prend 200 chez Odile")[0]
    # a word the clip says before its answer is no secret
    assert why("Un client revient dans la boutique d'Odile") == []


def test_a_figure_or_a_name_from_nowhere_is_refused():
    assert why("Odile a perdu 80.000€ avec sa boutique") == [
        "le nombre 80 000 n'est ni dans le clip ni dans ce qu'on sait de lui"
    ]
    (told,) = why("La boutique de Marceau perd de l'argent")
    assert "Marceau" in told
    assert why("La boutique d'Odile perd de l'argent") == []


def test_a_name_the_transcript_misspelt_is_still_the_name():
    clip = h.Clip("c", "Il pleuvait. On jouait au scrable chez un notaire parisien.")
    assert why("Un notaire triche au Scrabble à Paris", clip) == []


def test_a_quote_is_word_for_word():
    assert why("« Personne n'a voulu nous aider » Odile") == [
        "la phrase entre guillemets n'a pas été dite comme ça"
    ]


def test_a_language_nobody_counted_still_has_its_facts_checked():
    clip = h.Clip("c", "We lost ten thousand dollars. A client came back.", "", "Odile")
    assert why("Odile lost it all, and he laughed", clip, "en") == []
    assert any("80 000" in t for t in why("Odile lost $80.000 on boxes", clip, "en"))


@pytest.mark.parametrize(
    "text, found",
    [
        ("10.000€", 10_000),
        ("12M€", 12_000_000),
        ("42 millions d'euros", 42_000_000),
        ("1,5 milliard", 1_500_000_000),
        ("dix mille euros", 10_000),
        ("deux cents boîtes", 200),
        ("quatre-vingt-dix ans", 90),
        ("trente et un jours", 31),
        ("500 000 francs", 500_000),
        ("2 millions et demi", 2_500_000),
        ("quand j'aurai mon milliard", 1_000_000_000),
        ("200k", 200_000),
    ],
)
def test_a_number_is_the_same_in_letters_and_in_digits(text, found):
    assert found in h.numbers_in(text)


# --- the text itself --------------------------------------------------------------


def test_a_text_is_cleaned_the_way_a_thumb_writes():
    assert h.clean(" odile perd  sa boutique. ") == "Odile perd sa boutique"
    assert h.clean("odile perd sa boutique 😶") == "Odile perd sa boutique"
    assert h.clean("Odile perd sa boutique😱") == "Odile perd sa boutique😱"
    assert h.clean("Odile perd sa boutique 😱😱😱") == "Odile perd sa boutique 😱😱"
    assert h.clean("« on a ouvert seuls »") == "« On a ouvert seuls »"
    assert h.clean("Il pensait vendre...") == "Il pensait vendre..."
    assert h.clean(None) == ""


def test_a_second_line_is_the_rest_of_the_first():
    assert h.lines("Odile ouvre une boutique que personne ne voulait") == (
        "Odile ouvre une boutique\nque personne ne voulait"
    )
    assert h.lines("Le marchand de boîtes") == "Le marchand de boîtes"
    assert h.lines("Odile perd 10.000€ 😱😱") == "Odile perd 10.000€ 😱😱"


def test_no_line_is_too_wide_and_a_number_keeps_what_it_counts():
    text = "Le marchand de Nantes qui a perdu plus de 42 millions en vendant des boîtes à chapeaux"
    cut = h.lines(text).split("\n")
    assert len(cut) <= h.MAX_LINES and all(len(line) <= h.LINE_CHARS for line in cut)
    assert " ".join(cut) == text
    assert any("42 millions" in line for line in cut)
    quoted = h.lines(f"« {text[:59]} » ?").split("\n")
    assert not any(line.startswith(("?", "»")) or line.endswith("«") for line in quoted)


# --- the writer ---------------------------------------------------------------------


def test_the_prompt_holds_the_same_numbers_as_the_code():
    prompt = h.system_prompt("fr")
    assert f"jamais plus de {h.MAX_WORDS}" in prompt
    assert f"Écris ensuite {h.WRITTEN} textes" in prompt
    assert f"et {h.PRONOUN_FIRST} au plus commencent" in prompt


def test_the_examples_of_the_prompt_would_pass():
    texts = h.TONE.split("\n")
    assert len(texts) == len(set(texts)) >= 30
    for text in texts:
        found = h.tells(h.clean(text), heard=f"Bonjour. {text}", language="fr")
        assert found == [], text


def test_the_request_carries_the_clips_the_answer_and_what_is_known():
    asked = json.loads(h.request([CLIP, OTHER], brief={"sujet": "commerce"}).split("\nReturn")[0])
    first, second = asked["clips"]
    assert first["on_entend"] == HEARD and first["reponse"] == CLIP.answer
    assert first["ce_qu_on_sait"] == ABOUT
    assert set(second) == {"id", "on_entend"}
    again = h.request([CLIP], brief={}, seen=["Un vrai texte"], refused={"a": ["x → trop long"]})
    assert "Un vrai texte" in again and "x → trop long" in again


def test_only_the_texts_that_hold_are_kept_and_the_others_say_why():
    payload = answer(
        "odile ouvre une boutique que personne ne voulait",
        "Odile ouvre une boutique que personne ne voulait.",  # the same one again
        "Ils ouvrent une boutique, le pire arrive",
        "10.000€ partis dans une boutique",
    )
    kept = h.parse(payload, [CLIP, OTHER])
    assert kept == {
        "a": [
            "Odile ouvre une boutique que personne ne voulait",
            "10.000€ partis dans une boutique",
        ],
        "b": [],
    }
    (refused,) = h.refusals(payload, [CLIP, OTHER])["a"]
    assert refused.startswith("Ils ouvrent une boutique, le pire arrive → ")


def test_he_may_not_open_every_text():
    texts = [f"Il {verb} une boutique à Nantes" for verb in ("ouvre", "ferme", "repeint", "vend")]
    assert len(h.parse(answer(*texts), [CLIP])["a"]) == h.PRONOUN_FIRST


@pytest.mark.parametrize("junk", [None, "texte", {"clips": "a"}, {"clips": [None, {"id": 3}]}])
def test_an_unreadable_answer_gives_no_text(junk):
    assert h.parse(junk, [CLIP]) == {"a": []}


# --- the reader ---------------------------------------------------------------------


def test_the_reader_is_not_told_the_answer_nor_the_order_of_the_writer():
    texts = {"a": [f"Texte {n}" for n in range(6)], "b": []}
    asked = json.loads(h.pick_request(texts, [CLIP, OTHER], seed=3).split("\nReturn")[0])
    (only,) = asked["clips"]  # a clip with no text has nothing to read
    assert "reponse" not in only
    assert sorted(only["textes"].values()) == texts["a"]
    assert list(only["textes"].values()) != texts["a"]
    assert h.pick_request(texts, [CLIP, OTHER], seed=3) == h.pick_request(
        texts, [CLIP, OTHER], seed=3
    )


def test_a_false_text_goes_and_one_that_smells_of_a_machine_comes_last():
    texts = {"a": ["un", "deux", "trois", "quatre"], "b": ["cinq", "six"]}
    letter = {text: name for name, text in h._shown("a", texts["a"], 3).items()}
    payload = {
        "clips": [
            {
                "id": "a",
                "faux": [letter["un"], "z"],
                "machine": [letter["deux"]],
                "ordre": [letter["un"], letter["deux"], letter["quatre"]],
            }
        ]
    }
    ranked, unread = h.pick_parse(payload, texts, seed=3)
    assert ranked == {"a": ["quatre", "deux"], "b": []}
    assert unread == {"a": ["trois"], "b": texts["b"]}  # nobody said whether they are true


@pytest.mark.parametrize(
    "said", [None, {}, {"clips": []}, {"clips": [{"id": "a", "machine": ["a"], "ordre": "ab"}]}]
)
def test_a_reader_who_puts_nothing_in_order_vouches_for_nothing(said):
    texts = {"a": ["un", "deux"]}
    assert h.pick_parse(said, texts, seed=3) == ({"a": []}, texts)


def test_two_clips_of_a_batch_do_not_get_the_same_turn_of_phrase():
    ranked = {
        "a": ["Perdre sa boutique c'est abusé 😡", "Une boutique vide à Nantes"],
        "b": ["Vendre des boîtes c'est fou 😱"],
        "c": [],
    }
    assert h.choose(ranked) == {"a": ranked["a"][1], "b": ranked["b"][0]}


def test_a_much_better_text_is_kept_even_if_it_looks_like_another():
    ranked = {
        "a": ["Odile Keller perd 10.000€", "Une boutique", "Des boîtes"],
        "b": ["Odile Keller vend sa boutique"],
    }
    assert h.choose(ranked)["a"] == "Odile Keller perd 10.000€"  # a name may come back


def test_every_known_name_is_in_one_of_the_texts():
    texts = ["Basile raconte sa nuit au poste", "La dette de sa mère 😳"]
    assert h.unnamed(texts, []) == "" == h.unnamed(texts, ["Basile Quéré"])
    assert "Odile Marchetti," in h.unnamed(texts, ["Basile Quéré", "Odile Marchetti"])
    assert "Basile" not in h.unnamed(texts, ["Basile Quéré", "Odile Marchetti"])
    assert "Basile Quéré ni Odile Marchetti" in h.unnamed([], ["Basile Quéré", "Odile Marchetti"])
    assert h.unnamed(["QUÉRÉ craque"], ["Basile Quéré"]) == ""


WHO = ["Basile Quéré", "Odile Marchetti"]


def test_one_version_of_a_story_says_who_is_talking_to_whom():
    ranked = {
        "s-1": ["Basile dort au poste 😳", "Le pire poste de Lyon", "Basile parle à Odile"],
        "s-2": ["Une nuit au poste", "Odile Marchetti écoute Basile", "Dormir au poste c'est fou"],
        "t-1": ["Le prix d'un cercueil", "Odile Marchetti choisit son cercueil"],
    }
    stories = [["s-1", "s-2"], ["t-1"]]
    chosen = h.choose(ranked, stories=stories, stars=WHO)
    assert chosen == {
        "s-1": ranked["s-1"][0],
        "s-2": ranked["s-2"][1],
        "t-1": ranked["t-1"][1],  # nobody names the other one: the best of those that name one
    }
    assert h.choose(ranked, stories=stories) == {name: of[0] for name, of in ranked.items()}


def test_a_story_without_a_text_leaves_the_others_their_choice():
    ranked = {"s-1": [], "s-2": ["Une nuit au poste"], "t-1": ["Le prix d'un cercueil"]}
    chosen = h.choose(ranked, stories=[["s-1", "s-2"], ["gone"]], stars=WHO)
    assert chosen == {"s-2": "Une nuit au poste", "t-1": "Le prix d'un cercueil"}


def test_the_owner_can_choose_a_text_with_each_known_name():
    plain = [f"Le poste numéro {n}" for n in range(8)]
    assert h.offered(plain, plain[2], WHO) == [plain[2], plain[0], plain[1], plain[3]]
    named = [*plain, "Odile écoute", "Basile Quéré se tait", "Basile parle à Odile"]
    given = h.offered(named, plain[0], WHO)
    assert given[0] == plain[0] and len(given) == h.OFFERED
    assert h.unnamed(given, WHO) == "" and "Odile écoute" in given
    assert h.offered(named, "Basile Quéré se tait", WHO)[-1] == "Odile écoute"
    assert h.offered([], "Un seul", WHO) == ["Un seul"]
    crowd = ["Odile", "Basile", "Lucie", "Henri", "Marthe"]  # more names than texts on offer
    texts = ["Rien", *(f"{name} parle" for name in crowd)]
    assert h.offered(texts, "Rien", crowd) == ["Rien", "Odile parle", "Basile parle", "Lucie parle"]
