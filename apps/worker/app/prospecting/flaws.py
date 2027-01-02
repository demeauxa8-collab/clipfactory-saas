"""What makes a message false, or gives a template away. Read by code, before anybody.

A model that writes to a stranger falls back on the sentences of every other message they get: a
compliment, a promise of views, "don't hesitate". It also fills the holes: a day, a first name, an
evening spent on the clip. The first kind is thrown away in a second, the second kind costs the
sender their word. Both are found here, and named in a sentence the writer can act on.

Only French and English have their own lists of words. In another language the checks that do not
depend on words still hold.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from ..pipeline.v4.headline import numbers_in
from .case import Case, Road, speaks, told, voices
from .instructions import shown
from .worn import LIVED, WORN

LIKE_SAID = 0.8  # a quote may lose a hesitation, not change its words
TWINS = 0.6  # share of words in the same order from which two messages are the same one
WHOLE = 3  # words from which a quote is something somebody said, not a word held at arm's length
GROUND = 3  # words of the clip a message needs when it does not give the minute
RUN = 7  # words in a row, names and figures apart, from which two messages are one template
# What this very tool wrote to nearly everybody before it was told to stop (26 first messages
# on 29 December 2026, 23 of them with these very words). Read like a message already sent.
STOCK = (
    "J'en ai fait un clip de 34 secondes, il est à toi. Je te l'envoie ici ?",
    "J'en ai fait un clip de 34 secondes, il est à vous. Je vous l'envoie ici ?",
    "J'en ai fait un clip, il est à toi. Tu le veux ?",
    "J'en ai fait un clip, il est à vous. Vous le voulez ?",
    "J'en ai tiré un clip de 34 secondes, il est à toi.",
    "J'en ai tiré un clip de 34 secondes, il est à vous.",
    "I cut it into a 34-second clip, it's yours. Can I send it here?",
    "I made a clip of it, it's yours. Do you want it?",
)
AFTER_A_NO = 32  # words: it is taken, the clip stays theirs, and nothing else
AFTER_QUESTION = 10  # words that may follow the question: who writes, and nothing more
SUBJECT = (2, 7)  # words. Five or six open best (Hunter, 31 million e-mails sent in 2025)
SUBJECT_CHARS = 52

_SMALL = {0.0, 1.0, 2.0}  # "one clip", "the two versions"
_ENGLISH = dict(
    zip(
        "three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen twenty".split(),
        map(float, range(3, 21)),
        strict=True,
    )
)
_TIME = re.compile(r"\b(\d{1,2}(?::\d{2}){1,2})\b|\b(\d{1,3})\s?(?:h|min|minutes?)\s?(\d{2})\b")
_QUOTED = re.compile(r"[«“\"]\s*(.+?)\s*[»”\"]", re.S)
_WORD = re.compile(r"[^\W_]+(?:['\u2019\-][^\W_]+)*")
_HELLO = re.compile(
    r"\s*(?:salut|bonjour|bonsoir|hello|hey|coucou|hi|good (?:morning|evening))\b"
    r"[^,.!?\n:]*[,.!\n:]?\s*",
    re.I,
)
_LINK = re.compile(
    r"https?://|www\.|\b\w+\.[a-z]{2,}/\w|[@#]\w"
    r"|\b\w+\.(?:com|fr|app|io|net|tv|gg|org|eu|ly|xyz|shop|store|site|online|link|info|dev)\b",
    re.I,
)
_LIST = re.compile(r"\*\*|__|^\s*(?:[-•*]|\d+\.)\s", re.M)
_EMPTY = frozenset(  # long enough to count, and said about any video
    "avec dans pour mais plus tout tous cette comme quand votre notre vous nous fait faire clip "
    "clips video videos seconde secondes moment version dessous juste peux veux sont etait avait "
    "alors encore quoi donc parce that this with your from have what when they just would could "
    "seconds here right below want about".split()
)
_HOUSES = frozenset(
    "instagram tiktok youtube twitch linkedin discord reels shorts live stream".split()
)

_PEOPLE = re.compile(r"\b(?:vues?|abonnes?|followers?|likes\b|views?|subscribers?)\b")
_MONEY = re.compile(r"[€$£]|\b(?:euros?|dollars?)\b")
_WHEN = re.compile(
    r"\b(?:hier|avant-hier|ce matin|ce soir|cette semaine|lundi|mardi|mercredi|jeudi|vendredi|"
    r"samedi|dimanche|(?:ton|ta|votre) derni(?:er|ere)|"
    r"yesterday|this (?:morning|week)|last (?:week|night)|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|your (?:last|latest))\b"
)
_CLOSE = re.compile(r"\b(?:tu|te|toi|ton|ta|tes)\b|\bt'")
_FAR = re.compile(r"\b(?:vous|votre|vos)\b")
_YOU_SAY = re.compile(
    r"(?:tu|vous) (?:dis|dites|racont\w+|repond\w*|avou\w+|expliqu\w+|admet\w*|lach\w+|"
    r"demand\w+|reconn\w+|confi\w+)|you (?:say|tell|answer|admit|explain|ask)\b"
)
_OTHER_VERSION = re.compile(r"autre version|(?:la|une) version|other version|another")
_ANOTHER = re.compile(r"\b(?:version|deuxieme|seconde?|(?:autre|other|new) (?:clip|cut|montage))\b")
_ABOUT_THE_FIRST = re.compile(  # what a reminder never says
    r"premier message|(?:tu as|vous avez|t'as) (?:vu|lu|recu)|relanc|sans reponse|"
    r"did you (?:see|get)|following up|my (?:last|first) message"
)
_HERE = re.compile(
    r"dessous|ci-joint|\bvoici\b|\bvoila\b|\bbelow\b|\battached\b|here (?:it is|you go)|here's"
)
_SEND = re.compile(  # in the question of a message that travels without the clip
    r"envo[iy]|passe|partage|montre|\bvoir\b|veux|voulez|recevoir|souhait|interess|"
    r"(?:te|vous) (?:dit|tente)\b|\b(?:send|share|want|see|have|like|show|interested|curious)\b|"
    r"\bclip|\b(?:le|la|les|it|them)\b|\bl'"  # or anything that is asked about the clip itself
)
_WITH_IT = re.compile(r"dessous|ci-joint|\b(?:le|la|les) voi(?:ci|la)\b|\bbelow\b|\battached\b")
_ELSE = re.compile(  # a question about what comes next, where the clip already is
    r"aussi|autre|version|deuxieme|second|passage|moment|"
    r"\b(?:too|also|other|another|next)\b|as well"
)
_NO = re.compile(
    r"\b(?:non|pas pour (?:toi|vous)|pas le moment|no|not interested|rather not)\b|"
    r"(?:not|n't) (?:for you|your thing)|just (?:say|tell)"
)
_LEAVE = re.compile(
    r"ecri\w*|messages?\b|relanc\w*|insist\w*|derang\w*|revien\w*|arret\w*|write|bother|"
    r"follow up|leave (?:you|it)|hear from|\bstop\b|e-?mails?\b"
)
_DECLINES = re.compile(  # an answer that is a no, however kindly it is said
    r"\bnon merci|pas interess|(?:m'|nous |t'|vous )interesse pas|pas besoin|"
    r"(?:j'ai|on a|nous avons|j'en ai|on en a) deja|deja (?:un|une|quelqu'un|notre|mon|ma) |"
    r"pas pour (?:moi|nous|l'instant|le moment)|"
    r"\bno thanks?|not interested|already (?:have|got|work)|(?:i'm|we're) (?:good|all set)|"
    r"i'll pass"
)
_OFFERS = re.compile(  # what is no longer said to somebody who said no
    r"\bversion|autre (?:moment|passage|clip)|"
    r"je (?:te|vous) (?:monte|fais|coupe|envoie|prepare|montre)|"
    r"\b(?:another|other (?:version|cut)|i can (?:cut|do|send)|i could (?:cut|do|send))\b"
)
_ABOUT_THE_CLIP = re.compile(  # a sentence that says a clip was made, or whose it is
    r"\bclips?\b|\bmont(?:e|ee|es|ees|er|age)\b|\bcoup(?:e|ee|es)\b|\bsecondes?\b|\bextrait|"
    r"\ba (?:toi|vous)\b|pour (?:toi|vous)|cadeau|"
    r"\b(?:clipped|cut|seconds?|yours|edit(?:ed)?)\b|-second\b"
)
_BEGINS_WITH_A_SCRAP = re.compile(  # "it starts with", then words in quotes instead of a scene
    r"(?:commenc\w+|demarr\w+|ouvre\w*|part\w*|attaqu\w+|debut\w+)\s+(?:direct\w*\s+)?"
    r"(?:par|sur|de|du|avec|a)\s+(?:(?:ton|ta|tes|votre|vos|le|la|les|un|une|ce|cette)\s+)?[«“\"]|"
    r"(?:start|open|begin|kick)\w*\s+(?:right\s+|off\s+)?(?:with|on)\s+(?:(?:your|the|a)\s+)?[«“\"]"
)
_LONG = re.compile(r"\b(\d{1,3})[ \u00a0\u202f-]?(?:s\b|sec\w*)")
_MINE = re.compile(r"\b(?:je|nous|on a|moi|i|i've|we)\b|\bj'")  # whoever writes, not the video
_HOLE = re.compile(r"\[[^\[\]\n]{2,60}\]")  # what only the sender knows: "[ton prix]"


@dataclass(frozen=True)
class Letter:
    """A message, or an e-mail when it has a subject."""

    text: str
    subject: str = ""
    door: str = ""  # the way in it was written with


def fold(text: str) -> str:
    """Without accents, capitals, nor the three ways of drawing an apostrophe."""
    plain = unicodedata.normalize("NFD", text.replace("\u2019", "'").replace("\u02bc", "'"))
    return "".join(c for c in plain if not unicodedata.combining(c)).casefold()


def words(text: str) -> list[str]:
    return _WORD.findall(text)


def _around(text: str, match: re.Match[str]) -> str:
    """The sentence of the text these words are in."""
    start = max(text.rfind(mark, 0, match.start()) for mark in ".!?\n") + 1
    ends = [at for mark in ".!?\n" if (at := text.find(mark, match.end())) >= 0]
    return text[start : min(ends, default=len(text))]


def heard_in(quote: str, heard: str) -> bool:
    """Whether these words were said, in this order, a hesitation apart."""
    want, said = [fold(w) for w in words(quote)], [fold(w) for w in words(heard)]
    if not want:
        return True
    size = len(want)
    return any(
        difflib.SequenceMatcher(None, want, said[i : i + size + 2], autojunk=False).ratio()
        >= LIKE_SAID
        or want == said[i : i + size]
        for i in range(max(1, len(said) - size + 1))
    )


def twins(a: Letter, b: Letter) -> bool:
    one, two = ([fold(w) for w in words(x.text)] for x in (a, b))
    return difflib.SequenceMatcher(None, one, two, autojunk=False).ratio() > TWINS


def _said(case: Case) -> str:
    cuts = " ".join(cut.heard for cut in case.cuts)
    said = " ".join([cuts, case.around, *(one.words for one in case.others)])
    return " ".join([said, case.title, _as_titled(said, case)])


def _as_titled(said: str, case: Case) -> str:
    """What was said, with the names written as the title writes them: a transcript hears a
    name its own way, and quoting it rightly is not inventing a word."""
    right = [w for w in words(f"{case.title} {case.to.name}") if len(w) >= 5 and w[0].isupper()]
    if not right:
        return ""

    def named(word: str) -> str:
        for name in right:
            a, b = fold(word), fold(name)
            if a[0] == b[0] and a != b and difflib.SequenceMatcher(None, a, b).ratio() >= 0.7:
                return name
        return word

    spelt = [named(w) if len(w) >= 5 and w[0].isupper() else w for w in words(said)]
    return " ".join(spelt) if spelt != words(said) else ""


def _strangers(text: str, known: str) -> list[str]:
    """Names in the message that nobody gave to the writer."""
    given = {part for w in words(known) for part in (fold(w), *fold(w).split("'"))}
    found = []
    for match in _WORD.finditer(text):
        word, before = match.group(), text[: match.start()].rstrip(" \t\u00a0\u202f")
        starts = not before or before[-1] in ".!?:«»“”\"\n(…"
        plain = fold(word).split("'")[-1]
        mine = word.split("'")[0] == "I"  # "I'll", "I've": English writes them with a capital
        if word[:1].isupper() and len(word) > 1 and not starts and not mine:
            if plain not in given and fold(word) not in given and plain not in _HOUSES:
                found.append(word)
    return found


def _counted(text: str) -> set[float]:
    """The numbers of a text, minutes apart, in figures as in words."""
    rest = _TIME.sub(" ", text)
    return numbers_in(rest) | {_ENGLISH[w] for w in words(fold(rest)) if w in _ENGLISH}


def _numbers(text: str, known: str) -> list[str]:
    """Minutes and figures the writer was not given."""
    times = {m.group(1) for m in _TIME.finditer(known) if m.group(1)}
    wrong = [m.group() for m in _TIME.finditer(text) if m.group(1) and m.group(1) not in times]
    return wrong + [f"{n:g}" for n in sorted(_counted(text) - _counted(known) - _SMALL)]


def _telling(text: str) -> set[str]:
    """The words and figures that belong to one video and not to any other."""
    plain = {fold(word).split("'")[-1] for word in words(text)}
    return {w for w in plain if (len(w) > 3 or (len(w) > 1 and w.isdigit())) and w not in _EMPTY}


def _grounded(letter: Letter, case: Case) -> bool:
    """Whether whoever wrote this has seen the clip: its minute, or what is in it."""
    known, said = told(case), _said(case)
    if any(m.group(1) in known for m in _TIME.finditer(letter.text) if m.group(1)):
        return True
    if any(len(words(q)) >= GROUND and heard_in(q, said) for q in _QUOTED.findall(letter.text)):
        return True
    seen = _telling(f"{said} {case.scene} {case.catches} {' '.join(voices(case))}")
    seen -= _telling(f"{case.to.name} {case.channel}")
    # a clip where almost nothing is said has few words of its own: half of them is all of it
    return len(_telling(letter.text) & seen) >= min(GROUND, max(1, len(seen) // 2))


def declines(answer: str) -> bool:
    """Whether what they answered is a no. The writer says so too; these are the plain ones."""
    return bool(_DECLINES.search(fold(answer)))


def flaws(
    letter: Letter, case: Case, road: Road, *, kind: str = "first", declined: bool = False
) -> list[str]:
    """What to correct, in sentences written for the writer. Nothing when the message can go.
    ``declined``: they said no, and the message only takes it."""
    # Neither what was written to others nor what is in doubt is known of this one.
    elsewhere, case = case.elsewhere, replace(case, elsewhere=(), doubt="")
    text, known, french = letter.text.strip(), told(case), case.language.startswith("fr")
    if kind == "reply":  # the place it leaves is filled by hand, whatever is written in it
        text = _HOLE.sub("cela", text)
    bare = _QUOTED.sub(" ", text)  # what the sender says, without the words of the video
    plain, plain_known = fold(bare), fold(known)
    found = []

    count = len(words(text))
    if not road.least <= count <= road.most:
        found.append(f"{count} mots : il en faut entre {road.least} et {road.most}")
    if len(text) > road.chars:
        found.append(f"{len(text)} signes : {road.chars} au plus")

    for pattern, why in WORN.get("fr" if french else case.language[:2], ()):
        for match in re.finditer(pattern, plain):
            word = match.group()
            theirs = kind == "reply" or not (" " in word or "'" in word)
            theirs = theirs or (why in LIVED and not _MINE.search(_around(plain, match)))
            if not theirs or word not in plain_known:
                found.append(f"« {word} » : {why}")
    for pattern, why in (
        (_PEOPLE, "promet ou compte des vues"),
        (_MONEY, "parle d'argent"),
        (_WHEN, "un jour ou un ordre qu'on ne t'a pas donné"),
    ):
        found += [
            f"« {m.group()} » : {why}"
            for m in pattern.finditer(plain)
            if m.group() not in plain_known
        ]

    for quote in _QUOTED.findall(text):
        if not heard_in(quote, _said(case)) and not heard_in(quote, case.answer or "-"):
            found.append(f"« {quote} » n'est pas dit dans la vidéo : reprends les mots exacts")
    found += [f"{n} : chiffre ou minute qu'on ne t'a pas donné" for n in _numbers(text, known)]
    found += [f"{name} : nom qu'on ne t'a pas donné" for name in _strangers(text, known)]
    if kind != "reply" and _YOU_SAY.search(plain) and not speaks(case):
        others = " et ".join(voices(case))
        found.append(
            f"c'est {others} qu'on entend, pas la personne à qui tu écris"
            if others
            else "on ne sait pas qui parle : raconte la scène ou écris « on entend »"
        )
    found += _put_in_mouth(text, case)

    if kind == "first":
        for quote in _QUOTED.findall(text):  # one word of theirs in quotes sounds like a jibe
            if len(words(quote)) < WHOLE and fold(quote) not in fold(case.title):
                found.append(f"« {quote} » : trop court pour une citation, dis-le sans guillemets")
        after_hello = fold(_past_hello(bare, case))
        quoted = _past_hello(text, case)[:1] in "«“\""  # their own words first: it is the video
        mine = re.match(r"(?:je|j'|nous|moi|mon|ma|mes|i|i'm|i've|we|my)\b|j'", after_hello)
        if mine and not quoted:
            found.append("les premiers mots parlent de celui qui écrit : commence par la vidéo")
        if not _grounded(letter, case):
            found.append("rien ne montre qu'on a vu le passage : la minute, ou des mots entendus")
        here, send = bool(_HERE.search(plain)), bool(_SEND.search(_question(plain)))
        long = case.cuts[0].shown
        if any(int(n) != long for n in _LONG.findall(plain)):
            found.append(f"le clip dont tu parles dure {long} secondes")
        if road.carries and not here:
            found.append("le clip est juste en dessous du message : dis-le")
        asks = _question(plain)
        if road.carries and re.search(r"envo[iy]|\bsend\b", asks) and not _ELSE.search(asks):
            found.append("le clip est déjà là : la question porte sur la suite")
        if not road.carries and _WITH_IT.search(plain):
            found.append("le clip n'est pas avec ce message : il part après sa réponse")
        if not road.carries and _OTHER_VERSION.search(plain):
            found.append("un seul clip dans ce message : ne parle pas de l'autre version")
        if not road.carries and not send:
            found.append("la question demande si on peut lui envoyer le clip")

    elif kind != "reply" and not _HERE.search(plain):
        found.append("le clip est juste en dessous du message : dis-le")
    if kind == "again" and _ABOUT_THE_FIRST.search(plain):
        found.append("ne parle pas du premier message : apporte la deuxième version")
    if kind == "again" and not _ANOTHER.search(plain):
        found.append("dis que c'est une autre version du clip")

    if french and (_FAR if case.to.close else _CLOSE).search(plain):
        found.append("tutoie" if case.to.close else "vouvoie")
    if _BEGINS_WITH_A_SCRAP.search(fold(text)):
        found.append(
            "ne dis pas par quels mots il commence : raconte ce qu'on y voit d'abord, qui fait "
            "quoi, en une phrase entière"
        )
    if kind == "first":
        found += _signed(text, road, case)
    # Only where a stranger is written to: after that, they are in a conversation.
    seen = (*shown(case, road, kind), *STOCK)
    again = kind == "first" and said_before(text, case, seen, elsewhere)
    if again:
        found.append(
            f"« {again} » : ces mots sont déjà dans un message écrit à quelqu'un d'autre, ou dans "
            "un exemple. Dis-le autrement, aussi simplement"
        )
    found += _shape(text, bare, road, letter, case, kind, declined)
    return list(dict.fromkeys(found))


def _signed(text: str, road: Road, case: Case) -> list[str]:
    """Where a name weighs. An e-mail is signed. LinkedIn shows who writes. Elsewhere a first
    name alone may end the message: whatever follows it reads as an advert."""
    name = fold(case.sender.name)
    if not name or road.key == "email":
        return []
    plain = fold(text).rstrip(" .!\n")
    if road.key == "note" and re.search(rf"\b{re.escape(name)}\b", plain):
        return ["LinkedIn affiche déjà qui écrit : enlève le nom, la place sert à la vidéo"]
    if re.search(rf"[.!?»”\"]\s*{re.escape(name)}\s*,[^.?!]{{1,40}}$", plain):
        return ["signe du prénom seul : ce qui le suit fait publicité"]
    return []


def _template(text: str, case: Case) -> list[str]:
    """What a message says of the clip, as anybody could have received it: sentence after
    sentence, no quoted word, no figure, no name. What happens in the video is never the same
    twice; who writes, the question and the offer to stop are the same every time, and rightly
    so. All of that is left out."""
    name, mine = fold(case.to.name), [fold(w) for w in words(case.sender.does)]
    kept: list[str] = []
    for sentence in re.split(r"(?<=[.!?…:])\s+|\n+", _QUOTED.sub(" ", text)):
        plain = fold(sentence)
        said = [w for w in words(re.sub(r"\d+(?::\d+)+", "0", plain)) if w != name]
        about_me = bool(case.sender.name) and fold(case.sender.name) in said
        about_me = about_me or any(
            mine[i : i + 4] == said[j : j + 4]
            for i in range(len(mine) - 3)
            for j in range(len(said) - 3)
        )
        asks = plain.rstrip(" »”\"").endswith("?")  # a question may be asked twice the same way
        mould = _ABOUT_THE_CLIP.search(plain) and not (_NO.search(plain) and _LEAVE.search(plain))
        if mould and not about_me and not asks:
            kept += ["0" if w[0].isdigit() else w for w in said]
        kept.append("|")
    return kept


def said_before(
    text: str, case: Case, others: Iterable[str], sent: Iterable[str] = ()
) -> str:
    """The words of a sentence of this message that are, in a row, those of a message written to
    somebody else or of an example; or a whole sentence about the clip, however short, that
    already left as it is for somebody else (``sent``). Empty when the message is its own."""
    mine = _template(text, case)
    runs = {tuple(mine[i : i + RUN]) for i in range(len(mine) - RUN + 1)}
    whole = set(_sentences(mine))
    nobody = replace(case, to=replace(case.to, name=""))
    sent = tuple(sent)
    for other in (*sent, *others):
        if other.startswith(("À quelqu'un", "To some")):  # an example that says what it answers
            other = other.split("\n", 1)[-1]
        theirs = _template(other, nobody)
        for i in range(len(theirs) - RUN + 1):
            run = tuple(theirs[i : i + RUN])
            if "|" not in run and run in runs:
                return " ".join(run).replace(" 0 ", " … ")
        if other in sent:
            for sentence in _sentences(theirs):
                if sentence in whole:
                    return " ".join(sentence).replace(" 0 ", " … ")
    return ""


def _sentences(template: Sequence[str]) -> list[tuple[str, ...]]:
    """The sentences of a template that are long enough to be somebody's way of saying it."""
    found, now = [], []
    for word in (*template, "|"):
        if word != "|":
            now.append(word)
            continue
        if len(now) >= 4:
            found.append(tuple(now))
        now = []
    return found


