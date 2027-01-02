"""Winning a client: somebody to convince, a clip of their own video, the messages for them.

Nothing is sent from here. The account copies a message, sends it by hand, and says what came of
it; the list then says whose turn it is.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import asyncpg

from ..schemas import JobCreate, ProspectChange, ProspectOut, SenderIn
from . import jobs as jobs_svc

LETTERS_PER_DAY = 40  # asked by one account: each one is a question to a paid model
LETTERS_PER_DAY_OF_ALL = 200  # by everybody together: what a day may cost, whoever comes
REMIND_AFTER = timedelta(days=3)
LONGEST_KEY = 200  # what the base accepts for one person (prospects_key_length)
# Where a second message can follow the first without an answer. Instagram, TikTok and LinkedIn
# let a stranger write once.
OPEN_ROADS = frozenset({"discord", "x", "email", "other"})

# What the editor reads as the goal of the campaign: this clip is a present, and a proof.
GOAL = (
    "Ce clip sera offert à la personne qui a fait la vidéo, pour lui donner envie d'en avoir "
    "d'autres. Choisis un moment qu'elle serait fière de publier elle-même aujourd'hui. Jamais un "
    "moment où elle se ridiculise malgré elle, où elle va mal, où elle s'en prend à quelqu'un, ni "
    "un passage qui pourrait lui attirer des ennuis."
)

_HOSTS = {
    "instagram.com": "instagram",
    "tiktok.com": "tiktok",
    "linkedin.com": "linkedin",
    "x.com": "x",
    "twitter.com": "x",
    "discord.com": "discord",
    "discord.gg": "discord",
    "youtube.com": "email",  # nobody can be written to on YouTube: their address is in "About"
}
# Sites where the address of somebody opens with their name, and how far it goes when it does not.
# Anywhere else the whole address counts: one person twice is better than two taken for one.
_NAME_ENDS_AT: dict[str, dict[str, int]] = {
    "instagram.com": {"stories": 2},
    "tiktok.com": {"t": 2},
    "linkedin.com": {"in": 2, "company": 2, "school": 2},
    "x.com": {},
    "twitter.com": {},
    "discord.com": {"users": 2, "invite": 2},
    "discord.gg": {},
    "youtube.com": {"channel": 2, "c": 2, "user": 2},
    "twitch.tv": {},
    "kick.com": {},
    "threads.net": {},
    "threads.com": {},
    "snapchat.com": {"add": 2},
    "facebook.com": {"pg": 2, "groups": 2, "people": 3},
    "spotify.com": {"show": 2, "artist": 2, "user": 2},
}
# One thing they posted: it does not say whose it is.
_A_POST = {
    "youtube.com": {"watch", "shorts", "live", "embed", "playlist"},
    "instagram.com": {"p", "reel", "reels", "tv"},
    "twitch.tv": {"videos"},
    "spotify.com": {"episode", "track", "album", "playlist"},
    "facebook.com": {"watch", "reel", "share", "photo", "story.php", "permalink.php"},
}
_EMAIL = re.compile(r"[^\s@/]+@[^\s@/]+\.[a-z]{2,}", re.I)
_SHOWN = (
    "id, job_id, clip_id, profile, name, close, alone, true_thing, network, address, state, "
    "sent_at, sent_count, remind_on"
)


# A message that goes keeps nothing of what it said. Its line stays, tied to nobody: the day's
# count and what it cost must not come back to zero because its account erased it.
_EMPTIED = """
    update prospect_letters
       set prospect_id = null, clip_id = null, version = null, status = 'failed',
           letters = '[]', wish = '', answer = ''
     where prospect_id = $1 and user_id = $2
