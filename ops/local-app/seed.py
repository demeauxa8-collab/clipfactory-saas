"""Fictional accounts, one per state the app must show. Every name, link and
transcript is invented; addresses use a domain that cannot exist."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

import asyncpg

NOW = datetime.now(timezone.utc)
DOMAIN = "local.localdomain"

Passage = tuple[float, float, str]  # start, end, what is said


class Story(NamedTuple):
    title: str
    asks: str
    passages: list[Passage]
    teaser: Passage  # what the second version opens on
    tops: tuple[tuple[str, ...], tuple[str, ...]]  # per version: the text on top, the others


STREAM = [
    Story("Le chat vote, elle dort dehors", "Va-t-elle vraiment passer la nuit dehors ?",
          [(412, 419, "Bon, le vote est fermé. Soixante et onze pour cent pour la nuit dehors."),
           (431, 434.5, "Vous êtes sérieux ? Il fait quatre degrés."),
           (601, 608, "Le voisin est descendu avec une couette. Il regardait le live depuis sa cuisine.")],
          (601, 603.4, "Le voisin est descendu avec une couette."),
          (("Le chat l'envoie dormir dehors", "4 degrés, et le chat a voté"),
           ("Son voisin regardait le live", "Nuit dehors votée à 71 %"))),
    Story("Douze spectateurs pendant un an", "Que font les douze le soir où elle arrête ?",
          [(155, 161, "Pendant un an, j'ai eu douze personnes. Toujours les mêmes douze."),
           (202, 205.5, "Et un soir, j'ai dit que j'arrêtais."),
           (231, 242, "Ils ont tous changé leur pseudo. Un mot chacun : ne coupe pas ton stream, on revient "
            "tous demain soir, sans faute.")],
          (231, 233.2, "Ils ont tous changé leur pseudo."),
          (("Un an de live devant 12 personnes", "Elle allait couper le stream"),
           ("12 pseudos, une seule phrase", "Ils lui ont répondu à douze"))),
    Story("Une finale perdue pour un gâteau", "Qui fait perdre la finale ?",
          [(720, 727, "Manche décisive. Il reste deux joueurs, et là, ma mère ouvre la porte."),
           (733, 734.6, "Avec un gâteau."),
           (751, 759, "J'ai lâché la souris. On a perdu. Le chat a élu le gâteau joueur du match.")],
          (751, 753.6, "J'ai lâché la souris. On a perdu."),
          (("Perdre une finale à cause d'un gâteau", "Sa mère entre en pleine finale"),
           ("Le joueur du match est un gâteau", "Elle a lâché la souris"))),
]
SHOP = [
    Story("On ne reprend pas une boulangerie, on reprend des habitudes",
          "Qu'a-t-il changé pour faire fuir ses clientes ?",
          [(362, 374, "Quand j'ai repris, je croyais acheter un four. Un four, des murs et une recette."),
           (377, 381, "Le premier samedi, j'ai changé la place des croissants."),
           (767, 779, "Trois clientes m'ont demandé si c'était toujours la même maison. J'avais acheté "
            "leurs habitudes, pas un four.")],
          (377, 381, "Le premier samedi, j'ai changé la place des croissants."),
          (("Il croyait acheter un four", "Son premier samedi de boulanger"),
           ("Il déplace les croissants", "Trois clientes, la même question"))),
    Story("Embaucher un ami : la pire et la meilleure décision de ma vie, et pourquoi je le referais "
          "demain sans hésiter une seconde",
          "Comment se reparle-t-on après trois mois ?",
          [(331, 343, "Mon premier salarié, c'était mon meilleur ami. On s'est disputés une fois. Une "
            "seule. Elle a duré trois mois."),
           (404, 407, "On ne se parlait plus que par écrit."),
           (620, 631, "On avait fixé une règle le premier jour : le vendredi, on se dit tout. C'est "
            "elle qui nous a sauvés.")],
          (404, 407, "On ne se parlait plus que par écrit."),
          (("Son meilleur ami est son salarié", "Une dispute, trois mois de silence"),
           ("Ils se parlaient par écrit", "La règle du vendredi"))),
    Story("Le loyer d'une boutique, c'est ton budget pub", "Pourquoi n'a-t-elle jamais payé une pub ?",
          [(144, 149, "Mille quatre cents euros par mois pour être vue de la rue."),
           (152, 166, "J'ai arrêté de compter ça comme une charge, je l'ai mis dans la colonne "
            "publicité. Je n'ai plus jamais acheté une annonce.")],
          (163, 166, "Je n'ai plus jamais acheté une annonce."),
          (("1 400 € pour être vue de la rue", "Son loyer est sa publicité"),
           ("Elle n'a jamais payé une pub", "La colonne qui change tout"))),
]
# Many short passages in one clip.
CALL = "Le banquier m'a rappelée. Six ans après."
LONG = Story("Le banquier rappelle six ans plus tard", "Que lui veut le banquier, six ans après ?",
             [(212.0, 216.2, "J'avais préparé mon dossier pendant quatre mois."),
              (219.6, 222.0, "Il l'a refermé sans l'ouvrir."),
              (231.2, 235.0, "Il m'a dit : une librairie, ici ? Vous plaisantez."),
              (402.7, 405.6, "Donc j'ai commencé dans mon garage."),
              (418.0, 419.6, "Douze étagères."),
              (421.3, 422.7, "Aucun chauffage."),
              (655.9, 659.2, "Le premier mois, j'ai vendu neuf livres."),
              (661.0, 661.8, "Neuf."),
              (703.5, 708.1, "La deuxième année, les écoles sont venues, puis les médiathèques."),
              (721.8, 724.5, "On a ouvert la vraie boutique un 14 mars."),
              (786.4, 789.5, CALL),
              (790.2, 795.1, "Il voulait nous proposer un prêt. J'ai refermé le dossier sans l'ouvrir."),
              (798.0, 799.9, "Et je lui ai offert un livre.")],
             (786.4, 789.5, CALL),
             (("Neuf livres vendus le premier mois", "Une librairie dans un garage"),
              ("Le banquier rappelle, six ans après", "Il avait refermé le dossier")))

DOSSIER = {
    "people": [
        {"name": "Nolwa", "role": "host", "known_for": "ses lives du soir depuis Quimper",
         "voice": "Parle vite, rit de ses propres défaites",
         "facts": [{"says": "A streamé un an devant douze personnes", "source": "video"},
                   {"says": "Joue en duo avec Titouan depuis deux ans", "source": "page"}]},
        {"name": "Titouan Le Bihan-Kerdraon", "role": "guest",
         "known_for": "son équipe de tournoi amateur", "voice": "",
         "facts": [{"says": "A organisé la finale racontée dans le live", "source": "video"}]},
    ],
    "stars": ["Nolwa"],
    "words": ["nuit dehors", "le chat", "la finale", "douze pseudos"],
    "works": [{"says": "Un vote du chat qui tourne mal, puis ce qu'il s'est vraiment passé",
               "source": "video"}],
    "avoid": ["Son adresse", "Le nom de famille de sa mère"],
    "audience": "Des 15 à 25 ans qui regardent des lives le soir",
}
BRIEF = {
    "audience": "Gens de 25 à 45 ans qui pensent à reprendre un commerce",
    "niche": "Podcast sur les métiers de proximité",
    "tone": "Direct, chaleureux, sans jargon",
    "goal": "Donner envie d'écouter l'épisode entier",
    "avoid_topics": ["politique", "marques concurrentes"],
    "example_hooks": ["Personne ne m'avait prévenu pour le premier hiver."],
}
CHANNEL = "Nolwa en live"
EPISODES = [
    "La boulangerie de la rue Kérivin", "Reprendre un garage à 26 ans", "Fleuriste, fermé le lundi",
    "Fromagère après quinze ans de banque", "Un pressing, trois générations", "Libraire dans un garage",
]


def versions_of(story: Story, files: list[str]) -> list[dict[str, Any]]:
    """The two ways a story was edited, as the worker stores them."""
    edits = (story.passages, [story.teaser, *story.passages])
    return [
        {
            "hook_text": tops[0],
            "other_texts": list(tops[1:]),
            "rationale": story.asks,
            "transcript_excerpt": " ".join(said for _, _, said in passages),
            "start_seconds": min(start for start, _, _ in passages),
            "end_seconds": max(end for _, end, _ in passages),
            "segments": [{"role": "setup", "start": start, "end": end, "transcript_excerpt": said}
                         for start, end, said in passages],
            "rendered_duration_seconds": round(sum(end - start for start, end, _ in passages), 2),
            "r2_key": file,
            "preview_r2_key": None,
            "bytes": 1,
        }
        for passages, tops, file in zip(edits, story.tops, files, strict=True)
    ]


async def seed(conn: asyncpg.Connection, media: list[str]) -> None:
    counter = 0

    async def account(slug: str, *, plan: str | None = None, status: str = "active",
                      clips: int | None = None, renews: int = 19, cancel: bool = False) -> str:
        user = str(await conn.fetchval(
            "insert into auth.users (id, email, email_confirmed_at) "
            "values (gen_random_uuid(), $1, now()) returning id",
            f"{slug}@{DOMAIN}"))
        if plan:
            await conn.execute(
                "update profiles set stripe_customer_id = $2 where user_id = $1", user,
                f"cus_{slug}")
            await conn.execute(
                """insert into subscriptions (user_id, plan_code, status, current_period_end,
                                              cancel_at_period_end)
                   values ($1, $2, $3, $4, $5)""",
                user, plan, status, NOW + timedelta(days=renews), cancel)
        if clips is not None:
            balance = await conn.fetchval(
                "select coalesce(sum(delta), 0)::int from credit_ledger where user_id = $1", user)
            await conn.execute(
                "insert into credit_ledger (user_id, delta, reason) values ($1, $2, 'manual_adjustment')",
                user, clips - balance)
        return user

    async def campaign(user: str, name: str, *, days: float = 3, **brief: Any) -> str:
        fields = {**BRIEF, **brief}
        return str(await conn.fetchval(
            """insert into campaigns (user_id, name, audience, niche, tone, goal, avoid_topics,
                                      example_hooks, created_at)
               values ($1, $2, $3, $4, $5, $6, $7, $8, $9) returning id""",
            user, name, fields["audience"], fields["niche"], fields["tone"], fields["goal"],
            fields["avoid_topics"], fields["example_hooks"], NOW - timedelta(days=days)))

    async def video(user: str, title: str | None, *, campaign_id: str | None = None,
                    channel: str = CHANNEL, status: str = "completed", step: str | None = None,
                    hours: float = 5, duration: int | None = 812, error: str | None = None,
                    message: str | None = None, stories: list[Story] = STREAM, clips: int = 3,
                    choices: tuple[int | None, ...] = (), dossier: dict[str, Any] | None = None,
                    series: str | None = None, position: int | None = None,
                    look: str = "brut") -> None:
        """``choices``, clip by clip: the version its owner keeps, 0 for neither, None for not yet."""
        nonlocal counter
        counter += 1
        queued = NOW - timedelta(hours=hours)
        ended = status in {"completed", "failed", "canceled"}
        url = f"https://www.youtube.com/watch?v=local{counter:06d}"
        if campaign_id is None:
            campaign_id = str(await conn.fetchval(
                "insert into campaigns (user_id, name, origin, created_at) "
                "values ($1, $2, 'video', $3) returning id", user, (title or url)[:80], queued))
        charged = {"completed": clips, "failed": 0}.get(status)
        job_id = str(await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, source_title, source_channel,
                                 target_clip_count, status, current_step, duration_seconds,
                                 credits_estimated, credits_charged, error_code, error_message,
                                 failed_step, queued_at, started_at, finished_at, series_id,
                                 series_position, dossier, look)
               values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $6, $10, $11, $12, $13, $14, $15, $16,
                       $17, $18, $19::jsonb, $20)
               returning id""",
            user, campaign_id, url, title, channel if title else None, clips, status, step or status,
            duration, charged, error, message, step if status == "failed" else None, queued,
            None if status == "queued" else queued + timedelta(seconds=20),
            queued + timedelta(minutes=19) if ended else None, series, position,
            json.dumps(dossier) if dossier else None, look))
        for idx in range(clips if status == "completed" else 0):
            story = stories[(idx + counter) % len(stories)]
            files = [media[(counter + idx * 2 + n) % len(media)] if media else "missing.mp4"
                     for n in range(2)]
            versions = versions_of(story, files)
            choice = choices[idx] if idx < len(choices) else None
            clip = await conn.fetchval(
                """insert into clips (job_id, user_id, idx, title, hook_text, rationale,
                                      transcript_excerpt, start_seconds, end_seconds, segments,
                                      rendered_duration_seconds, r2_key, versions, chosen_version)
                   values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, $11, $12, $13::jsonb, $14)
                   returning id""",
                job_id, user, idx, story.title, *(versions[0][name] for name in (
                    "hook_text", "rationale", "transcript_excerpt", "start_seconds", "end_seconds")),
                json.dumps(versions[0]["segments"]), versions[0]["rendered_duration_seconds"],
                files[0], json.dumps(versions), choice or None)
            if choice is not None:
                await conn.execute(
                    """insert into campaign_feedback (clip_id, user_id, campaign_id, kind)
                       values ($1, $2, $3, $4)""",
                    clip, user, campaign_id, "good" if choice else "bad")

    await conn.execute("update plan_definitions set is_active = true, stripe_price_id = "
                       "'price_local_' || code where code = 'pro'")

    # First sign-in: a free video, nothing sent yet.
    await account("new")
    # A campaign written, no video yet.
    await campaign(await account("brief"), "Le comptoir, saison 2", days=0.01)
    # The free video running, delivered, and failed.
    await video(await account("trial-running"), "Je laisse le chat choisir ma journée",
                status="analyzing", step="edit_read", hours=0.07, clips=1)
    ready = await account("trial-ready", clips=0)
    await video(ready, "Je laisse le chat choisir ma journée", hours=0.4, clips=1, dossier=DOSSIER)
    # The worker keeps a marked copy of a free clip, the only one that can be watched.
    await conn.execute(
        """update clips set preview_r2_key = r2_key, versions = (
               select jsonb_agg(v || jsonb_build_object('preview_r2_key', v -> 'r2_key') order by n)
               from jsonb_array_elements(versions) with ordinality as e (v, n))
           where user_id = $1""", ready)
    await video(await account("trial-failed"), "24 heures de live sans dormir", status="failed",
                step="probe", hours=0.3, duration=None, clips=1, error="video_too_long",
                message="Video exceeds the 15 minute plan limit.")
    # Paid accounts in trouble.
    for slug, plan in {
        "past-due": {"status": "past_due", "clips": 4, "renews": -2},
        "ended": {"status": "canceled", "clips": 0, "renews": -9},
        "no-credits": {"clips": 0},
        "ending": {"clips": 7, "cancel": True},
    }.items():
        await video(await account(slug, plan="starter", **plan), "La finale qu'on n'a pas gagnée",
                    hours=60, choices=(1, 2, 0))
    # Starter, a creator with one video of each outcome.
    user = await account("starter", plan="starter", clips=5)
    await video(user, "La finale qu'on n'a pas gagnée", hours=170, choices=(1, 2, 0))
    await video(user, None, status="failed", step="download", hours=96, duration=None,
                error="download_failed")
    await video(user, "Le voisin entre dans le live", hours=50, choices=(None, 0, 2))
    await video(user, "Un an de stream : les chiffres, les soirs vides et ce que je referais autrement si "
                "je recommençais demain", hours=3, dossier=DOSSIER)
    await video(user, "Je laisse le chat choisir ma journée", status="analyzing", step="edit_tell",
                hours=0.2, look="etiquettes")
    # A clip of 13 passages, its other version of 14.
    user = await account("montage", plan="starter", clips=9)
    await video(user, "Libraire dans un garage", channel="Arrière-boutique", stories=[LONG], clips=1,
                hours=2)
    # Pro: many campaigns, many clips, series, long names.
    user = await account("pro", plan="pro", clips=21)
    big = await campaign(user, "Arrière-boutique, saison 4", days=30)
    shop: dict[str, Any] = {"channel": "Arrière-boutique", "stories": SHOP, "duration": 2954}
    for n in range(24):
        await video(user, f"Ép. {64 - n} · {EPISODES[n % len(EPISODES)]}", campaign_id=big,
                    hours=30 + n * 22, choices=(1 + n % 2, None, 0 if n % 4 == 0 else None), **shop)
    launch = await campaign(
        user, "Lancement de la formation « Zéro découvert » avec Maximilien-Alexandre Vandenbro",
        days=6)
    await video(user, "Zéro découvert, la réunion d'information", campaign_id=launch, hours=90, **shop)
    series = str(await conn.fetchval(
        "insert into clip_series (user_id, campaign_id, created_at) values ($1, $2, $3) "
        "returning id", user, big, NOW - timedelta(hours=1)))
    for position, state in enumerate([
        {"title": "Ép. 65 · Un camion pour boutique"},
        {"title": None, "status": "failed", "step": "download", "duration": None,
         "error": "download_failed"},
        {"title": "Ép. 67 · Coiffeuse à domicile", "status": "transcribing", "step": "transcribe"},
        {"title": None, "status": "queued", "duration": None},
    ]):
        await video(user, campaign_id=big, hours=1, series=series, position=position,
                    **{**shop, **state})
    for n, name in enumerate(["Lives du mardi", "Islande en van", "Bô", "Best-of Twitch de Nolwa",
                              "Petit budget, grand voyage", "Épisodes bonus", "Cuisine d'Itziar",
                              "Pitch de rentrée", "Vestiaire", "Notes de chantier"]):
        extra = await campaign(user, name, days=40 + n * 5, goal="" if n % 3 else BRIEF["goal"])
        if n % 4:
            await video(user, name, campaign_id=extra, hours=900 + n * 40, clips=2, **shop)
    # Everyone has picked a theme, except the first sign-in: /app asks it there.
    await conn.execute("update profiles set app_theme = 'blanc' where email not like 'new@%'")
