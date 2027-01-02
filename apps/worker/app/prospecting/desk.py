"""The desk where messages are written, beside the videos.

The site asks for a message and leaves it here, waiting (`prospect_letters`). It is taken as soon
as the clip it speaks of exists and the account said who is writing. One is written at a time: it
is a few questions to a model, and never holds a video back.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import asyncpg
import structlog

from ..pipeline.asr_languages import whisper_language
from ..pipeline.v4.asking import trusted
from ..providers.base import LLMProvider
from ..safety import sanitize_text
from ..settings import Settings
from .case import (
    AROUND_CHARS,
    OTHERS_WRITTEN,
    Case,
    Cut,
    Passage,
    Person,
    Sender,
    brings_the_other,
)
from .flaws import words
from .letter import Letter, write

log = structlog.get_logger()

LOOK_EVERY = 4.0  # seconds: somebody is in front of the page
AFTER_A_FAILURE = 45.0
TRIES = 3
KEPT, KEPT_BYTES = 8, 12_000  # messages of one answer; the base refuses a row over 20,000 bytes
EFFORT, MAX_TOKENS = "medium", 12_000
FACTS = 4  # known of the person, with a source
OTHERS = 2  # other clips of the same video a message may speak of
AROUND_SECONDS = 40.0
THREAD_CHARS = 2400  # of the conversation, from its end
SAME_PLACE = 4.0  # seconds in common from which a clip plays a moment the editor described
SCENES = 2  # of those moments, told to the writer
HEARD_TWICE = 0.3  # share of a passage from which the clip already plays it
ENOUGH_WORDS = 6  # of a passage, to say what happens there
PASSAGE_CHARS = 1200
_FRENCH = frozenset("le la les et que je tu est pas un une".split())
_ENGLISH = frozenset("the and you i is it to of that a".split())
_LABEL = re.compile(r"\bU\d{4}\b\s*:?\s*")  # how the editor calls a sentence of the video

# A try that came to no end, three times: the machine stopped, or the base did not answer.
_TAKE_SQL = """
    with lost as (
      update prospect_letters set status = 'failed'
       where status = 'writing' and tries >= $1 and claimed_at < now() - interval '10 minutes')
    update prospect_letters set status = 'writing', claimed_at = now(), tries = tries + 1
     where id = (
       select l.id
         from prospect_letters l
         join prospects p on p.id = l.prospect_id
         join prospect_senders s on s.user_id = l.user_id
         join jobs j on j.id = p.job_id
        where (l.status = 'waiting'
               or (l.status = 'writing' and l.tries < $1
                   and l.claimed_at < now() - interval '10 minutes'))
          and j.status in ('completed', 'failed')
          and exists (select 1 from clips c where c.job_id = j.id)
        order by l.asked_at
        for update of l skip locked
        limit 1)
    returning id, prospect_id, kind, network, wish, answer, tries
"""
_CASE_SQL = """
    select p.name, p.close, p.alone, p.true_thing, p.user_id, p.job_id, p.clip_id,
           s.name as sender, s.does, s.offers,
           j.source_title, j.source_channel, j.dossier, j.dossier_by_owner,
           (select jsonb_agg(
                     jsonb_build_object('kind', l.kind, 'answer', l.answer, 'letters', l.letters)
                     order by l.asked_at)
              from prospect_letters l
             where l.prospect_id = p.id and l.status = 'ready') as written
      from prospects p
      join prospect_senders s on s.user_id = p.user_id
      join jobs j on j.id = p.job_id
     where p.id = $1
"""
# The last first message written for each of the other people of this account.
_ELSEWHERE_SQL = """
    select letters from (
      select distinct on (l.prospect_id) l.letters, l.written_at
        from prospect_letters l
       where l.user_id = $1 and l.prospect_id <> $2 and l.kind = 'first' and l.status = 'ready'
       order by l.prospect_id, l.written_at desc) last
     order by written_at desc
     limit $3
"""
_CLIPS_SQL = """
    select id, chosen_version, versions, segments, rendered_duration_seconds, r2_key
      from clips where job_id = $1 order by (id is not distinct from $2) desc, idx