"""


class ProspectError(Exception):
    def __init__(self, code: str, message: str, **more: str) -> None:
        super().__init__(message)
        self.detail = {"code": code, "message": message, **more}


def profile_of(said: str) -> tuple[str, str, str]:
    """The address of a profile, what makes two of them the same person, and where to write."""
    said = said.strip()
    unknown = ProspectError("unknown_profile", "Paste the link of their profile, or their e-mail.")
    if _EMAIL.fullmatch(said):
        if len(said) > LONGEST_KEY:
            raise unknown
        return said, said.casefold(), "email"
    try:
        parsed = urlparse(said if "://" in said else f"https://{said}")
        host = (parsed.hostname or "").removeprefix("www.").removeprefix("m.").casefold()
    except ValueError:  # brackets that hold no address
        raise unknown from None
    path = [part for part in parsed.path.split("/") if part]
    if path and path[0].startswith("intl-"):  # Spotify: the language of the page
        path = path[1:]
    if parsed.scheme not in ("http", "https") or "." not in host or parsed.username or not path:
        raise unknown
    site = ".".join(host.split(".")[-2:])
    if host == "youtu.be" or path[0].casefold() in _A_POST.get(site, ()):
        raise ProspectError("profile_is_a_video", "This is a video. Paste the link of the channel.")
    # What follows the name (a tab, a post, who shared it) does not make another person.
    names = _NAME_ENDS_AT.get(site)
    who = "/".join(path if names is None else path[: names.get(path[0].casefold(), 1)])
    if site == "facebook.com" and who.casefold() == "profile.php":
        number = parse_qs(parsed.query).get("id", [""])[0]
        if not number.isdecimal():
            raise unknown
        who = f"{who}?id={number}"
    network = _HOSTS.get(host) or _HOSTS.get(site) or "other"
    key = f"{host}/{who}".casefold().replace("twitter.com", "x.com")
    if len(key) > LONGEST_KEY:
        raise unknown
    return f"https://{host}/{who}", key, network


async def _clip_of(conn: asyncpg.Connection, *, user_id: str, video: str) -> str:
    """The clip of this video: made now, or already made for this account."""
    source = jobs_svc.address_of_video(video)
    made = await jobs_svc.already_made(conn, user_id, source) or await jobs_svc.create_job(
        conn,
        user_id=user_id,
        payload=JobCreate(source_url=source, target_clip_count=1),
        goal=GOAL,
        in_line=True,
        once=True,
    )
    return str(made.id)


async def add(conn: asyncpg.Connection, *, user_id: str, profile: str, video: str) -> ProspectOut:
    """A new person, and the clip of their video."""
    address, key, network = profile_of(profile)
    known = await conn.fetchval(
        "select id from prospects where user_id = $1 and profile_key = $2", user_id, key
    )
    if known:
        raise ProspectError(
            "already_yours", "This person is already in your list.", prospect_id=str(known)
        )
    job_id = await _clip_of(conn, user_id=user_id, video=video)
    row = await conn.fetchrow(
        f"""
        insert into prospects (user_id, job_id, profile, profile_key, network, close)
        values ($1, $2, $3, $4, $5, $6)
        on conflict (user_id, profile_key) do update set updated_at = now()
        returning {_SHOWN}
        """,
        user_id,
        job_id,
        address,
        key,
        network,
        network != "linkedin",
    )
    return _shown(row)


async def another_video(
    conn: asyncpg.Connection, *, user_id: str, prospect_id: str, video: str
) -> ProspectOut | None:
    """The first video gave nothing, or another one says more about them. What was written about
    the first clip and never left goes with it; what waits is written from the new one."""
    mine = await conn.fetchval(
        "select true from prospects where id = $1 and user_id = $2", prospect_id, user_id
    )
    if not mine:
        return None
    job_id = await _clip_of(conn, user_id=user_id, video=video)
    async with conn.transaction():
        await conn.execute(
            _EMPTIED + " and sent_at is null and status in ('ready', 'failed')",
            prospect_id, user_id,
        )
        row = await conn.fetchrow(
            f"""update prospects set job_id = $3, clip_id = null, updated_at = now()
                 where id = $1 and user_id = $2 returning {_SHOWN}""",
            prospect_id, user_id, job_id,
        )
    return _shown(row) if row else None


async def change(
    conn: asyncpg.Connection, *, user_id: str, prospect_id: str, payload: ProspectChange
) -> ProspectOut | None:
    row = await conn.fetchrow(
        f"""
        update prospects set
          name = coalesce($3, name),
          close = coalesce($4, close),
          true_thing = coalesce($5, true_thing),
          network = coalesce($6, network),
          state = coalesce($7, state),
          remind_on = case when $7 is null then remind_on end,
          alone = coalesce($8, alone),
          clip_id = coalesce(
            (select c.id from clips c where c.id = $9 and c.job_id = prospects.job_id), clip_id),
          address = coalesce($10, address),
          updated_at = now()
        where id = $1 and user_id = $2
        returning {_SHOWN}
        """,
        prospect_id,
        user_id,
        payload.name,
        payload.close,
        payload.true_thing,
        payload.network,
        payload.state,
        payload.alone,
        payload.clip_id,
        payload.address,
    )
    return _shown(row) if row else None


async def sent(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    prospect_id: str,
    network: str,
    today: date,
    letter_id: str | None = None,
    at: int = 0,
) -> ProspectOut | None:
    """The account says that a message left. When a second one may follow, the day it is due.

    The message is marked: the next one is written knowing what this person already read. A first
    message brought the version its account uses that day, whichever it had been written about.
    Said twice of the same message (an answer lost on the way, a second press), it left once."""
    remind = today + REMIND_AFTER if network in OPEN_ROADS else None
    async with conn.transaction():
        if letter_id:
            marked = await conn.fetchval(
                """update prospect_letters l
                      set letters = jsonb_set(letters, array[$4::text, 'sent'], 'true'::jsonb),
                          sent_at = now(),
                          version = case when kind = 'first' then coalesce(
                              (select c.chosen_version from clips c where c.id = l.clip_id), version
                          ) else version end
                    where id = $1 and prospect_id = $2 and user_id = $3 and status = 'ready'
                      and sent_at is null and jsonb_array_length(letters) > $5
                returning true""",
                letter_id, prospect_id, user_id, str(at), at,
            )
            known = None if marked else await conn.fetchrow(
                f"""select {_SHOWN} from prospects p
                     where id = $1 and user_id = $2
                       and exists (select 1 from prospect_letters l
                                    where l.id = $3 and l.prospect_id = p.id
                                      and l.sent_at is not null)""",
                prospect_id, user_id, letter_id,
            )
            if known:
                return _shown(known)
        row = await conn.fetchrow(
            f"""
            update prospects set
              state = case when state = 'yes' then 'yes' else 'sent' end,
              network = $3, sent_at = now(), sent_count = least(sent_count + 1, 99),
              remind_on = case when sent_count = 0 then $4::date end,
              updated_at = now()
            where id = $1 and user_id = $2
            returning {_SHOWN}
            """,
            prospect_id,
            user_id,
            network,
            remind,
        )
    return _shown(row) if row else None


async def not_sent(
    conn: asyncpg.Connection, *, user_id: str, prospect_id: str, letter_id: str
) -> ProspectOut | None:
    """The last message had not left after all: back to where the account was before saying so."""
    async with conn.transaction():
        taken_back = await conn.fetchval(
            """update prospect_letters
                  set letters = (
                        select jsonb_agg(one - 'sent' order by at)
                          from jsonb_array_elements(letters) with ordinality as x(one, at)),
                      sent_at = null
                where id = $1 and prospect_id = $2 and user_id = $3 and sent_at is not null
            returning id""",
            letter_id, prospect_id, user_id,
        )
        row = await conn.fetchrow(
            f"""
            update prospects set
              sent_count = greatest(sent_count - 1, 0),
              state = case when state = 'sent' and sent_count <= 1 then 'open' else state end,
              sent_at = case when sent_count <= 1 then null else sent_at end,
              remind_on = null,
              updated_at = now()
            where id = $1 and user_id = $2 and $3::uuid is not null
            returning {_SHOWN}
            """,
            prospect_id, user_id, taken_back,
        )
    return _shown(row) if row else None


async def forget(conn: asyncpg.Connection, *, user_id: str, prospect_id: str) -> bool:
    """The person leaves the list with what was written to them. The video and its clip stay."""
    async with conn.transaction():
        await conn.execute(_EMPTIED, prospect_id, user_id)
        return bool(
            await conn.fetchval(
                "delete from prospects where id = $1 and user_id = $2 returning id",
                prospect_id,
                user_id,
            )
        )


async def introduce(conn: asyncpg.Connection, *, user_id: str, payload: SenderIn) -> None:
    await conn.execute(
        """
        insert into prospect_senders (user_id, name, does, offers) values ($1, $2, $3, $4)
        on conflict (user_id) do update
          set name = excluded.name, does = excluded.does, offers = excluded.offers,
              updated_at = now()
        """,
        user_id,
        payload.name,
        payload.does,
        payload.offers,
    )


async def ask_letter(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    prospect_id: str,
    kind: str,
    network: str,
    wish: str = "",
    answer: str = "",
) -> str | None:
    """A message to write: the worker takes it as soon as the clip is there."""
    if kind == "reply" and not answer:
        raise ProspectError("answer_missing", "Paste what they answered.")
    async with conn.transaction():
        await conn.execute(
            "select pg_advisory_xact_lock(hashtext($1))", f"prospect-letters:{user_id}"
        )
        if not await conn.fetchval(
            "select true from prospect_senders where user_id = $1", user_id
        ):
            raise ProspectError("who_are_you", "Say who is writing first.")
        asked, of_all = await conn.fetchrow(
            """select count(*) filter (where user_id = $1), count(*) from prospect_letters
                where asked_at > now() - interval '24 hours'""",
            user_id,
        )
        if asked >= LETTERS_PER_DAY:
            raise ProspectError(
                "too_many_letters", f"{LETTERS_PER_DAY} messages a day at most. Come back tomorrow."
            )
        if of_all >= LETTERS_PER_DAY_OF_ALL:
            raise ProspectError("letters_full", "No more messages today. Come back tomorrow.")
        # Asked again before it is written: only the last thing asked is worth writing.
        waiting = await conn.fetchval(
            """
            update prospect_letters set kind = $3, network = $4, wish = $5, answer = $6
             where user_id = $1 and prospect_id = $2 and status = 'waiting'
            returning id
            """,
            user_id, prospect_id, kind, network, wish, answer,
        )
        made = waiting or await conn.fetchval(
            """
            insert into prospect_letters (prospect_id, user_id, kind, network, wish, answer)
            select id, user_id, $3, $4, $5, $6 from prospects where id = $2 and user_id = $1
            returning id
            """,
            user_id, prospect_id, kind, network, wish, answer,
        )
    return str(made) if made else None


async def edit_letter(
    conn: asyncpg.Connection, *, user_id: str, letter_id: str, at: int, text: str, subject: str
) -> bool:
    """What the account wrote over a message. It is what they will send, and what is kept."""
    said: dict[str, Any] = {"text": text, "subject": subject, "edited": True}
    return bool(
        await conn.fetchval(
            """
            update prospect_letters
               set letters = jsonb_set(letters, array[$3::text], (letters -> $5::int) || $4::jsonb)
             where id = $1 and user_id = $2 and status = 'ready'
               and jsonb_array_length(letters) > $5
            returning id
            """,
            letter_id,
            user_id,
            str(at),
            json.dumps(said, ensure_ascii=False),
            at,
        )
    )


def _shown(row: asyncpg.Record) -> ProspectOut:
    return ProspectOut(
        id=str(row["id"]),
        job_id=str(row["job_id"]) if row["job_id"] else None,
        profile=row["profile"],
        name=row["name"],
        close=row["close"],
        alone=row["alone"],
        true_thing=row["true_thing"],
        clip_id=str(row["clip_id"]) if row["clip_id"] else None,
        network=row["network"],
        address=row["address"],
        state=row["state"],
        sent_at=row["sent_at"],
        sent_count=row["sent_count"],
        remind_on=row["remind_on"],
    )
