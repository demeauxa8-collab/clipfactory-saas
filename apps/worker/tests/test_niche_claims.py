"""A claim reaches the customer only if collected text proves it, word for word."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.niche.models import Evidence, ResearchError, TranscriptWindow, VideoAnalysis
from app.niche.validator import Synthesis, build_profile, copies, validate_synthesis

NOW = datetime.now(UTC)


def video(number, *, title="Un titre", opening=None, spoken=(), cta=None, **fields) -> Evidence:
    values = {
        "kind": "youtube_short",
        "url": f"https://www.youtube.com/shorts/video{number:06d}",
        "title": title,
        "channel": f"Chaîne {number}",
        "metrics": {"view_count": number * 1000, "duration_seconds": number * 10},
        "analysis": VideoAnalysis(
            subtitles_status="available" if spoken else "unavailable",
            hook_text=opening,
            cta_text=cta,
            transcript=[TranscriptWindow(at=5 * i, text=text) for i, text in enumerate(spoken)],
        ),
        "fetched_at": NOW,
        "expires_at": NOW + timedelta(days=30),
        "excerpt": "",
        "content_hash": hashlib.sha256(b"").hexdigest(),
        **fields,
    }
    return Evidence(**values)


PAGE = video(
    9,
    kind="web_page",
    source="exa",
    provider="exa",
    url="https://example.com/a",
    title="Étude",
    excerpt="Les indépendants manquent de temps pour monter leurs vidéos.",
    channel=None,
    metrics={},
)


def claim(category, text, *citations) -> dict:
    return {
        "category": category,
        "text": text,
        "citations": [{"evidence": e, "quote": q} for e, q in citations],
    }


def check(evidence, *claims, off_topic=(), **options):
    """Claims kept, then refused ones by reason."""
    payload = {"off_topic": list(off_topic), "items": list(claims)}
    return validate_synthesis(payload, evidence, **options)[:2]


def test_claim_carries_the_collected_words_and_counted_support():
    evidence = [
        video(1, title="J\u2019AI PERDU 700 000 € en un an !"),
        video(2, excerpt="Et j'ai perdu mon associé"),
        PAGE,
    ]
    items, rejected = check(
        evidence,
        claim(
            "pains",
            "Un entrepreneur raconte une perte d'argent",
            # Case, accents of the apostrophe and punctuation do not matter; words do.
            ("E1", "j'ai perdu 700 000"),
            ("E2", "j'ai perdu mon associé"),
            ("E3", "manquent de temps"),
        ),
    )
    assert not rejected
    item = items[0]
    # What is shown is the source's own spelling, never the model's.
    assert [(q["field"], q["text"]) for q in item["quotes"]] == [
        ("title", "J\u2019AI PERDU 700 000"),
        ("description", "j'ai perdu mon associé"),
        ("page", "manquent de temps"),
    ]
    assert item["evidence_ids"] == [str(e.id) for e in evidence]
    assert item["support"] == {
        "videos": 2,
        "sampled_videos": 2,
        "channels": 2,
        "web_pages": 1,
        "min_views": 1000,
        "max_views": 2000,
        "label": "observé dans 2 vidéos sur 2, 2 chaînes, 1 page web",
    }
    assert item["sources"][0]["metrics"] == evidence[0].metrics
    assert item["sources"][0]["url"] == evidence[0].url


@pytest.mark.parametrize(
    "citations,reason",
    [
        ([], "no_citation"),
        ([("E7", "un vrai titre complet")], "unknown_evidence"),
        ([("E1", "une phrase jamais écrite")], "quote_not_found"),
        # Real words, but of another piece of evidence.
        ([("E1", "un autre titre complet")], "quote_not_found"),
        # Real words, but put together by the model.
        ([("E1", "un vrai complet")], "quote_not_found"),
        ([("E1", "un vrai")], "quote_length"),
        ([("E1", "un " * 41)], "quote_length"),
    ],
)
def test_claim_without_a_real_quote_is_refused_alone(citations, reason):
    evidence = [video(1, title="Un vrai titre complet"), video(2, title="Un autre titre complet")]
    good = claim("pains", "Le contenu porte un titre", ("E1", "vrai titre complet"))
    items, rejected = check(evidence, claim("pains", "Une affirmation", *citations), good)
    assert [i["text"] for i in items] == ["Le contenu porte un titre"]
    assert rejected == {reason: 1}


def test_false_quote_next_to_a_real_one_counts_for_nothing():
    evidence = [video(1, title="Un vrai titre complet"), video(2)]
    items, _ = check(
        evidence,
        claim("pains", "Un titre complet", ("E1", "un vrai titre"), ("E2", "un vrai titre")),
    )
    assert items[0]["evidence_ids"] == [str(evidence[0].id)]
    assert items[0]["support"]["label"] == "observé dans 1 vidéo sur 2"


@pytest.mark.parametrize(
    "text,reason",
    [
        ("99 % de réussite", "number"),
        ("Un million de vues", "number"),
        ("Twenty views", "number"),
        ("Deux conseils", "number"),
        ("١٢ vues", "number"),
        ("Half the audience", "number"),
        ("Une tendance dans la niche", "unprovable_wording"),
        ("Des récits devenus viraux", "unprovable_wording"),
        ("La plupart des vidéos racontent un échec", "unprovable_wording"),
        ("Un format très efficace", "unprovable_wording"),
        ("Une accroche qui marche", "unprovable_wording"),
        ("Un récit qui capte l'attention", "unprovable_wording"),
        ("Creators often tell a failure", "unprovable_wording"),
        ("A story that boosts engagement", "unprovable_wording"),
        ("Écrire à moi@example.com pour la suite", "contact_or_link"),
        ("Lire https://example.com/offre", "contact_or_link"),
        ("x" * 241, "text_length"),
        ("…", "text_length"),
    ],
)
def test_wording_that_no_quote_can_prove_is_refused(text, reason):
    evidence = [video(1, title="Un vrai titre complet")]
    items, rejected = check(evidence, claim("pains", text, ("E1", "un vrai titre")))
    assert not items and rejected == {reason: 1}


def test_vocabulary_is_a_word_of_the_quote():
    evidence = [video(1, title="Le bootstrap, un buzz viral ?")]
    items, rejected = check(
        evidence,
        claim("terms", "bootstrap", ("E1", "Bootstrap")),
        claim("slang", "buzz viral", ("E1", "un buzz viral")),
        claim("terms", "scale-up", ("E1", "le bootstrap")),
        claim("terms", "Bootstrap", ("E1", "le bootstrap")),
    )
    assert [i["text"] for i in items] == ["bootstrap", "buzz viral"]
    assert rejected == {"word_not_in_quote": 1, "duplicate": 1}


def test_word_is_counted_in_the_whole_sample_not_only_where_it_is_cited():
    evidence = [
        video(1, title="Lancer un business"),
        video(2, spoken=["mon premier Business a échoué"]),
        video(3, title="Le businessman du mois"),
        PAGE.model_copy(update={"excerpt": "Un business sans capital"}),
    ]
    items, _ = check(evidence, claim("terms", "business", ("E1", "lancer un business")))
    assert [(q["field"], q["text"]) for q in items[0]["quotes"]] == [
        ("title", "Lancer un business"),
        ("captions", "Business"),
        ("page", "business"),
    ]
    assert items[0]["support"]["label"] == "observé dans 2 vidéos sur 3, 2 chaînes, 1 page web"


def test_hook_is_an_opening_and_never_a_sentence_of_the_middle():
    evidence = [
        video(
            1,
            title="Il raconte tout",
            opening="J'ai tout perdu",
            spoken=["J'ai tout perdu en un an", "voici la méthode que j'utilise"],
        )
    ]
    items, rejected = check(
        evidence,
        claim("hook_patterns", "Avouer un échec", ("E1", "j'ai tout perdu")),
        claim("hook_patterns", "Annoncer une méthode", ("E1", "voici la méthode")),
        claim("hook_patterns", "Promettre un récit", ("E1", "il raconte tout")),
    )
    # The reader sees whether the words were spoken or come from the title.
    assert [i["quotes"][0]["field"] for i in items] == ["opening", "title"]
    assert rejected == {"quote_not_found": 1}


def test_quote_says_when_it_comes_from_the_opening():
    spoken = ["Il a tout perdu en un an", "puis il a tout recommencé"]
    items, _ = check(
        [video(1, opening=spoken[0], spoken=spoken)],
        claim("pains", "Une perte racontée", ("E1", "tout perdu en un an")),
        claim("desires", "Un nouveau départ", ("E1", "il a tout recommencé")),
    )
    assert [i["quotes"][0]["field"] for i in items] == ["opening", "captions"]


def test_structure_needs_its_parts_in_order_in_one_video():
    spoken = [
        "J'ai tout perdu ce jour là",
        "puis j'ai trouvé une méthode",
        "abonne-toi pour la voir",
    ]
    evidence = [video(1, spoken=spoken), video(2, spoken=spoken[:1]), video(3, spoken=spoken[1:])]
    parts = [("E1", "j'ai tout perdu"), ("E1", "trouvé une méthode")]
    items, rejected = check(
        evidence,
        claim("structures", "Une perte, puis une méthode", *parts, ("E2", "j'ai tout perdu")),
        claim("structures", "Une méthode, puis une perte", *reversed(parts)),
        claim("structures", "Une perte seule", parts[0]),
        # Two halves of a structure, taken from two videos.
        claim(
            "structures",
            "Une partie dite ailleurs",
            ("E2", "j'ai tout perdu"),
            ("E3", "une méthode abonne"),
        ),
    )
    assert [i["text"] for i in items] == ["Une perte, puis une méthode"]
    # The second video only shows the first part: it is not counted.
    assert items[0]["support"]["videos"] == 1
    assert rejected == {"order_not_shown": 3}


def test_shared_point_needs_three_videos_of_two_channels():
    evidence = [video(i, title="Il raconte son échec") for i in range(1, 4)]
    cited = [(f"E{i}", "raconte son échec") for i in range(1, 4)]
    point = "Un échec raconté par un entrepreneur"
    items, rejected = check(evidence, claim("working", point, *cited))
    assert items and not rejected
    assert items[0]["support"]["label"] == "observé dans 3 vidéos sur 3, 3 chaînes"
    assert check(evidence, claim("working", point, *cited[:2]))[1] == {"too_few_videos": 1}
    same = [e.model_copy(update={"channel": "Une seule"}) for e in evidence]
    assert check(same, claim("working", point, *cited))[1] == {"too_few_videos": 1}


def test_call_to_action_quotes_the_observed_request():
    evidence = [
        video(
            1,
            spoken=["on parle d'argent", "abonne-toi pour la suite"],
            cta="abonne-toi pour la suite",
        ),
        video(2, spoken=["on parle d'argent"]),
    ]
    text = "Demander l'abonnement"
    assert check(evidence, claim("calls_to_action", text, ("E1", "abonne-toi pour la suite")))[0]
    for citation in (("E1", "on parle d'argent"), ("E2", "on parle d'argent")):
        assert check(evidence, claim("calls_to_action", text, citation))[1] == {
            "quote_not_found": 1
        }


def test_contract_violations_expiry_and_volume():
    evidence = [video(1, title="Un vrai titre complet")]
    good = claim("pains", "Un titre", ("E1", "un vrai titre"))
    for payload in (
        {},
        {"off_topic": [], "items": [{**good, "views": 999}]},
        {"off_topic": [], "items": [{**good, "category": "emerging"}]},
    ):
        with pytest.raises(ResearchError) as error:
            validate_synthesis(payload, evidence)
        assert error.value.code == "niche_invalid_synthesis"
    later = NOW + timedelta(days=31)
    assert check(evidence, good, now=later)[1] == {"unknown_evidence": 1}
    others = [{**good, "text": f"Un titre {word}"} for word in ("clair", "long", "court")]
    items, rejected = check(evidence, good, *others, max_items=2)
    assert len(items) == 2 and rejected == {"too_many": 2}


@pytest.mark.parametrize(
    "lang,one,five",
    [
        ("fr", "sur 1 vidéo échantillonnée", "sur 5 vidéos échantillonnées"),
        ("en", "across 1 sampled video", "across 5 sampled videos"),
    ],
)
def test_durations_are_summarised_only_from_enough_found_videos(lang, one, five):
    found = [video(i) for i in range(1, 6)]
    # An example given by the customer says nothing about the niche.
    own = video(
        6,
        kind="tiktok_video",
        source="client_inspiration",
        provider="yt_dlp",
        url="https://www.tiktok.com/@a/video/6",
    )
    nothing = Synthesis([], {}, [])
    few = build_profile("podcast", lang, nothing, [found[0], own], expires_at=NOW)
    assert few["formats"]["sample_label"] == one
    assert few["formats"]["duration_p50_s"] is None
    assert few["coverage"]["n_videos_analyzed"] == 2
    enough = build_profile("podcast", lang, nothing, [*found, own], expires_at=NOW)["formats"]
    assert enough["sample_label"] == five and len(enough["evidence_ids"]) == 5
    assert (enough["duration_p25_s"], enough["duration_p50_s"], enough["duration_p75_s"]) == (
        20,
        30,
        40,
    )


def test_profile_states_what_was_refused_and_what_was_not_checked():
    unverified = VideoAnalysis(limitations=["short_format_unverified"])
    evidence = [video(1), video(2, analysis=unverified), video(3, kind="youtube_video")]
    synthesis = Synthesis([], {"number": 2}, [])
    profile = build_profile("podcast", "fr", synthesis, evidence, expires_at=NOW)
    assert profile["schema_version"] == 3
    assert profile["coverage"]["rejected_claims"] == {"number": 2}
    assert profile["coverage"]["youtube_formats"] == {
        "confirmed_shorts": 1,
        "unverified": 1,
        "other_videos": 1,
    }


@pytest.mark.parametrize(
    "text",
    [
        "Expliquer comment fonctionne une entreprise",
        "Étudier le marché avant de se lancer",
        "Attention aux associés mal choisis",
        "Manquer d'argent pour fréquenter une salle",
        "Ouvrir sur le montant d'une perte",
    ],
)
def test_descriptions_are_not_mistaken_for_performance(text):
    evidence = [video(1, title="Un vrai titre complet")]
    items, rejected = check(evidence, claim("pains", text, ("E1", "un vrai titre")))
    assert [i["text"] for i in items] == [text] and not rejected


def test_off_topic_videos_stay_visible_but_count_for_nothing():
    evidence = [video(i, title="Il raconte son échec") for i in range(1, 7)]
    own = evidence[5].model_copy(update={"source": "client_inspiration"})
    evidence[5] = own
    synthesis = validate_synthesis(
        {
            # The customer's own example and an unknown id cannot be set aside.
            "off_topic": ["E1", "E1", "E6", "E9"],
            "items": [
                claim("pains", "Un échec raconté", ("E1", "raconte son échec")),
                claim("pains", "Un récit d'échec", ("E2", "raconte son échec")),
            ],
        },
        evidence,
    )
    assert synthesis.off_topic == [str(evidence[0].id)]
    assert synthesis.rejected == {"unknown_evidence": 1}
    assert synthesis.items[0]["support"]["label"] == "observé dans 1 vidéo sur 5"
    profile = build_profile("podcast", "fr", synthesis, evidence, expires_at=NOW)
    assert profile["coverage"]["off_topic_evidence_ids"] == [str(evidence[0].id)]
    assert profile["coverage"]["n_videos_analyzed"] == 5
    assert str(evidence[0].id) not in profile["formats"]["evidence_ids"]
    # Four videos found and on topic are left: too few to summarise durations.
    assert profile["formats"]["duration_p50_s"] is None


INTERVIEW = [
    "En un an nous avons vendu la société à un groupe",
    "et les cent premiers jours après la vente il faut rester exemplaire",
    "parce que toute l'équipe regarde ce que fait le fondateur",
]


def test_a_passage_published_twice_counts_once():
    evidence = [
        video(1, spoken=INTERVIEW),
        # Another channel cuts it later and adds its own ending.
        video(2, spoken=[*INTERVIEW[1:], "abonnez-vous pour voir la suite de cet entretien"]),
        video(3, spoken=["Aujourd'hui on parle de la gestion d'une petite équipe"]),
        *(video(n, spoken=[f"Une histoire numéro {n} tout à fait différente"]) for n in (4, 5, 6)),
    ]
    # The most viewed stays.
    assert copies(evidence) == {str(evidence[0].id)}
    profile = build_profile("podcast", "fr", Synthesis([], {}, []), evidence, expires_at=NOW)
    assert profile["coverage"]["copy_evidence_ids"] == [str(evidence[0].id)]
    assert profile["coverage"]["n_videos_analyzed"] == 5
    assert str(evidence[0].id) not in profile["formats"]["evidence_ids"]


def test_a_shared_introduction_is_not_a_copy():
    hello = "Bonjour à tous et bienvenue dans le podcast des bâtisseurs"
    evidence = [
        video(1, spoken=[hello, *INTERVIEW]),
        video(2, spoken=[hello, "une boulangère raconte comment elle recrute ses apprentis"]),
        # Nothing was heard: nothing can be compared.
        video(3, title="Un titre"),
        video(4, title="Un titre"),
    ]
    assert copies(evidence) == set()


def test_the_customers_own_example_is_never_set_aside():
    own = video(1, spoken=INTERVIEW, source="client_inspiration")
    evidence = [video(2, spoken=INTERVIEW), own, own.model_copy(update={"id": uuid4()})]
    assert copies(evidence) == {str(evidence[0].id)}
