"""Somebody to win in every state the tool must show. Nobody here exists, and neither does what
they say: each message tells what happens in the stand-in clip beside it."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, NamedTuple

import asyncpg

SENDER = ("Sohan", "Je monte des clips à partir de vidéos déjà en ligne.",
          "Douze clips par mois, tirés de ses vidéos, livrés le lundi.")


class Letter(NamedTuple):
    kind: str
    texts: tuple[str, ...]  # the best one first; an e-mail opens on its subject
    days: float = 0  # since it was asked for
    sent: bool = False
    status: str = "ready"
    answer: str = ""  # what they said before it


class Person(NamedTuple):
    profile: str
    name: str
    network: str
    film: str  # the title of their video
    story: Any  # what happens in the clip
    letters: tuple[Letter, ...] = ()
    state: str = "open"
    close: bool = True
    remind: int | None = None  # in how many days
    channel: str = ""
    video: dict[str, Any] = {}


def cast(stream: list[Any], shop: list[Any], library: Any) -> list[Person]:
    """The list as it reads from the top: whoever moved last comes first."""
    night, twelve, cake = stream
    bakery, friend, rent = shop
    return [
        Person("https://tiktok.com/@nolwa.dort.dehors", "Nolwa", "tiktok",
               "Je laisse le chat choisir ma journée", night, channel="Nolwa en live", letters=(
                   Letter("first", (
                       "Salut Nolwa, à 6:52 ton tchat vote ta nuit dehors à 71 %, et il fait quatre "
                       "degrés. J'en ai fait un clip de 17 secondes, il est à toi. Je te l'envoie "
                       "ici ? Sohan",
                       "« Vous êtes sérieux ? Il fait quatre degrés. » Nolwa, trois minutes après, "
                       "ton voisin descend avec une couette. J'ai ça en 17 secondes, c'est pour "
                       "toi. Tu veux le voir ? Moi c'est Sohan, je monte des clips de streamers.",
                       "Nolwa, ton voisin regardait ton live depuis sa cuisine, et à 10:01 il "
                       "descend avec une couette. J'en ai fait un clip, il est à toi. Je te "
                       "l'envoie ? Sohan",
                       "À 6:52 tu perds le vote et tu vas dormir dehors. J'ai la scène en 17 "
                       "secondes, elle est à toi. Tu la veux ? Sohan")),)),
        Person("https://linkedin.com/in/helene-vasseur-arriere-boutique", "Hélène Vasseur",
               "linkedin", "Ép. 41 · Embaucher son meilleur ami, et se reparler", friend,
               channel="Arrière-boutique", close=False, video={"duration": 2954}, letters=(
                   Letter("first", (
                       "Bonjour Hélène, à 5:31 votre invité raconte sa seule dispute avec son "
                       "meilleur ami : trois mois de silence. J'en ai fait un clip de 26 secondes. "
                       "Je vous l'envoie ? Sohan",
                       "« On ne se parlait plus que par écrit. » Hélène, j'ai monté un clip de 26 "
                       "secondes autour de cette phrase. Je peux vous l'envoyer ? Sohan, monteur "
                       "de clips"), days=0.1),)),
        Person("https://instagram.com/marceau.reprend.un.four", "Marceau", "instagram",
               "J'ai repris la boulangerie de la rue Kérivin", bakery, state="yes",
               channel="Marceau reprend un four", video={"duration": 1480}, letters=(
                   Letter("first", (
                       "Marceau, à 6:17 tu changes la place des croissants, et trois clientes te "
                       "demandent si c'est toujours la même maison. J'en ai fait un clip de 28 "
                       "secondes, il est à toi. Je te l'envoie ici ? Sohan",), days=2, sent=True),
                   Letter("clip", (
                       "Le voilà, et il commence par le four que tu croyais acheter. Il est à toi, "
                       "mets-le où tu veux. Je t'envoie aussi l'autre version, celle qui s'ouvre "
                       "sur les croissants ?",
                       "Le voilà, 28 secondes. Il est à toi. Tu veux voir l'autre version aussi ?"),
                       days=0.2))),
        Person("https://instagram.com/itziar.paie.son.loyer", "Itziar", "instagram",
               "Combien coûte vraiment ma boutique", rent, state="yes",
               channel="Itziar et sa boutique", video={"duration": 734}, letters=(
                   Letter("first", (
                       "Itziar, à 2:24 tu paies 1 400 euros par mois pour être vue de la rue, et tu "
                       "ranges ça dans la colonne publicité. J'en ai fait un clip de 19 secondes, "
                       "il est à toi. Je te l'envoie ? Sohan",), days=3, sent=True),
                   Letter("clip", (
                       "Le voilà, il s'ouvre sur tes 1 400 euros. Il est à toi, mets-le où tu veux. "
                       "Tu veux voir aussi l'autre version, qui commence par ta dernière phrase ?",),
                       days=2, sent=True),
                   Letter("reply", (
                       "C'est [ton prix] par mois, pour douze clips tirés de tes vidéos et livrés "
                       "le lundi. Tu gardes ceux que tu veux. On commence la semaine prochaine ?",
                       "[ton prix] par mois, douze clips, livrés le lundi. On commence par ta vidéo "
                       "sur le loyer ?"), days=0.3, answer="Trop bien !! Tu prends combien ?"))),
        Person("https://youtube.com/@ines.douze.etageres", "Inès", "email",
               "Libraire dans un garage : six ans de comptes", library,
               channel="Inès, douze étagères", video={"duration": 1130}, letters=(
                   Letter("first", (
                       "le dossier refermé, à 13:10\nSalut Inès,\n\nLe banquier referme ton dossier "
                       "sans l'ouvrir. Six ans après, c'est lui qui rappelle, et c'est toi qui "
                       "refermes le sien. J'en ai fait un clip de 37 secondes. Il est juste en "
                       "dessous, et il est à toi.\n\nMoi c'est Sohan, je monte des clips à partir "
                       "de vidéos déjà en ligne.\n\nTu veux voir l'autre version, qui commence par "
                       "son coup de fil ?\n\nSi c'est non, un mot suffit et je ne t'écris plus.\n\n"
                       "Sohan",
                       "neuf livres en un mois\nSalut Inès,\n\n« Neuf. » C'est ce que tu vends le "
                       "premier mois, dans ton garage sans chauffage. Le clip dure 37 secondes, il "
                       "est juste en dessous, et il est à toi.\n\nMoi c'est Sohan, je monte des "
                       "clips à partir de vidéos déjà en ligne.\n\nTu veux que je te fasse aussi "
                       "l'arrivée des écoles ?\n\nUn non me suffit, et je ne t'écris plus.\n\n"
                       "Sohan"), days=0.4),)),
        Person("https://twitch.tv/tao_et_le_gateau", "Tao", "discord",
               "La finale qu'on n'a pas gagnée", cake, state="sent", remind=-1,
               channel="Tao joue mal", letters=(
                   Letter("first", (
                       "Salut Tao, à 12:00 ta mère ouvre la porte en pleine manche décisive, avec un "
                       "gâteau. Voilà la scène en 16 secondes, juste en dessous, et elle est à toi. "
                       "Il y en a une deuxième qui s'ouvre sur « J'ai lâché la souris » : tu veux "
                       "la voir ? Sohan",), days=4, sent=True),)),
        Person("https://x.com/karel_et_ses_douze", "", "x", "Un an de stream devant douze personnes",
               twelve, channel="Karel K.", video={"duration": 905}),
        Person("https://tiktok.com/@anouk.van.et.bottes", "Anouk", "tiktok",
               "Islande en van, jour 9 : la pluie et rien d'autre", None, channel="Anouk en van",
               video={"status": "failed", "step": "edit_read", "error": "no_clips_selected"},
               letters=(Letter("first", (), status="waiting"),)),
        Person("https://tiktok.com/@souleymane.ne.coupe.pas", "Souleymane", "tiktok",
               "Je coupe le live ? La réponse des douze", twelve, channel="Souleymane",
               letters=(Letter("first", (), days=0.05, status="failed"),)),
        Person("https://twitch.tv/perrine_perd_la_finale", "Perrine", "discord",
               "Manche décisive, et ma mère arrive", cake, state="yes", channel="Perrine", letters=(
                   Letter("first", (
                       "Perrine, il reste deux joueurs et ta mère entre avec un gâteau. J'ai la "
                       "scène en 16 secondes, juste en dessous, elle est à toi. L'autre commence "
                       "par « J'ai lâché la souris » : tu veux la voir ? Moi c'est Sohan, je monte "
                       "des clips de streamers.",), days=6, sent=True),
                   Letter("clip", (
                       "La voilà, juste en dessous. Celle-là commence quand tu lâches la souris, et "
                       "le gâteau n'arrive qu'après. Laquelle tu posterais ?",), days=5, sent=True))),
        Person("https://instagram.com/bo.cuit.au.large", "Bô", "instagram",
               "Trois jours en mer, une seule recette", None, channel="Bô cuit au large",
               video={"status": "analyzing", "step": "edit_write", "hours": 0.15, "duration": 1312},
               letters=(Letter("first", (), status="waiting"),)),
        Person("https://linkedin.com/in/zelie-ouvre-une-vitrine", "Zélie", "linkedin",
               "Mon loyer, c'est ma pub", rent, close=False, channel="Zélie ouvre une vitrine",
               letters=(Letter("first", (), status="writing"),)),
        Person("maximilien-alexandre.vandenbrouck@example.com", "Maximilien-Alexandre Vandenbrouck",
               "email", "Ép. 12 · Ce que coûte une vitrine", rent, state="sent", close=False,
               remind=2, channel="Vitrines", letters=(
                   Letter("first", (
                       "votre loyer, à 2:24\nBonjour,\n\nDans votre épisode sur les vitrines, on "
                       "entend : « Mille quatre cents euros par mois pour être vue de la rue. » "
                       "Cette phrase ouvre maintenant un clip de 19 secondes, sous-titré. Il est "
                       "juste en dessous, et il est à vous.\n\nJe monte des clips à partir de vidéos "
                       "déjà en ligne.\n\nVoulez-vous voir la deuxième version, qui commence par la "
                       "fin ?\n\nSi ce n'est pas pour vous, un simple non suffit et je ne vous "
                       "écris plus.\n\nSohan",), days=1, sent=True),)),
        Person("https://x.com/ewen_sans_souris", "Ewen", "x", "J'ai lâché la souris", cake,
               state="no", channel="Ewen", letters=(
                   Letter("first", (
                       "Ewen, à 12:31 tu lâches la souris et le chat élit le gâteau joueur du match. "
                       "Voilà la scène en 16 secondes, juste en dessous, elle est à toi. Tu veux "
                       "l'autre version aussi ? Sohan",), days=9, sent=True),)),
    ]


async def win(conn: asyncpg.Connection, user: str, people: list[Person],
              video: Callable[..., Awaitable[str]]) -> None:
    """``video`` makes the job of somebody's film, with one clip, and gives its id."""
    now = datetime.now(timezone.utc)
    await conn.execute(
        "insert into prospect_senders (user_id, name, does, offers) values ($1, $2, $3, $4)",
        user, *SENDER)
    for place, person in enumerate(people):
        job = await video(user, person.film, channel=person.channel, clips=1,
                          stories=[person.story],
                          **{"hours": 4 + place * 9, "duration": 812, **person.video})
        clip = await conn.fetchval("select id from clips where job_id = $1", job)
        left = [letter for letter in person.letters if letter.sent]
        moved = now - timedelta(minutes=5 + place * 40)
        prospect = await conn.fetchval(
            """insert into prospects (user_id, job_id, profile, profile_key, name, close, network,
                                      state, sent_at, sent_count, remind_on, created_at, updated_at)
               values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $12) returning id""",
            user, job, person.profile, person.profile.removeprefix("https://").casefold(),
            person.name, person.close, person.network, person.state,
            now - timedelta(days=left[-1].days) if left else None, len(left),
            (now + timedelta(days=person.remind)).date() if person.remind is not None else None,
            moved)
        for letter in person.letters:
            asked = now - timedelta(days=letter.days, minutes=6)
            writings = []
            for n, text in enumerate(letter.texts):
                subject, body = text.split("\n", 1) if person.network == "email" else ("", text)
                writings.append({"text": body, "subject": subject, "edited": False,
                                 "sent": letter.sent and n == 0})
            await conn.execute(
                """insert into prospect_letters (prospect_id, user_id, kind, network, answer, status,
                                                 letters, clip_id, version, asked_at, written_at,
                                                 sent_at)
                   values ($1, $2, $3, $4, $5, $6, $7::jsonb, $8, $9, $10, $11, $12)""",
                prospect, user, letter.kind, person.network, letter.answer, letter.status,
                json.dumps(writings, ensure_ascii=False), clip if writings else None,
                None if not writings else 2 if letter.kind == "clip" and person.network == "discord"
                else 1, asked, asked + timedelta(minutes=1) if writings else None,
                now - timedelta(days=letter.days) if letter.sent else None)
