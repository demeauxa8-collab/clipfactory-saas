"""Proofread a clip's captions by ear: the words can change, their clock cannot.

The ASR writes nonsense exactly where a moment is strong: a name said fast, a
word eaten by laughter. For one prepared edit this brick sends the audio of its
exact source ranges, and the numbered ASR words, to a model that hears, and asks
which words are not what is said. The model only proposes. Code applies a
proposal when all of this holds; otherwise the ASR word stays:

- the words it claims to replace are the words at that place, in one shot;
- it sounds like them, so the model cannot rewrite the sentence, and it is
  another word, not another form of the same one: models tidy up grammar;
- no number and no negation changes: that is what the speaker claims;
- the ASR had not already written a name there: the model spells a name it does
  not know no better, and is as sure of it;
- all proposals together change a bounded share of the clip's words.

A name keeps one spelling through the whole job. The EDL, its word IDs and its
timings are never touched: only the text of the caption plan is. Off by default
(``CAPTION_PROOF_ENABLED``: one paid call per clip); on any failure the captions
stay as they were and the clip is delivered.
"""

from __future__ import annotations

import asyncio
import itertools
import math
import os
import re
import time
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

import structlog

from ..models import JobContext, Transcript, TranscriptWord
from ..models_lock import model_profile
from ..providers.base import LLMCallResult
from ..providers.openrouter import OpenRouterProvider
from ..settings import get_settings
from .editor_v2 import PreparedV2Edit
from .edl import CompiledEDL
from .edl_captions import CaptionPlan, CaptionWord, render_ass
from .ffmpeg import FFmpegError, _run
from .model_trace import TracedProvider

log = structlog.get_logger()

# Below this confidence a proposal is a guess: on real clips, wrong ones that
# sounded right came with 0.80 to 0.88.
MIN_CONFIDENCE = 0.9
# Share of sound in common with the ASR's words; a mangled name keeps less of it.
MIN_SOUND = 0.6
MIN_NAME_SOUND = 0.5
SAME_NAME_SOUND = 0.8
MAX_CHANGED_SHARE = 0.15
MIN_CHANGED_ALLOWED = 3
MAX_SPAN_WORDS = 6
# edl_captions refuses a longer token, and the clip with it.
MAX_TOKEN_CHARS = 25
CALL_TIMEOUT_SECONDS = 90.0
# Hearing needs little thought: gemini-3.8-flash left to its own effort finds the
# same words for five times the price and the time.
REASONING_EFFORT = "low"
SAMPLE_RATE = 16_000
# Between two shots, so the last word of one is not heard into the next.
SHOT_GAP_SECONDS = 0.5

SYSTEM_PROMPT = """You check the captions of a short video clip by ear.
You get the clip's audio and the words a speech recogniser heard in it, numbered. \
The captions show exactly these words, one by one: a wrong word makes the speaker \
look foolish, and so does a word you invent.

Listen to the whole clip, then list only the places where the numbered words are \
not what the speaker says: a name mangled into ordinary words, a wrong word that \
sounds alike, one word cut in two, two words stuck together.

Rules
- Write what is said, not what should have been said. Keep slang, mistakes, \
repetitions, hesitations and fillers. Never rephrase, translate, complete or tidy \
up: articles, plurals and verb endings stay as they are.
- A correction sounds like the words it replaces. If the recogniser skipped or \
added a word, leave it. Never change a number.
- Ignore punctuation, and capitals except those of names. Write "said" in lower \
case, except names.
- Spell the name of a person, brand or place correctly when you are certain who \
or what it is.
- When you hesitate, leave the words as they are. Most clips need very few \
corrections; an empty list is a good answer.

Answer with one JSON object and nothing else:
{"corrections": [{"from": 12, "to": 14, "heard": "the numbered words, copied", \
"said": "the words actually said", "name": false, "confidence": 0.9}]}
"from" and "to" are the first and last word numbers replaced (the same number for \
one word); "name" is true when "said" holds a proper name; "confidence" goes from 0 to 1."""


class AudioProvider(Protocol):
    async def audio_json(
        self, *, model: str, system: str, user_text: str, audio_wav: bytes,
        max_tokens: int = ..., temperature: float = ..., reasoning_effort: str | None = ...,
    ) -> LLMCallResult: ...


