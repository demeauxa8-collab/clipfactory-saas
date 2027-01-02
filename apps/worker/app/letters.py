"""The e-mail that says a video is over, for somebody who closed the page while it was made.

The page promises that the work goes on without them: this is what calls them back. The site says
when somebody is looking at their space (profiles.here_at). A letter leaves a few minutes after a
video ended, if nobody has come since. It tells everything that ended in their absence, and none
follows before they came back.

The free plan of the sender counts these letters with the links people sign in with: a ceiling for
the day (UTC, as they count it) keeps room for those, which matter more.
"""

from __future__ import annotations

import asyncio
import base64
import html
import re
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime

import asyncpg
import httpx
import structlog

from . import analytics, storage
from .settings import Settings

log = structlog.get_logger()

ADDRESS = "https://api.resend.com/emails"
SENT = "letter_sent"
LOOK_EVERY_SECONDS = 30.0
# After a refusal or an outage: nothing here is worth insisting.
REST_SECONDS = 600.0
# Whoever watches the end says so within a minute.
LEFT_ALONE = "3 minutes"
# After a night, a letter would tell old news.
STILL_NEWS = "12 hours"
TITLE_LENGTH = 90
TITLE_IN_SUBJECT = 60
# Side by side, and still readable on a phone. The width of the row for one, two or three.
STILLS = 3
ROW_WIDTHS = (200, 300, 432)

# The account that has waited longest. Written down before the letter leaves: a crash loses one
# letter, it never sends two.
CLAIM_SQL = """
    with away as (
        select p.user_id, p.written_at
          from profiles p
         where p.letters and p.email <> ''
           and (p.written_at is null or p.written_at < p.here_at)
           and ($1::text[] is null or p.user_id::text = any($1))
           and exists (
             select 1 from jobs j
              where j.user_id = p.user_id and j.status in ('completed', 'failed')
                and j.finished_at > p.here_at
                and j.finished_at < now() - $2::text::interval
                and j.finished_at > now() - $3::text::interval)
         order by p.here_at
         limit 1
         for update of p skip locked
    )
    update profiles p set written_at = now()
      from away where p.user_id = away.user_id
    returning p.user_id::text, p.email, coalesce(p.language, 'fr') as language, p.here_at,
              away.written_at as before
"""
# Only what ended since their last visit: they have seen the rest.
ENDED_SQL = """
    select id::text, coalesce(source_title, '') as title, error_code
      from jobs
     where user_id = $1::uuid and status in ('completed', 'failed') and finished_at > $2
     order by finished_at
"""
CLIPS_SQL = """
    select job_id::text, id::text, coalesce(hook_text, title, '') as says, r2_key
      from clips where job_id = any($1::uuid[]) order by idx
"""
RUNNING_SQL = """
    select count(*)::int from jobs
     where user_id = $1::uuid and status not in ('completed', 'failed', 'canceled')
"""
SENT_TODAY_SQL = """
    select count(*)::int from analytics_events
     where event_name = $1 and source = 'worker'
       and created_at >= date_trunc('day', now() at time zone 'utc') at time zone 'utc'
"""


@dataclass(frozen=True)
class Clip:
    id: str
    says: str  # what is written at its top
    film: str = ""  # where it is stored; its still is beside it
    still: bytes | None = None


@dataclass(frozen=True)
class Video:
    id: str
    title: str
    clips: list[Clip]
    failed: str | None = None  # jobs.error_code


@dataclass(frozen=True)
class Letter:
    subject: str
    html: str
    text: str
    stills: tuple[bytes, ...] = ()  # the page calls them clip-1, clip-2…


@dataclass(frozen=True)
class _Words:
    ready_one: str
    ready_many: str
    nothing: str
    nothing_in: str
    nothing_many: str
    not_counted: str
    reasons: dict[str, str]  # by code, as the page of the video says them
    no_name: str
    quoted: str
    colon: str
    clips_one: str
    clips_many: str
    no_clip: str
    running_one: str
    running_many: str
    watch_one: str
    watch_many: str
    what_next: str
    stop: str
    settings: str