"""


@dataclass(frozen=True)
class Work:
    """What a message is written from, and which file it goes with."""

    case: Case
    clip_id: Any
    versions: tuple[int, ...]  # from 1, the one its owner uses first


async def keep_writing(
    pool: asyncpg.Pool, provider: LLMProvider, settings: Settings, stop: asyncio.Event
) -> None:
    """Until the worker stops. A failure waits a little: whoever is asked may be away."""
    while not stop.is_set():
        wait = LOOK_EVERY
        try:
            if await write_next(pool, provider, settings):
                continue
        except Exception as exc:
            log.warning("prospecting.letter_failed", error_type=type(exc).__name__)
            wait = AFTER_A_FAILURE
        try:
            await asyncio.wait_for(stop.wait(), wait)
        except TimeoutError:
            pass


async def write_next(pool: asyncpg.Pool, provider: LLMProvider, settings: Settings) -> bool:
    """Take one message and write it. False when nothing waits."""
    row = await pool.fetchrow(_TAKE_SQL, TRIES)
    if row is None:
        return False
    spent = [0.0]

    async def ask(system: str, question: str) -> Any:
        answer = await provider.think_json(
            model=settings.campaign_model,
            system=trusted(system),
            user=question,
            effort=EFFORT,
            max_tokens=MAX_TOKENS,
        )
        spent[0] += answer.cost_usd
        return answer.payload

    try:
        work = await read_work(pool, row["prospect_id"], settings, row["kind"], row["answer"])
        if row["kind"] == "again" and len(work.versions) < 2:
            raise LookupError("a reminder brings another version, and there is none")
        written = await write(
            work.case,
            row["network"],
            ask,
            kind=row["kind"],
            wish=_line(row["wish"], 200),
        )
        # A message the base refuses is a try like another: it is counted, and so is its cost.
        # Somebody erased meanwhile stays erased; what was spent for them is written all the same.
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """update prospect_letters set cost_usd = cost_usd + $2::float8::numeric
                    where id = $1""",
                row["id"],
                spent[0],
            )
            await conn.execute(
                """update prospect_letters
                      set status = 'ready', letters = $2, written_at = now(), clip_id = $3,
                          version = $4
                    where id = $1 and status = 'writing'""",
                row["id"],
                _kept((*written.offered, *written.spare)),
                work.clip_id,
                work.versions[brings_the_other(row["network"], row["kind"], len(work.versions))],
            )
    except BaseException as exc:
        never = isinstance(exc, LookupError)  # what it is written from is not there: nobody waits
        stopped = isinstance(exc, asyncio.CancelledError)  # this try was not its fault
        await pool.execute(
            """update prospect_letters
                  set status = case when status = 'writing' then $2 else status end,
                      tries = tries - $4, cost_usd = cost_usd + $3::float8::numeric
                where id = $1""",
            row["id"],
            "failed" if never or (row["tries"] >= TRIES and not stopped) else "waiting",
            spent[0],
            int(stopped),
        )
        if not never:
            raise
        log.warning("prospecting.letter_impossible", kind=row["kind"], reason=str(exc)[:200])
        return True
    log.info(
        "prospecting.letter_written",
        kind=row["kind"],
        network=row["network"],
        tries=row["tries"],
        refused=len(written.refused),
    )
    return True


def _kept(letters: Sequence[Letter]) -> str:
    """The best ones, as many as their row holds with room for what their sender writes over."""
    held = [{"text": x.text, "subject": x.subject} for x in letters[:KEPT]]
    while len(held) > 1 and len(json.dumps(held, ensure_ascii=False).encode()) > KEPT_BYTES:
        held.pop()
    return json.dumps(held, ensure_ascii=False)


async def read_work(
    pool: asyncpg.Pool, prospect_id: Any, settings: Settings, kind: str = "first", answer: str = ""
) -> Work:
    """What the account said, what the clip holds, and what the editor wrote down about it."""
    row = await pool.fetchrow(_CASE_SQL, prospect_id)
    if row is None:
        raise LookupError("this person left the list")
    clips = await pool.fetch(_CLIPS_SQL, row["job_id"], row["clip_id"])
    if not clips:
        raise LookupError("the clip is gone")
    name = _line(row["name"], 60)
    who = name if row["alone"] else ""  # else nobody can tell who says what
    versions = _versions(clips[0])
    cuts = tuple(_cut(version, who) for _, version in versions)
    if not all(cut.passages for cut in cuts):
        raise LookupError("a clip without words has nothing to say in a message")
    folder = _folder(settings, clips[0]["r2_key"])
    paper = _read(folder, "transcript").get("transcript") or {}
    places = _places(_read(folder, "editorial"))
    played = _played(places, versions[0][1])
    # A clip may open on a sentence from far away: its longest passage is the one to understand.
    heart = max(versions[0][1]["segments"], key=lambda s: float(s["end"]) - float(s["start"]))
    start = float(heart["start"])
    dossier = {**_json(row["dossier"], {}), **_json(row["dossier_by_owner"], {})}
    elsewhere: tuple[str, ...] = ()
    if kind == "first":  # two people who compare what they received must not find one template
        written = await pool.fetch(_ELSEWHERE_SQL, row["user_id"], prospect_id, OTHERS_WRITTEN)
        elsewhere = tuple(filter(None, (_left(_json(one["letters"], [])) for one in written)))
    case = Case(
        to=Person(name, row["close"], _known(dossier.get("people"), name)),
        sender=Sender(
            _line(row["sender"], 60),
            _line(row["does"], 200),
            _line(row["offers"], 400),
            _line(row["true_thing"], 240),
        ),
        title=_line(row["source_title"], 140),
        channel=_line(row["source_channel"], 80),
        published="",
        cuts=cuts,
        language=whisper_language(paper.get("language")) or _guess(cuts[0].heard),
        scene=" ".join(place["scene"] for place in played),
        catches=" ".join(place["catches"] for place in played),
        doubt=" ".join(filter(None, (place["doubt"] for place in played))),
        around=_end_of(_words_between(paper, start - AROUND_SECONDS, start - 0.5), AROUND_CHARS),
        others=_others(clips, places, who),
        before=_before(_json(row["written"], []), kind),
        answer=_line(answer, 800),
        elsewhere=elsewhere,
    )
    return Work(case, clips[0]["id"], tuple(number for number, _ in versions))


def _versions(clip: asyncpg.Record) -> list[tuple[int, dict[str, Any]]]:
    """The versions of a clip with their numbers, the one its owner uses first."""
    made = _json(clip["versions"], []) or [
        {
            "segments": _json(clip["segments"], []),
            "rendered_duration_seconds": clip["rendered_duration_seconds"],
        }
    ]
    chosen = clip["chosen_version"] or 1
    return sorted(enumerate(made, 1), key=lambda numbered: (numbered[0] != chosen, numbered[0]))


def _cut(version: Mapping[str, Any], who: str) -> Cut:
    return Cut(
        float(version["rendered_duration_seconds"] or 0),
        tuple(_passage(s, who) for s in version["segments"] if s.get("transcript_excerpt")),
    )


def _passage(segment: Mapping[str, Any], who: str) -> Passage:
    return Passage(
        float(segment["start"]), _line(segment["transcript_excerpt"], PASSAGE_CHARS), who
    )


def _folder(settings: Settings, key: str | None) -> Path | None:
    """Where the papers of this video are, on the machine that made it. Without them the message
    is written from the clip alone."""
    if settings.storage_backend != "local" or not key or not key.startswith("clips/"):
        return None
    return (Path(settings.storage_local_dir) / key.replace("clips/", "jobs/", 1)).parent


def _read(folder: Path | None, name: str) -> dict[str, Any]:
    try:
        found = json.loads((folder / f"{name}.json").read_text(encoding="utf-8")) if folder else {}
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _places(editorial: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The moments the editor wrote down, in its own order: when, and what happens there."""
    report = editorial.get("report") or {}
    rows = (report.get("papers") or {}).get("places") if isinstance(report, Mapping) else None
    return [
        {
            "at": float(row["at"]),
            "until": float(row["until"]),
            "scene": _line(row.get("scene"), 300),
            "heard": _line(row.get("heard"), 300),
            "catches": _line(row.get("stop"), 200),
            "doubt": _LABEL.sub("", _line(row.get("doubt"), 300)),
        }
        for row in rows or ()
        if isinstance(row, Mapping) and row.get("at") is not None and row.get("until") is not None
    ]