@dataclass(frozen=True)
class _Range:
    """One stretch of source audio and the words our captions show over it."""

    start: float
    end: float
    first: int
    last: int


@dataclass(frozen=True)
class Correction:
    word_ids: tuple[int, ...]
    heard: tuple[str, ...]  # the ASR's text of each word
    texts: tuple[str, ...]  # what each word becomes; "" goes with the word before it
    confidence: float

    def as_record(self) -> dict[str, Any]:
        return {"word_ids": list(self.word_ids), "heard": " ".join(self.heard),
                "said": " ".join(filter(None, self.texts)), "confidence": self.confidence}


# --- what the model hears ------------------------------------------------------


def _ranges(edl: CompiledEDL) -> list[_Range]:
    """Source ranges carrying our captions, a replayed passage only once."""
    out: list[_Range] = []
    for shot in edl.shots:
        if shot.caption_theme == "none":
            continue  # the source's own burned-in captions
        if any(r.first <= shot.from_word_id and shot.to_word_id <= r.last for r in out):
            continue
        out.append(_Range(shot.source_in_ms / 1000, shot.source_out_ms / 1000,
                          shot.from_word_id, shot.to_word_id))
    return out


async def _audio(source: str, ranges: Sequence[_Range], workdir: str) -> bytes:
    out = Path(workdir) / f"proof_{ranges[0].first}_{ranges[-1].last}.wav"
    inputs = [arg for r in ranges
              for arg in ("-ss", f"{r.start:.3f}", "-t", f"{r.end - r.start:.3f}", "-i", source)]
    parts = "".join(f"[{i}:a:0]apad=pad_dur={SHOT_GAP_SECONDS}[p{i}];" for i in range(len(ranges)))
    joined = "".join(f"[p{i}]" for i in range(len(ranges)))
    try:
        code, _, err = await _run([
            get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y", *inputs,
            "-filter_complex", f"{parts}{joined}concat=n={len(ranges)}:v=0:a=1[out]",
            "-map", "[out]", "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(out),
        ])
        if code != 0:
            raise FFmpegError(f"caption proof audio failed: {err.strip()[-300:]}")
        return out.read_bytes()
    finally:
        out.unlink(missing_ok=True)


def _user_text(
    words: Sequence[TranscriptWord], ranges: Sequence[_Range], *,
    language: str | None, names: Sequence[str],
) -> str:
    lines = [f"Spoken language: {language or 'as heard'}"]
    if names:
        lines.append("Names already spelled in this video's other clips: " + ", ".join(names))
    number = 0
    for r in ranges:
        lines += ["", "Words:" if r is ranges[0] else "After a cut:"]
        for word in words[r.first:r.last + 1]:
            number += 1
            lines.append(f"{number} {word.word.strip()}")
    return "\n".join(lines)


# --- sound ---------------------------------------------------------------------

# French spellings of one sound, in the order they apply. Rough on purpose: both
# sides of a comparison go through it, English words included.
_SOUNDS = tuple((re.compile(pattern), to) for pattern, to in (
    (r"c(?=[eiy])", "s"), (r"g(?=[eiy])", "j"), (r"gu(?=[eiy])", "g"),
    # What a word's end does not say: "c'est", "les", "parlent", "mots".
    (r"\be(?:s)?t\b", "e"), (r"(?<=\b\w)es\b", "e"),
    (r"(?<=\w\w\w)(?<!m)ent\b", ""), (r"(?<=\w\w)es?\b", ""),
    (r"(?<=\w\w)[tdsxpz]+\b", ""), (r"(?<=\w)(?:er|ez|et)\b", "e"),
    (r"eau|au", "o"), (r"oi", "wa"), (r"ou", "u"),
    (r"(?:ain|ein|in|im|un|um|yn|ym)(?![aeiouy])", "1"),
    (r"(?:an|am|en|em)(?![aeiouy])", "2"), (r"(?:on|om)(?![aeiouy])", "3"),
    (r"ai|ei|eu", "e"), (r"ph", "f"), (r"qu|ck|q", "k"), (r"sh|ch", "8"), (r"c", "k"),
    (r"z", "s"), (r"y", "i"), (r"w", "v"), (r"h|\s", ""), (r"(.)\1+", r"\1"),
))