WORDS = {
    "fr": _Words(
        ready_one="Ton clip est prêt",
        ready_many="Tes {n} clips sont prêts",
        nothing="Ta vidéo n'a pas donné de clip",
        nothing_in="Aucun clip dans « {title} »",
        nothing_many="Tes vidéos n'ont pas donné de clip",
        not_counted="Rien ne t'a été décompté.",
        reasons={
            "no_clips_selected": "Aucun moment assez fort dans cette vidéo.",
            "no_speech": "Personne ne parle dans cette vidéo.",
            "video_too_long": "Cette vidéo est trop longue.",
            "video_not_finished": "Cette vidéo est en direct, ou pas encore sortie.",
            "download_failed": "La vidéo n'a pas pu être récupérée.",
            "source_blocked": "On n'a pas réussi à récupérer la vidéo.",
            "probe_failed": "La vidéo n'a pas pu être lue.",
            "video_too_heavy": "Cette vidéo demande trop d'analyse.",
            "render_qc_failed": "Le montage n'a pas passé nos contrôles de qualité.",
            "provider_unavailable": "Notre service d'analyse était en panne.",
            "network_unavailable": "Notre connexion a été coupée.",
            "insufficient_credits": "Tu n'avais plus de clips pour cette vidéo.",
            "no_active_subscription": "Aucun plan actif au moment de l'analyse.",
            "generic": "L'analyse s'est arrêtée avant la fin.",
        },
        no_name="Ta vidéo",
        quoted="« {said} »",
        colon=" :",
        clips_one="1 clip",
        clips_many="{n} clips",
        no_clip="aucun clip.",
        running_one="Une autre vidéo est encore en cours.",
        running_many="{n} autres vidéos sont encore en cours.",
        watch_one="Regarder mon clip",
        watch_many="Regarder mes clips",
        what_next="Voir quoi faire",
        stop="On t'écrit parce que tu avais quitté le site avant la fin.",
        settings="Ne plus en recevoir",
    ),
    "en": _Words(
        ready_one="Your clip is ready",
        ready_many="Your {n} clips are ready",
        nothing="Your video gave no clip",
        nothing_in="No clip in “{title}”",
        nothing_many="Your videos gave no clip",
        not_counted="Nothing was counted.",
        reasons={
            "no_clips_selected": "No moment strong enough in this video.",
            "no_speech": "Nobody speaks in this video.",
            "video_too_long": "This video is too long.",
            "video_not_finished": "This video is live, or not out yet.",
            "download_failed": "The video could not be fetched.",
            "source_blocked": "We could not fetch the video.",
            "probe_failed": "The video could not be read.",
            "video_too_heavy": "This video takes too much analysis.",
            "render_qc_failed": "The edit did not pass our quality checks.",
            "provider_unavailable": "Our analysis service was down.",
            "network_unavailable": "Our connection was cut.",
            "insufficient_credits": "You had no clips left for this video.",
            "no_active_subscription": "No active plan when the analysis started.",
            "generic": "The analysis stopped before the end.",
        },
        no_name="Your video",
        quoted="“{said}”",
        colon=":",
        clips_one="1 clip",
        clips_many="{n} clips",
        no_clip="no clip.",
        running_one="Another video is still being made.",
        running_many="{n} other videos are still being made.",
        watch_one="Watch my clip",
        watch_many="Watch my clips",
        what_next="See what to do",
        stop="We write because you had left the site before the end.",
        settings="Stop these e-mails",
    ),
}


def _shortened(said: str, length: int = TITLE_LENGTH) -> str:
    said = " ".join(said.split())
    if len(said) <= length:
        return said
    # Between two words, unless it is one endless word.
    kept, _, cut = said[:length].rpartition(" ")
    return (kept or cut[:-1]).rstrip(" ,.;:!?-") + "…"


def _escaped(said: str) -> str:
    """For the page of the letter: a French sign never begins a line."""
    return html.escape(re.sub(r" (?=[»:;!?%€])|(?<=«) ", "\u00a0", said))