def _played(
    places: Sequence[Mapping[str, Any]], version: Mapping[str, Any]
) -> list[Mapping[str, Any]]:
    """The moments this version plays, the main one first. The next ones count only when most of
    them is there: a sentence borrowed from a scene does not tell that scene."""
    found = sorted(places, key=lambda place: -_shared(place, version))
    found = [place for place in found if _shared(place, version) >= SAME_PLACE]
    whole = [p for p in found[1:] if _shared(p, version) >= (p["until"] - p["at"]) / 2]
    return [*found[:1], *whole][:SCENES]


def _shared(place: Mapping[str, Any], version: Mapping[str, Any]) -> float:
    """Seconds of the video that a moment and a version have in common."""
    return sum(
        max(0.0, min(place["until"], float(s["end"])) - max(place["at"], float(s["start"])))
        for s in version["segments"]
    )


def _others(
    clips: Sequence[asyncpg.Record], places: Sequence[Mapping[str, Any]], who: str
) -> tuple[Passage, ...]:
    """Other moments a message may offer: from the clips already made of this video, then from
    what its editor noted and did not use. Never something the clip itself plays."""
    clip = [version for _, version in _versions(clips[0])]
    made = [
        next((_passage(s, who) for s in _versions(other)[0][1]["segments"] if _new(s, clip)), None)
        for other in clips[1:]
    ]
    taken = [version for one in clips for _, version in _versions(one)]
    free = [
        Passage(place["at"], place["heard"], who, place["scene"])
        for place in places
        if place["scene"] and place["heard"]
        if not any(_shared(place, version) for version in taken)
    ]
    return (*filter(None, made), *free)[:OTHERS]