def _plain(text: str) -> str:
    """Lower case, no accents, elisions closed: "C'est-à-dire" -> "cest a dire"."""
    text = text.casefold().replace("ç", "s").replace("œ", "e")
    text = re.sub(r"['\u2019]", "", unicodedata.normalize("NFD", text))
    return "".join(
        ch if ch.isalnum() else " " for ch in text if not unicodedata.combining(ch))


def sound(text: str) -> str:
    """A rough phonetic key: "c'est" and "sait" share theirs."""
    out = _plain(text)
    for pattern, to in _SOUNDS:
        out = pattern.sub(to, out)
    return out


def _closeness(a: str, b: str) -> float:
    """1 minus the edit distance over the longer length."""
    if not a or not b:
        return float(a == b)
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (x != y))
    return 1 - row[-1] / max(len(a), len(b))


def sounds_like(a: str, b: str) -> float:
    """0 to 1, by sound or by spelling, whichever is closer."""
    return max(_closeness(sound(a), sound(b)),
               _closeness(_plain(a).replace(" ", ""), _plain(b).replace(" ", "")))


# --- deciding ------------------------------------------------------------------

_NEGATIONS = re.compile(
    r"\b(?:ne|pas|jamais|rien|aucune?|non|ni|sans|not|no|never|none|nothing|without|cannot)\b"
    r"|\bn(?=')|n't\b")
_NUMBERS = re.compile(
    r"\d+|%|\b(?:deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze"
    r"|seize|vingt|trente|quarante|cinquante|soixante|cents?|mille|milliers?|millions?|milliards?"
    r"|two|three|four|five|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty"
    r"|seventy|eighty|ninety|hundreds?|thousands?|billions?|percent)\b")


def _claims(text: str) -> tuple[list[str], list[str]]:
    """The numbers and the negations of a passage. The model's confidence says
    nothing here: with 0.95 and more it changed a year, dropped a "non" and a "n'"."""
    text = text.casefold().replace("\u2019", "'")
    return sorted(_NUMBERS.findall(text)), sorted(_NEGATIONS.findall(text))


def _bare(text: str) -> str:
    """The word without the punctuation around it."""
    return re.sub(r"^\W+|[^\w%€$]+$", "", text.strip())