def _past_hello(text: str, case: Case) -> str:
    """What comes after "Salut Nolwa," or "Nolwa,"."""
    rest = _HELLO.sub("", text, count=1).lstrip()
    name = re.escape(case.to.name)
    return re.sub(rf"^{name}\s*[,.:!]\s*", "", rest) if name else rest


def _question(plain: str) -> str:
    """The sentence that ends with the question mark."""
    asked = re.findall(r"[^.!?\n]*\?", plain)
    return asked[-1] if asked else ""


def _put_in_mouth(text: str, case: Case) -> list[str]:
    """Words somebody else says in the video, given to the person written to."""
    found = []
    for match in _QUOTED.finditer(text):
        before = fold(text[max(0, match.start() - 40) : match.start()])
        if not _YOU_SAY.search(before):
            continue
        for passage in [p for cut in case.cuts for p in cut.passages] + list(case.others):
            other = passage.who and passage.who.split()[0] != (case.to.name.split() or [""])[0]
            if other and heard_in(match.group(1), passage.words):
                found.append(f"c'est {passage.who} qui dit « {match.group(1)} »")
                break
    return found


def _shape(
    text: str, bare: str, road: Road, letter: Letter, case: Case, kind: str, declined: bool = False
) -> list[str]:
    found = []
    asked = bare.count("?")
    if declined:  # a no is enough, always
        if asked or _OFFERS.search(fold(bare)):
            found.append("c'est un non : aucune question, et on ne propose plus rien")
        if len(words(text)) > AFTER_A_NO or len(re.findall(r"[.!…](?:\s|$)", bare)) > 2:
            found.append("c'est un non : deux phrases, pas plus")
    elif asked != 1:
        found.append(f"{asked} questions : il en faut une, à la fin")
    elif not letter.subject and len(words(bare.rsplit("?", 1)[1])) > AFTER_QUESTION:
        found.append("la question vient à la fin, juste avant le nom")
    if bare.count("!") > 1:
        found.append("un point d'exclamation au plus")
    if re.search("[\u2014\u2013;]", text):
        found.append("ni tiret long ni point-virgule")
    if _LINK.search(text):
        found.append("ni lien, ni arobase, ni mot-dièse : l'app ajoute ce qu'il faut")
    if _LIST.search(text):
        found.append("ni liste ni gras")
    if any(unicodedata.category(c) == "So" or ord(c) > 0x1F000 for c in text):
        found.append("pas d'emoji")
    if road.key == "email" and kind == "first":
        size = len(words(letter.subject))
        if not SUBJECT[0] <= size <= SUBJECT[1] or len(letter.subject) > SUBJECT_CHARS:
            found.append(f"objet de {size} mots : entre {SUBJECT[0] + 1} et {SUBJECT[1] - 1}")
        if re.search(r"[!?]|^\s*(?:re|fwd?)\s*:", letter.subject, re.I):
            found.append("objet : ni « ? », ni « ! », ni fausse réponse")
        if not _grounded(Letter(letter.subject), case) and not _near(letter.subject, case):
            found.append("l'objet dit ce qui se passe dans la vidéo, pas ce qu'on propose")
        if not (_NO.search(fold(bare)) and _LEAVE.search(fold(bare))):
            found.append("dis qu'un simple non suffit et qu'on n'écrira plus")
        if case.sender.name and fold(case.sender.name) not in fold(text):
            found.append(f"signe : {case.sender.name}")
    return found


def _near(subject: str, case: Case) -> bool:
    """A subject is too short for three words of the clip: one is enough, or the title."""
    return bool(_telling(subject) & _telling(f"{_said(case)} {case.scene} {case.catches}"))