def compose(videos: list[Video], *, running: int, language: str, site: str) -> Letter:
    """What ended while they were away. Titles are other people's words: shown, never obeyed."""
    words = WORDS.get(language, WORDS["fr"])
    clips = [clip for video in videos for clip in video.clips]
    title = _shortened(videos[0].title, TITLE_IN_SUBJECT)
    if clips:
        one = len(clips) == 1
        subject = words.ready_one if one else words.ready_many.format(n=len(clips))
        action = words.watch_one if one else words.watch_many
    else:
        subject = words.nothing_many
        if len(videos) == 1:
            subject = words.nothing_in.format(title=title) if title else words.nothing
        action = words.what_next

    def reason(video: Video) -> str:
        return words.reasons.get(video.failed or "", words.reasons["generic"])

    def result(video: Video) -> str:
        if not video.clips:
            return f"{words.no_clip} {reason(video)}"
        count = len(video.clips)
        return words.clips_one if count == 1 else words.clips_many.format(n=count)

    def quoted(clip: Clip) -> str:
        return words.quoted.format(said=_shortened(clip.says)) if clip.says.strip() else ""

    # One video: its page, and what each clip says. Several: the list, the newest first there.
    lead = "" if clips else words.not_counted
    if len(videos) == 1:
        page = f"{site}/app/jobs/{videos[0].id}"
        said = [quoted(clip) for clip in clips]
        # The subject of a video without a clip has its name.
        names = [_shortened(videos[0].title)] if clips else []
        lead = lead and f"{reason(videos[0])} {lead}"
    else:
        page, said = f"{site}/app", []
        names = [
            f"{_shortened(video.title) or words.no_name}{words.colon} {result(video)}"
            for video in videos
        ]
    still_made = ""
    if running:
        still_made = words.running_one if running == 1 else words.running_many.format(n=running)
    settings = f"{site}/app/billing#e-mails"

    text = "\n\n".join(filter(None, [
        subject,
        *("\n".join(filter(None, lines)) for lines in (names, said, [lead])),
        f"{action}{words.colon} {page}",
        # After what there is to do now: said before, it would sound like a reason to wait.
        still_made,
        f"{words.stop} {words.settings}{words.colon} {settings}",
    ]))

    def lines(style: str, *shown: str) -> str:
        kept = [_escaped(line) for line in shown if line]
        return f'<p style="{style}">{"<br>".join(kept)}</p>\n' if kept else ""

    # The clips themselves, when their stills are there: what they say is on them.
    seen = [clip for clip in clips if clip.still][:STILLS]
    wide = ROW_WIDTHS[len(seen) - 1]
    pictures = _GAP.join(_STILL.format(
        page=html.escape(f"{site}/app/clips/{clip.id}"), n=n, says=html.escape(quoted(clip)),
        width=(wide - 8 * (len(seen) - 1)) // len(seen),
    ) for n, clip in enumerate(seen, start=1))
    return Letter(subject, _PAGE.format(
        # What a mailbox shows beside the subject, before the letter is opened.
        peek=html.escape(" ".join(filter(None, [*names, *said, lead]))),
        subject=_escaped(subject),
        names=lines(_QUIET if len(videos) == 1 else _BODY, *names),
        shown=_ROW.format(width=wide, pictures=pictures) if seen else lines(_SAID, *said),
        lead=lines(_BODY, lead), still_made=lines(_QUIET, still_made),
        page=html.escape(page), action=html.escape(action), stop=html.escape(words.stop),
        settings=html.escape(settings), settings_name=html.escape(words.settings),
    ), text, tuple(clip.still for clip in seen if clip.still))


_BODY = "font-size:16px;line-height:1.55;margin:0 0 20px;word-break:break-word"
_QUIET = "font-size:15px;line-height:1.5;margin:0 0 20px;color:#596069;word-break:break-word"
_SAID = "font-size:17px;line-height:1.6;font-weight:600;margin:0 0 20px;word-break:break-word"
# A table with its widths written twice is the only row every mailbox draws.
_ROW = """\
<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="{width}" \
style="width:100%;max-width:{width}px;table-layout:fixed;margin:0 0 24px">\
<tr>{pictures}</tr></table>
"""
_GAP = '<td width="8"></td>'
_STILL = """\
<td valign="top"><a href="{page}" style="color:#0f1216;text-decoration:none">\
<img src="cid:clip-{n}" alt="{says}" width="{width}" style="display:block;width:100%;height:auto;\
border:0;border-radius:12px;background:#f1f3f6;font-size:14px;line-height:1.4"></a></td>"""
# The colours and the button of the site.
_PAGE = """\
<div style="display:none;max-height:0;overflow:hidden">{peek}</div>
<div style="background:#ffffff"><div style="font-family:-apple-system,BlinkMacSystemFont,\
'Segoe UI',Helvetica,Arial,sans-serif;max-width:480px;margin:0 auto;padding:32px 24px;\
color:#0f1216">
<p style="font-size:15px;font-weight:600;margin:0 0 24px">ClipFactory</p>
<h1 style="font-size:24px;line-height:1.25;letter-spacing:-0.02em;margin:0 0 8px">{subject}</h1>
{names}{shown}{lead}<p style="margin:4px 0 32px"><a href="{page}" style="display:inline-block;\
background:#0071e3;color:#ffffff;text-decoration:none;font-weight:600;font-size:16px;\
padding:12px 24px;border-radius:999px">{action}</a></p>
{still_made}<p style="font-size:13px;line-height:1.5;color:#596069;margin:0">{stop} \
<a href="{settings}" style="color:#596069">{settings_name}</a>.</p>
</div></div>"""