def _new(segment: Mapping[str, Any], clip: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a passage of another clip is worth offering to somebody who has this one."""
    place = {"at": float(segment["start"]), "until": float(segment["end"])}
    known = HEARD_TWICE * (place["until"] - place["at"])
    return len(str(segment.get("transcript_excerpt") or "").split()) >= ENOUGH_WORDS and not any(
        _shared(place, version) > known for version in clip
    )


def _words_between(paper: Mapping[str, Any], start: float, end: float) -> str:
    said = [
        str(w.get("word", "")).strip()
        for w in paper.get("words") or ()
        if isinstance(w, Mapping) and start <= float(w.get("start") or -1.0) < end
    ]
    return _line(" ".join(said), 1200)


def _known(people: Any, name: str) -> tuple[str, ...]:
    """What the research of the campaign found of this person, when it is them."""
    first = name.casefold().split()[:1]
    for person in people if isinstance(people, list) else ():
        if (
            first
            and isinstance(person, Mapping)
            and str(person.get("name", "")).casefold().split()[:1] == first
        ):
            facts = [f for f in person.get("facts") or () if isinstance(f, Mapping)]
            return tuple(_line(f.get("says"), 200) for f in facts[:FACTS])
    return ()


def _left(letters: Sequence[Any]) -> str:
    """Of the messages written for somebody, the one that left, else the first that was offered."""
    texts = [one for one in letters if isinstance(one, Mapping) and one.get("text")]
    sent = [one for one in texts if one.get("sent")]
    return _line((sent or texts or [{}])[0].get("text"), 1600)


def _before(written: Sequence[Mapping[str, Any]], kind: str) -> str:
    """What this person already read. An answer to them is written knowing the whole conversation;
    any other message, the first one: the one that left, else the best one that was written."""
    sent = [
        (letter["kind"], letter["answer"], one["text"])
        for letter in written
        for one in letter["letters"]
        if one.get("sent")
    ]
    if kind == "reply":
        said = []
        for _, answer, text in sent:
            said += [f"Cette personne : {_line(answer, 800)}"] if answer else []
            said.append(f"Toi : {_line(text, 1600)}")
        return "\n".join(said)[-THREAD_CHARS:]
    left = [text for of, _, text in sent if of == "first"]
    best = [
        letter["letters"][0]["text"]
        for letter in written
        if letter["kind"] == "first" and letter["letters"]
    ]
    return str([*best, *left][-1]) if best or left else ""


def _line(value: Any, most: int) -> str:
    """Something said by somebody else, on one line: it never opens a part of the question.
    Too long, it ends after a whole word: half a word would be quoted as it is."""
    said = " ".join(sanitize_text(value, max_len=2 * most).split())
    return said if len(said) <= most else (said[:most].rpartition(" ")[0] or said[:most]) + "…"


def _end_of(text: str, most: int) -> str:
    """The last words of a long text, from a whole one."""
    return text if len(text) <= most else text[-most:].partition(" ")[2]


def _json(value: Any, empty: Any) -> Any:
    found = json.loads(value) if isinstance(value, str) else value
    return found if isinstance(found, type(empty)) else empty


def _guess(heard: str) -> str:
    """French or English, by the small words nobody can speak without."""
    said = words(heard.casefold())
    return "en" if sum(w in _ENGLISH for w in said) > sum(w in _FRENCH for w in said) else "fr"
