"""The hook written on screen: displayable, spoken, and never louder than the clip."""

import pytest
from montage_story import EPISODE

from app.pipeline.written_hook import clean_hook, spoken_numbers, unspoken_numbers

SPOKEN = " ".join(EPISODE)


@pytest.mark.parametrize("hook,kept", [
    ("Ils ont tout perdu\nPuis un client est revenu", True),
    ("Ils perdent 10 000 € le premier mois", True),      # "dix mille euros"
    ("Un client commande 200 boîtes", True),             # "deux cents"
    ("20 personnes, parties de rien", True),             # "vingt"
    ("Ils perdent 50 000 € le premier mois", False),     # never said
    ("Ils ont tout perdu… et puis", False),              # ellipsis
    ("Ils ont tout perdu 😱", False),
    ("", False),
    ("L'histoire d'une boutique qui a failli fermer après un seul mois mais qui a tenu bon",
     False),  # three lines
])
def test_a_hook_never_states_a_number_the_clip_does_not_say(hook, kept):
    assert (clean_hook(hook, SPOKEN) is not None) is kept


def test_long_hooks_are_rewrapped_to_two_lines():
    assert clean_hook("Ils ont ouvert seuls et tout\nperdu\nen un mois", SPOKEN) == (
        "Ils ont ouvert seuls\net tout perdu en un mois"
    )


@pytest.mark.parametrize("hook", [
    "Salut, voici l'histoire de la boutique", "Aujourd'hui on parle de boutique",
    "ILS ONT TOUT PERDU EN UN MOIS", "Ils ont tout perdu #business", "Le compte @boutique ferme",
])
def test_greetings_shouting_and_hashtags_are_refused(hook):
    assert clean_hook(hook, SPOKEN) is None


@pytest.mark.parametrize("text,value", [
    ("quarante-cinq salariés", 45), ("quatre-vingt-dix clients", 90),
    ("cent quatre-vingt mille euros", 180_000), ("vingt et un ans", 21),
    ("deux cents boîtes", 200), ("un million deux cent mille", 1_200_000),
    ("en deux mille vingt-six", 2026), ("seventy two percent", 72),
    ("3,5 millions", 3_500_000), ("10k abonnés", 10_000), ("10 mille euros", 10_000),
    ("$10,000 a month", 10_000), ("10 000 000 de vues", 10_000_000),
    ("en 2024 300 boîtes", 300), ("le premier client", 1),
])
def test_spoken_numbers_are_read_in_words_and_digits(text, value):
    assert float(value) in spoken_numbers(text)


@pytest.mark.parametrize("hook,spoken,missing", [
    ("10 000 € en un mois", "on a fait dix mille euros", set()),
    ("Il perd cinquante mille euros", "on a perdu dix mille euros", {50_000.0}),
    ("Partis de zéro avec un client", "on a démarré comme ça", set()),
    ("100 % des clients reviennent", "cinquante pour cent des clients", {100.0}),
    ("1000 € par mois", "10 mille euros par mois", {1000.0}),
    ("Le 1er mois tout s'écroule", "le premier mois fut dur", set()),
])
def test_a_number_must_be_said_whether_written_in_digits_or_words(hook, spoken, missing):
    assert unspoken_numbers(hook, spoken) == missing
