"""What the owner of a clip puts right in the words it writes on its pictures.

The words of each version, and what they become, are in `clip_words`. The worker looks there and
makes the film again (pipeline/corrections.py); nothing else is started from here, and no clip is
counted. A list of edits is taken whole or not at all.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

import asyncpg

from ..schemas import WordEdit
from ..settings import get_settings

# Times a version can be made again: each one is half a minute of a machine that makes videos, and
# nobody misspells twenty words of a clip that lasts forty seconds.
CORRECTIONS_MAX = 20
# What the renderer takes (tracks/timeline.py), in characters.
WORD_MAX, TITLE_MAX = 40, 160
EMOJI_JOINER = "\u200d"

_LOCK_SQL = """
    select clip_id, version, words, asked, corrections,
           kept_until > now() and rushes_key is not null as kept
      from clip_words
     where user_id = $1 and clip_id = any($2::uuid[])
     order by clip_id, version
       for update
"""
_ASK_SQL = """
    update clip_words
       set asked = $3::jsonb, asked_at = clock_timestamp(), corrections = corrections + 1,
           tries = 0, failed_at = null
     where clip_id = $1 and version = $2
"""


class CorrectionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.detail = {"code": code, "message": message}


def allowed(user_id: str) -> bool:
    accounts = {account.strip() for account in get_settings().corrections_for.split(",")} - {""}
    return bool(accounts & {"everyone", user_id})


def cleaned(text: str) -> str:
    """What is typed, without what cannot be seen: control characters, marks that turn the writing
    around, spaces in a row. The rest is drawn letter by letter: no text is ever a command."""
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFC", text))
    return "".join(
        c for c in text if unicodedata.category(c)[0] != "C" or c == EMOJI_JOINER
    ).strip(f" {EMOJI_JOINER}")


async def ask(conn: asyncpg.Connection, *, user_id: str, edits: Sequence[WordEdit]) -> int | None:
    """How many films are made again, in the order of the list; None when one of them is not
    theirs, or was made before its words were kept."""
    wanted: defaultdict[tuple[UUID, int], dict[int, WordEdit]] = defaultdict(dict)
    for edit in edits:
        wanted[edit.clip_id, edit.version][edit.word] = edit
    async with conn.transaction():
        rows = await conn.fetch(_LOCK_SQL, user_id, list({clip_id for clip_id, _ in wanted}))
        kept = {(row["clip_id"], row["version"]): row for row in rows}
        if not wanted.keys() <= kept.keys():
            return None
        asked = {film: _asked(kept[film], words) for film, words in wanted.items()}
        for film, words in asked.items():
            await conn.execute(_ASK_SQL, *film, json.dumps(words, ensure_ascii=False))
    return len(asked)


def _asked(row: asyncpg.Record, edits: dict[int, WordEdit]) -> dict[str, str]:
    """Every word of this film that differs from the clip as it was delivered."""
    if not row["kept"]:
        raise CorrectionError("words_closed", "This clip can no longer be made again.")
    if row["corrections"] >= CORRECTIONS_MAX:
        raise CorrectionError("words_ceiling", f"{CORRECTIONS_MAX} corrections at most.")
    words, asked = json.loads(row["words"]), json.loads(row["asked"])
    for n, edit in edits.items():
        if n >= len(words) or asked.get(str(n), words[n]["text"]) != edit.was:
            raise CorrectionError("words_changed", "The words of this clip have changed.")
        asked[str(n)] = _word(edit.becomes)
    title = [asked.get(str(n), w["text"]) for n, w in enumerate(words) if w["kind"] == "title"]
    if len(" ".join(title)) > TITLE_MAX:
        raise CorrectionError("word_too_long", f"{TITLE_MAX} characters at most at the top.")
    return asked


def _word(typed: str) -> str:
    """Nothing typed takes the word away. Something that cannot be read does not."""
    text = cleaned(typed)
    if typed and not any(unicodedata.category(c)[0] in "LNS" for c in text):
        raise CorrectionError("word_unreadable", "Nothing to read in this word.")
    if len(text) > WORD_MAX:
        raise CorrectionError("word_too_long", f"{WORD_MAX} characters at most.")
    return text