def _key(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def _grouped(many: Sequence[str], few: Sequence[str]) -> list[list[str]]:
    """Cut ``many`` into one run per word of ``few``, where they sound closest."""
    best_score, best = -1.0, [list(many)]
    for cuts in itertools.combinations(range(1, len(many)), len(few) - 1):
        groups = [list(many[a:b]) for a, b in itertools.pairwise((0, *cuts, len(many)))]
        score = sum(sounds_like("".join(group), one)
                    for group, one in zip(groups, few, strict=True))
        if score > best_score:
            best_score, best = score, groups
    return best


def spread(heard: Sequence[str], said: Sequence[str]) -> list[str]:
    """Lay the said words over the tokens they replace: one text per token.

    More words than tokens: a token carries several. Fewer: a token left over
    gets "", its time goes to the word before it.
    """
    if len(said) >= len(heard):
        return [" ".join(group) for group in _grouped(said, heard)]
    return [text for word, group in zip(said, _grouped(heard, said), strict=True)
            for text in (word, *[""] * (len(group) - 1))]


def _shown(text: str) -> list[str]:
    """The words of a text, each with the signs around it: "et tout ?" -> "et", "tout ?"."""
    return re.findall(r"(?:[^\w\s]+ )?\S*\w\S*(?: [^\w\s]+(?= |$))*", text)


def _dressed(texts: Sequence[str], heard: Sequence[str], *, opens_sentence: bool) -> list[str]:
    """Give the new words the punctuation and the sentence capital of the old."""
    out = list(texts)
    if opens_sentence and _bare(heard[0])[:1].isupper():
        out[0] = out[0][:1].upper() + out[0][1:]
    starts = [i for i, text in enumerate(out) if text]
    for start, following in itertools.zip_longest(starts, starts[1:], fillvalue=len(out)):
        opening = re.match(r"\W*", heard[start].strip())
        closing = re.search(r"[^\w%€$]*$", heard[following - 1].strip())
        out[start] = f"{opening[0] if opening else ''}{out[start]}{closing[0] if closing else ''}"
    return out


def _one_spelling(said: Sequence[str], names: dict[str, str]) -> list[str]:
    """A known name takes the spelling the job already gave it; a new one joins."""
    out = []
    for word in said:
        key = sound(word)
        if len(key) > 2 and word[:1].isupper():
            closest = max(names, key=lambda known: _closeness(known, key), default=key)
            if _closeness(closest, key) < SAME_NAME_SOUND:
                closest = key
            word = names.setdefault(closest, word)
        out.append(word)
    return out


def _place(
    entry: Mapping[str, Any], order: Sequence[tuple[int, int]], words: Sequence[TranscriptWord],
) -> tuple[int, ...] | None:
    """The word IDs an entry replaces, when the words it copied are the words there."""
    first, last = entry.get("from"), entry.get("to")
    if type(first) is not int or type(last) is not int or not 1 <= first <= last <= len(order):
        return None
    ids = tuple(word_id for word_id, _ in order[first - 1:last])
    one_shot = len({shot for _, shot in order[first - 1:last]}) == 1
    copied = _key(str(entry.get("heard") or "")) == _key("".join(words[i].word for i in ids))
    return ids if one_shot and copied and len(ids) <= MAX_SPAN_WORDS else None


def _same_words(heard: Sequence[str], said: Sequence[str]) -> bool:
    """Only punctuation, capitals or a hyphen differ, and no token is merged."""
    pieces = [[_key(piece) for word in side for piece in re.split(r"[\s-]+", word) if _key(piece)]
              for side in (heard, said)]
    return len(said) >= len(heard) and pieces[0] == pieces[1]


def _unchanged(heard: str, said: str, is_name: bool) -> bool:
    """The same word, unless a name gets its capitals: "rome" -> "Rome"."""
    capitals = is_name and said != said.lower() and said != _bare(heard)
    return _key(heard) == _key(said) and not capitals


def _only_grammar(heard: str, said: str) -> bool:
    """Another form of the same words: "le gâteau" and "des gâteaux", "de" and "des".

    Words of three letters or fewer count as grammar. The same letters do not:
    "où" and "ou" are two words, "para pluie" is one word cut in two.
    """
    if _plain(heard).replace(" ", "") == _plain(said).replace(" ", ""):
        return False
    pairs = [[word for word in _plain(side).split() if len(word) > 3] for side in (heard, said)]
    return len(pairs[0]) == len(pairs[1]) and all(
        len(os.path.commonprefix([a, b])) >= max(4, min(len(a), len(b)) - 2)
        for a, b in zip(*pairs, strict=True))


_ELIDABLE = frozenset("je le la de que ne me te se ce".split())


def _repeats(before: str, said: str) -> bool:
    """"la" + "l'arbre": the model replaced one word less than it rewrote."""
    before = _bare(before).casefold()
    return before in _ELIDABLE and said.casefold().replace("\u2019", "'").startswith(
        before[:-1] + "'")


def _objection(heard: str, said: str, confidence: float, is_name: bool) -> str | None:
    """Why a change is refused, None when it may be made."""
    if not heard or not said:
        return "added_or_dropped_words"
    if confidence < MIN_CONFIDENCE:
        return "unsure"
    if _claims(heard) != _claims(said):
        return "number_or_negation"
    if sounds_like(heard, said) < (MIN_NAME_SOUND if is_name else MIN_SOUND):
        return "sounds_different"
    return "grammar" if not is_name and _only_grammar(heard, said) else None


def review(
    payload: Any, words: Sequence[TranscriptWord], ranges: Sequence[_Range],
    names: dict[str, str],
) -> tuple[list[Correction], list[dict[str, Any]]]:
    """(corrections to apply, proposals refused with the reason).

    ``names`` learns the spelling of the names that are applied.
    """
    entries = payload.get("corrections") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise ValueError("the answer holds no list of corrections")
    order = [(word_id, shot) for shot, r in enumerate(ranges)
             for word_id in range(r.first, r.last + 1)]
    accepted: list[Correction] = []
    refused: list[dict[str, Any]] = []
    taken: set[int] = set()
    spellings = dict(names)

    def confidence_of(entry: Mapping[str, Any]) -> float:
        value = entry.get("confidence")
        return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else 0.0

    def judge(entry: Mapping[str, Any]) -> Correction | str:
        """The correction an entry comes down to, or why it is refused."""
        ids = _place(entry, order, words)
        said = [bare for word in str(entry.get("said") or "").split() if (bare := _bare(word))]
        if ids is None or len(said) > MAX_SPAN_WORDS:
            return "unknown_words"
        if taken & set(ids):
            return "overlap"
        heard, is_name = [words[i].word for i in ids], entry.get("name") is True
        if _same_words(heard, said) and (len(heard) != len(said) or all(
            _unchanged(a, b, is_name) for a, b in zip(heard, said, strict=True)
        )):
            return "same_words"
        # Only the words that differ are judged, and replaced.
        while heard and said and _unchanged(heard[0], said[0], is_name):
            ids, heard, said = ids[1:], heard[1:], said[1:]
        while heard and said and _unchanged(heard[-1], said[-1], is_name):
            ids, heard, said = ids[:-1], heard[:-1], said[:-1]
        confidence = confidence_of(entry)
        if reason := _objection(" ".join(heard), " ".join(said), confidence, is_name):
            return reason
        before = words[ids[0] - 1].word.rstrip() if ids[0] else ""
        if _repeats(before, said[0]):
            return "repeats_the_word_before"
        opens_sentence = not before or before[-1] in ".?!…"
        if is_name:
            # A capital the sentence did not ask for: the ASR heard a name too.
            capitals = [_bare(word)[:1].isupper() for word in heard]
            if all(capitals[opens_sentence:]) and capitals[opens_sentence:]:
                return "already_a_name"
            said = _one_spelling(said, spellings)
        texts = _dressed(spread(heard, said), heard, opens_sentence=opens_sentence)
        if any(len(part) > MAX_TOKEN_CHARS for text in texts for part in _shown(text)):
            return "too_long_for_a_caption"
        return Correction(ids, tuple(word.strip() for word in heard), tuple(texts), confidence)

    for entry in sorted((e for e in entries if isinstance(e, dict)),
                        key=confidence_of, reverse=True):
        verdict = judge(entry)
        if isinstance(verdict, Correction):
            taken |= set(verdict.word_ids)
            accepted.append(verdict)
        else:
            refused.append({"heard": str(entry.get("heard") or "")[:80],
                            "said": str(entry.get("said") or "")[:80],
                            "confidence": confidence_of(entry), "reason": verdict})
    rewritten = sum(_key(old) != _key(new) for one in accepted
                    for old, new in zip(one.heard, one.texts, strict=True))
    if rewritten > max(MIN_CHANGED_ALLOWED, int(MAX_CHANGED_SHARE * len(order))):
        # That much is a rewrite, not a proofreading: none of it is trusted.
        return [], refused + [
            {**one.as_record(), "reason": "too_many_changes"} for one in accepted]
    names.update(spellings)
    return sorted(accepted, key=lambda one: one.word_ids), refused


# --- applying ------------------------------------------------------------------


def _pieces(word: CaptionWord, text: str) -> list[CaptionWord]:
    """The words a token now holds share its time by their length."""
    parts = _shown(text)
    total, done, start = sum(map(len, parts)), 0, word.timeline_in_ms
    out = []
    for part in parts:
        done += len(part)
        end = word.timeline_in_ms + round(
            (word.timeline_out_ms - word.timeline_in_ms) * done / total)
        out.append(replace(word, text=part, timeline_in_ms=start, timeline_out_ms=end))
        start = end
    return out


def corrected_plan(plan: CaptionPlan, corrections: Sequence[Correction]) -> CaptionPlan:
    """The same cues at the same times, with the corrected words in them."""
    shown_in: dict[str, dict[int, str]] = {}
    for cue in plan.cues:
        shown_in.setdefault(cue.shot_id, {}).update(
            (word.word_id, word.text.strip()) for word in cue.words)
    cues: list[list[CaptionWord]] = []
    for cue in plan.cues:
        # Only where the ASR's own words are shown, all of them: a replay may hold
        # part of a corrected passage, and the plan may have masked a word.
        shown_words = shown_in[cue.shot_id]
        texts = {word_id: text for one in corrections
                 if [shown_words.get(i) for i in one.word_ids] == list(one.heard)
                 for word_id, text in zip(one.word_ids, one.texts, strict=True)}
        shown: list[CaptionWord] = []
        for word in cue.words:
            if word.word_id not in texts:
                shown.append(word)
            elif text := texts[word.word_id]:
                shown += _pieces(word, text)
            else:
                # Merged into the word before it, which may close the previous cue.
                holder = shown or cues[-1]
                holder[-1] = replace(holder[-1], timeline_out_ms=word.timeline_out_ms)
        if shown:
            cues.append(shown)
    by_id = {cue.cue_id: cue for cue in plan.cues}
    owner = {(cue.shot_id, word.occurrence_id): cue.cue_id for cue in plan.cues
             for word in cue.words}
    return replace(plan, cues=tuple(
        replace(by_id[owner[shown[0].shot_id, shown[0].occurrence_id]], words=tuple(shown),
                timeline_in_ms=shown[0].timeline_in_ms, timeline_out_ms=shown[-1].timeline_out_ms)
        for shown in cues))


async def proofread_captions(
    prepared: PreparedV2Edit, *, source: str, transcript: Transcript, workdir: str,
    names: dict[str, str], trace_ctx: JobContext | None = None,
    provider: AudioProvider | None = None,
) -> tuple[PreparedV2Edit, dict[str, Any] | None]:
    """The edit with its caption words corrected by ear, and the record of it.

    ``names`` is the job's own dict, empty at first: pass the same one for every
    clip and a name keeps the spelling it was first given. The record is None
    when the setting is off or no caption is ours. ``prepared`` itself comes back
    when nothing needs correcting, and when anything at all goes wrong.
    """
    settings = get_settings()
    ranges = _ranges(prepared.edl)
    if not settings.caption_proof_enabled or not ranges:
        return prepared, None
    model = settings.caption_proof_model
    record: dict[str, Any] = {"model": model}
    started = time.monotonic()
    try:
        if provider is None:
            provider = OpenRouterProvider()
            if trace_ctx is not None:
                provider = TracedProvider(provider, trace_ctx, "caption_proof", "caption_proof")
        audio = await _audio(source, ranges, workdir)
        result = await asyncio.wait_for(
            provider.audio_json(
                model=model, system=SYSTEM_PROMPT, audio_wav=audio,
                user_text=_user_text(transcript.words, ranges, language=transcript.language,
                                     names=list(names.values())),
                max_tokens=2048, temperature=0.0, reasoning_effort=REASONING_EFFORT,
            ), CALL_TIMEOUT_SECONDS)
        price = model_profile(model)
        record |= {
            "tokens_in": result.tokens_in, "tokens_out": result.tokens_out,
            "cost_usd": round((result.tokens_in * price.usd_per_mtok_input
                               + result.tokens_out * price.usd_per_mtok_output) / 1e6, 5),
        }
        corrections, refused = review(result.payload, transcript.words, ranges, names)
        if corrections:
            captions = corrected_plan(prepared.captions, corrections)
            render_ass(captions)  # refuses what cannot be shown, before anything is rendered
            prepared = replace(prepared, captions=captions)
    except Exception as exc:
        record |= {"status": "failed", "error_type": type(exc).__name__,
                   "seconds": round(time.monotonic() - started, 1)}
        log.warning("caption_proof.failed", err=str(exc)[:200], **record)
        return prepared, record
    record |= {
        "status": "ok", "seconds": round(time.monotonic() - started, 1),
        "words": sum(r.last - r.first + 1 for r in ranges),
        "changed_words": sum(old != new for one in corrections
                             for old, new in zip(one.heard, one.texts, strict=True)),
    }
    log.info("caption_proof.done", refused=len(refused), **record)
    return prepared, {
        **record,
        "corrections": [one.as_record() for one in corrections],
        "refused": refused,
    }