async def send(settings: Settings, to: str, letter: Letter, *, once: str) -> str:
    """"sent", "refused" (asking again would not help) or "later"."""
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            answer = await client.post(
                ADDRESS,
                headers={
                    "Authorization": f"Bearer {settings.resend_api_key}",
                    "Idempotency-Key": once,
                    "User-Agent": "clipfactory-worker",
                },
                json={
                    "from": settings.letters_from, "to": [to], "subject": letter.subject,
                    "html": letter.html, "text": letter.text,
                }
                | ({"reply_to": settings.letters_reply_to} if settings.letters_reply_to else {})
                | ({"attachments": _attached(letter.stills)} if letter.stills else {}),
            )
    except httpx.HTTPError as exc:
        log.warning("letters.unreachable", error_type=type(exc).__name__)
        return "later"
    # 409: the same letter already left, and what it says has changed since.
    if answer.is_success or answer.status_code == 409:
        return "sent"
    log.warning("letters.refused", status=answer.status_code)
    # 401 and 403: our key, not this person. 429: the ceiling of the day, or of the second.
    ours = answer.status_code in (401, 403, 429) or answer.status_code >= 500
    return "later" if ours else "refused"


def _attached(stills: tuple[bytes, ...]) -> list[dict[str, str]]:
    return [
        {"content": base64.b64encode(still).decode(), "content_type": "image/jpeg",
         "filename": f"clip-{n}.jpg", "content_id": f"clip-{n}"}
        for n, still in enumerate(stills, start=1)
    ]


async def _with_stills(videos: list[Video]) -> list[Video]:
    """The first clips, with the picture that stands for them in the app."""
    async def still(film: str) -> bytes | None:
        try:
            return await asyncio.to_thread(storage.fetch, film.removesuffix(".mp4") + ".jpg")
        except Exception as exc:  # the letter leaves without it
            log.warning("letters.no_still", error_type=type(exc).__name__)
            return None

    first = [clip.id for video in videos for clip in video.clips][:STILLS]
    return [
        replace(video, clips=[
            replace(clip, still=await still(clip.film)) if clip.id in first else clip
            for clip in video.clips
        ])
        for video in videos
    ]


async def write_one(pool: asyncpg.Pool, settings: Settings) -> str:
    """One letter, if somebody waits for one: "sent", "refused", "later", or "nobody"."""
    accounts = settings.accounts_written_to
    async with pool.acquire() as conn:
        if await conn.fetchval(SENT_TODAY_SQL, SENT) >= settings.letters_per_day:
            return "nobody"
        person = await conn.fetchrow(CLAIM_SQL, accounts, LEFT_ALONE, STILL_NEWS)
        if person is None:
            return "nobody"
        ended = await conn.fetch(ENDED_SQL, person["user_id"], person["here_at"])
        clips = await conn.fetch(CLIPS_SQL, [row["id"] for row in ended])
        running = await conn.fetchval(RUNNING_SQL, person["user_id"])
    videos = await _with_stills([
        Video(row["id"], row["title"], [
            Clip(clip["id"], clip["says"], clip["r2_key"])
            for clip in clips if clip["job_id"] == row["id"]
        ], row["error_code"])
        for row in ended
    ])
    letter = compose(videos, running=running, language=person["language"], site=settings.site_url)
    here: datetime = person["here_at"]
    outcome = await send(
        settings, person["email"], letter, once=f"over/{person['user_id']}/{int(here.timestamp())}"
    )
    if outcome == "later":
        async with pool.acquire() as conn:
            await conn.execute(
                "update profiles set written_at = $2 where user_id = $1::uuid",
                person["user_id"], person["before"],
            )
    elif outcome == "sent":
        # Counted here, and read back to know what a letter is worth: who came, and when.
        await analytics.track(
            pool, event_name=SENT, user_id=person["user_id"],
            properties={"videos": len(videos), "clips": sum(len(v.clips) for v in videos)},
        )
    log.info("letters.one", outcome=outcome, videos=len(videos))
    return outcome


async def keep_posting(pool: asyncpg.Pool, settings: Settings, stop: asyncio.Event) -> None:
    """Beside the videos, for as long as the worker lives. A letter never stops one."""
    log.info("letters.ready", per_day=settings.letters_per_day)
    while not stop.is_set():
        try:
            outcome = await write_one(pool, settings)
        except (asyncpg.UndefinedColumnError, asyncpg.UndefinedTableError):
            log.warning("letters.no_column")  # installed ahead of its migration
            outcome = "later"
        except Exception as exc:
            log.warning("letters.error", error_type=type(exc).__name__)
            outcome = "later"
        rest = {"sent": 1.0, "refused": 1.0, "later": REST_SECONDS}.get(outcome, LOOK_EVERY_SECONDS)
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), rest)

