"""A fictional episode shared by the montage tests, and the story told to the
editor as its example, rebuilt with its own word numbers and its silences."""

import re
from itertools import pairwise

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline.montage_editor import EXAMPLE_EXTRACT
from app.pipeline.voice_clock import removable_pauses

# Six words each: 2.9 s per sentence at two words per second.
EPISODE = [
    "On a ouvert la boutique seuls.",               # U0001, words 0-5
    "Personne ne croyait à notre idée.",            # U0002, words 6-11
    "Le premier mois fut une catastrophe.",         # U0003, words 12-17
    "On a perdu dix mille euros.",                  # U0004, words 18-23
    "Et puis un client est revenu.",                # U0005, words 24-29
    "Il a commandé deux cents boîtes.",             # U0006, words 30-35
    "Là on a compris notre erreur.",                # U0007, words 36-41
    "On vendait trop cher trop vite.",              # U0008, words 42-47
    "Alors on a changé les prix.",                  # U0009, words 48-53
    "Le mois suivant tout a changé.",               # U0010, words 54-59
    "Aujourd'hui on emploie vingt personnes ici.",  # U0011, words 60-65
    "Voilà ce que personne ne raconte.",            # U0012, words 66-71
]


def talk(sentences, *, gaps=None):
    """One ASR segment per sentence; the words carry no punctuation of their own."""
    words, segments, t = [], [], 0.0
    for index, sentence in enumerate(sentences):
        start = t
        for token in sentence.split():
            words.append(TranscriptWord(token.strip(".,!?"), t, t + 0.4))
            t += 0.5
        segments.append(TranscriptSentence(sentence, start, t - 0.1))
        t += (gaps or {}).get(index, 0.0)
    return Transcript(" ".join(sentences), words, language="fr", sentences=segments)


def example_transcript():
    """The prompt's example as a transcript: word 100 of the extract is word 100
    here, and every "/" is a real silence."""
    words = [TranscriptWord("avant", i * 0.5, i * 0.5 + 0.4) for i in range(100)]
    lines = EXAMPLE_EXTRACT.splitlines()
    clocks = [float(re.match(r"\[([\d.]+)\]", line).group(1)) for line in lines]
    for line, clock, following in zip(lines, clocks, [*clocks[1:], clocks[-1] + 2.4], strict=True):
        tokens = re.findall(r"(\d+)·(\S+(?: [!?:])?)", line)
        silence = 0.9 if line.endswith("//") or line is lines[-1] else 0.4
        length = (following - clock - silence) / len(tokens)
        for position, (number, text) in enumerate(tokens):
            assert int(number) == len(words)
            words.append(TranscriptWord(text, clock + position * length,
                                        clock + (position + 1) * length))
    return Transcript(" ".join(w.word for w in words), words, language="fr")


def silences(transcript, *, least=0.25):
    """Every gap between two words, as the sound would show it."""
    quiet = [(a.end, b.start) for a, b in pairwise(transcript.words) if b.start - a.end >= least]
    return removable_pauses(transcript, quiet)
