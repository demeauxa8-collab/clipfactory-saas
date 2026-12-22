"""Fictional accounts, one per state the app must show. Every name, link and
transcript is invented; addresses use a domain that cannot exist."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import asyncpg

NOW = datetime.now(timezone.utc)
DOMAIN = "local.localdomain"

# title, hook, why, what the picture shows, score, segments (role, start, end, words)
CLIPS = [
    ("On ne reprend pas une boulangerie, on reprend des habitudes",
     "Quand j'ai repris, je croyais acheter un four.",
     "Une erreur avouée dès la première phrase, puis la leçon : le passage tient seul et parle "
     "aux repreneurs visés par la campagne.",
     "Plan poitrine face caméra, micro visible, l'invité sourit en racontant l'erreur.", 86,
     [("setup", 862, 891, "Quand j'ai repris, je croyais acheter un four. Un four, des murs et "
       "une recette. Le premier samedi, j'ai changé la place des croissants."),
      ("payoff", 1467, 1485, "Trois clientes m'ont demandé si c'était toujours la même maison. "
       "J'avais acheté leurs habitudes, pas un four.")]),
    ("Embaucher un ami : la pire et la meilleure décision de ma vie, et pourquoi je le referais "
     "demain sans hésiter une seconde",
     "On s'est disputés une fois. Une seule. Elle a duré trois mois.",
     "La tension arrive en trois secondes et la fin y répond avec une règle concrète.",
     "Deux personnes de part et d'autre d'une table, la caméra alterne sur les réactions.", 81,
     [("setup", 731, 752, "Mon premier salarié, c'était mon meilleur ami. On s'est disputés une "
       "fois. Une seule. Elle a duré trois mois."),
      ("transition", 804, 811, "On ne se parlait plus que par écrit."),
      ("payoff", 1520, 1537, "On avait fixé une règle le premier jour : le vendredi, on se dit "
       "tout. C'est elle qui nous a sauvés.")]),
    ("Le loyer d'une boutique, c'est ton budget pub",
     "1 400 € par mois pour être vue de la rue.",
     "Un chiffre précis ouvre le passage et renverse une idée reçue sur les charges.",
     "L'invitée montre la vitrine du doigt, lumière du jour.", 74,
     [("single", 344, 385, "1 400 € par mois pour être vue de la rue. Quand j'ai arrêté de "
       "compter ça comme une charge et que je l'ai mis dans la colonne publicité, tout le "
       "calcul a changé. Je n'ai plus jamais acheté une annonce.")]),
]
# Montages of many short passages: (role, start, seconds, words).
STRONG_LINE = "Le banquier m'a rappelée. Six ans après."
LONG_MONTAGE = [
    ("teaser", 1386.4, 3.1, STRONG_LINE),
    ("setup", 212.0, 4.2, "J'avais préparé mon dossier pendant quatre mois."),
    ("setup", 219.6, 2.4, "Il l'a refermé sans l'ouvrir."),
    ("tension", 231.2, 3.8, "Il m'a dit : une librairie, ici ? Vous plaisantez."),
    ("tension", 402.7, 2.9, "Donc j'ai commencé dans mon garage."),
    ("proof", 418.0, 1.6, "Douze étagères."),
    ("proof", 421.3, 1.4, "Aucun chauffage."),
    ("proof", 655.9, 3.3, "Le premier mois, j'ai vendu neuf livres."),
    ("tension", 661.0, 0.8, "Neuf."),
    ("setup", 903.5, 4.6, "La deuxième année, les écoles sont venues, puis les médiathèques."),
    ("proof", 1121.8, 2.7, "On a ouvert la vraie boutique un 14 mars."),
    ("answer", 1386.4, 3.1, STRONG_LINE),
    ("reveal", 1390.2, 4.9, "Il voulait nous proposer un prêt. J'ai refermé le dossier sans l'ouvrir."),
    ("ending", 1398.0, 1.9, "Et je lui ai offert un livre."),
]
MONTAGES = [
    ("Le banquier rappelle six ans plus tard", "fin_au_debut",
     "Que lui veut le banquier, six ans après l'avoir renvoyée ?", LONG_MONTAGE),
    ("Neuf livres vendus le premier mois", "escalade",
     "Combien de temps peut-on tenir sans clients ?", LONG_MONTAGE[4:12]),
]
BRIEF = {
    "audience": "Gens de 25 à 45 ans qui pensent à reprendre un commerce",
    "niche": "Podcast sur les métiers de proximité",
    "tone": "Direct, chaleureux, sans jargon",
    "goal": "Donner envie d'écouter l'épisode entier",
    "avoid_topics": ["politique", "marques concurrentes"],
    "example_hooks": ["Personne ne m'avait prévenu pour le premier hiver."],
}


def video(index: int) -> str:
    return f"https://www.youtube.com/watch?v=local{index:06d}"


async def seed(conn: asyncpg.Connection, media: list[str]) -> None:
    counter = 0

    async def account(slug: str, *, plan: str | None = None, status: str = "active",
                      credits: int | None = None, renews: int = 19, cancel: bool = False) -> str:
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
        if credits is not None:
            balance = await conn.fetchval(
                "select coalesce(sum(delta), 0)::int from credit_ledger where user_id = $1", user)
            await conn.execute(
                "insert into credit_ledger (user_id, delta, reason) values ($1, $2, 'manual_adjustment')",
                user, credits - balance)
        return user

    async def campaign(user: str, name: str, *, days: float = 3, **brief) -> str:
        fields = {**BRIEF, **brief}
        return str(await conn.fetchval(
            """insert into campaigns (user_id, name, audience, niche, tone, goal, avoid_topics,
                                      example_hooks, created_at)
               values ($1, $2, $3, $4, $5, $6, $7, $8, $9) returning id""",
            user, name, fields["audience"], fields["niche"], fields["tone"], fields["goal"],
            fields["avoid_topics"], fields["example_hooks"], NOW - timedelta(days=days)))

    async def job(user: str, campaign_id: str, *, status: str = "completed", step: str | None = None,
                  hours: float = 5, duration: int | None = 1712, error: str | None = None,
                  message: str | None = None, clips: int = 3, series: str | None = None,
                  position: int | None = None, votes: tuple[str | None, ...] = (),
                  montages: bool = False) -> str:
        nonlocal counter
        counter += 1
        queued = NOW - timedelta(hours=hours)
        ended = status in {"completed", "failed", "canceled"}
        job_id = str(await conn.fetchval(
            """insert into jobs (user_id, campaign_id, source_url, target_clip_count, status,
                                 current_step, duration_seconds, credits_estimated,
                                 credits_charged, error_code, error_message, failed_step,
                                 queued_at, started_at, finished_at, series_id, series_position)
               values ($1, $2, $3, 3, $4, $5, $6, 1, $7, $8, $9, $10, $11, $12, $13, $14, $15)
               returning id""",
            user, campaign_id, video(counter), status, step or status, duration,
            (duration or 0) // 60 + 1 if status == "completed" else 0 if status == "failed" else None,
            error, message, step if status == "failed" else None, queued,
            None if status == "queued" else queued + timedelta(seconds=20),
            queued + timedelta(minutes=11) if ended else None, series, position))
        for idx in range(clips if status == "completed" else 0):
            title, hook, why, picture, score, segments = CLIPS[(idx + counter) % len(CLIPS)]
            shift = (counter * 37) % 150
            # The passages are written for a 29-minute video: keep them inside a shorter one.
            ratio = min(1, (duration or 1712) / 1712)
            rows = [{"role": r, "start": int((s + shift) * ratio),
                     "end": int((s + shift) * ratio) + e - s, "transcript_excerpt": x}
                    for r, s, e, x in segments]
            holds = 0.0
            if montages and idx < len(MONTAGES):
                title, structure, question, plans = MONTAGES[idx]
                hook, picture = plans[0][3], "L'invitée face caméra, étagères derrière elle."
                why = "Une seule histoire, avec une question posée dès la première phrase."
                record = {"structure": structure, "reflection": {"question": question},
                          "review": None, "plans": [
                              {"role": role, "words": [n * 10, n * 10 + 9], "label": None,
                               "hold_ms": 500 if n == 0 else 0, "out": "hard_cut", "speed": 1.0}
                              for n, (role, *_) in enumerate(plans)]}
                rows = [{"role": "setup", "start": at, "end": round(at + seconds, 2),
                         "transcript_excerpt": words, "montage": record}
                        for _, at, seconds, words in plans]
                holds = 0.5
            length = holds + sum(row["end"] - row["start"] for row in rows)
            clip = await conn.fetchval(
                """insert into clips (job_id, user_id, idx, title, hook_text, rationale,
                                      visual_summary, transcript_excerpt, start_seconds,
                                      end_seconds, segments, rendered_duration_seconds,
                                      score_total, score_breakdown, r2_key)
                   values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, $12, $13,
                           $14::jsonb, $15) returning id""",
                job_id, user, idx, title, hook, why, picture,
                " ".join(row["transcript_excerpt"] for row in rows), min(row["start"] for row in rows),
                max(row["end"] for row in rows), json.dumps(rows), length - 0.2 * (len(rows) - 1), score,
                json.dumps({"hook": score + 4, "campaign_fit": score, "payoff_strength": score - 6}),
                media[(counter + idx) % len(media)] if media else "missing.mp4")
            vote = votes[idx] if idx < len(votes) else None
            if vote:
                await conn.execute(
                    """insert into campaign_feedback (clip_id, user_id, campaign_id, kind)
                       values ($1, $2, $3, $4)""", clip, user, campaign_id, vote)
        return job_id

    await conn.execute("update plan_definitions set is_active = true, stripe_price_id = "
                       "'price_local_' || code where code = 'pro'")

    # First sign-in: a free video, no campaign yet.
    await account("new")
    # Brief written, no video yet.
    await campaign(await account("brief"), "Le comptoir, saison 2", days=0.01)
    # Free video running, delivered, and failed.
    user = await account("trial-running")
    await job(user, await campaign(user, "Le comptoir, saison 2"), status="analyzing",
              step="story_arcs", hours=0.07, duration=812)
    user = await account("trial-ready", credits=0)
    await job(user, await campaign(user, "Le comptoir, saison 2"), hours=0.4, duration=880)
    user = await account("trial-failed")
    await job(user, await campaign(user, "Le comptoir, saison 2"), status="failed", step="probe",
              hours=0.3, duration=None, error="video_too_long",
              message="Video exceeds the 15 minute plan limit.")
    # Paid accounts in trouble.
    user = await account("past-due", plan="starter", status="past_due", credits=120, renews=-2)
    await job(user, await campaign(user, "Atelier Quillivic"), hours=60)
    user = await account("ended", plan="starter", status="canceled", credits=0, renews=-9)
    await job(user, await campaign(user, "Atelier Quillivic"), hours=700)
    user = await account("no-credits", plan="starter", credits=0)
    await job(user, await campaign(user, "Atelier Quillivic"), hours=60)
    user = await account("ending", plan="starter", credits=212, cancel=True)
    await job(user, await campaign(user, "Atelier Quillivic"), hours=60)
    # Starter with one video of each outcome.
    user = await account("starter", plan="starter", credits=236)
    mixed = await campaign(user, "Le comptoir, saison 2", days=9)
    await job(user, mixed, hours=70, votes=("good", None, "bad"))
    await job(user, mixed, status="failed", step="download", hours=26, duration=None,
              error="download_failed")
    await job(user, mixed, hours=3, votes=("good",))
    await job(user, mixed, status="rendering", step="render", hours=0.15)
    # Montages of 14 and 8 passages next to a clip made before they existed.
    user = await account("montage", plan="starter", credits=236)
    edited = await campaign(user, "Librairies de quartier", days=2)
    await job(user, edited, hours=2, montages=True)
    await job(user, edited, status="analyzing", step="montage_check", hours=0.1)
    # Pro: many campaigns, many clips, series, long names.
    user = await account("pro", plan="pro", credits=1246)
    big = await campaign(user, "Arrière-boutique, saison 4", days=30)
    for n in range(24):
        await job(user, big, hours=30 + n * 22, votes=("good", None, "bad" if n % 4 == 0 else None))
    long_name = await campaign(
        user, "Lancement de la formation « Zéro découvert » avec Maximilien-Alexandre Vandenbro",
        days=6)
    await job(user, long_name, hours=90)
    series = str(await conn.fetchval(
        "insert into clip_series (user_id, campaign_id, created_at) values ($1, $2, $3) "
        "returning id", user, big, NOW - timedelta(hours=1)))
    await job(user, big, hours=1, series=series, position=0)
    await job(user, big, hours=1, series=series, position=1, status="failed", step="download",
              duration=None, error="download_failed")
    await job(user, big, hours=1, series=series, position=2, status="transcribing",
              step="transcribe")
    await job(user, big, hours=1, series=series, position=3, status="queued", duration=None)
    for n, name in enumerate(["Lives du mardi", "Islande en van", "Bô", "Best-of Twitch de Nolwa",
                              "Petit budget, grand voyage", "Épisodes bonus", "Cuisine d'Itziar",
                              "Pitch de rentrée", "Vestiaire", "Notes de chantier"]):
        extra = await campaign(user, name, days=40 + n * 5, goal="" if n % 3 else BRIEF["goal"])
        if n % 4:
            await job(user, extra, hours=900 + n * 40, clips=2)
    # Everyone has picked a theme, except the first sign-in: /app asks it there.
    await conn.execute("update profiles set app_theme = 'montage' where email not like 'new@%'")
