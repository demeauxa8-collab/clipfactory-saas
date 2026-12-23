"""Punctuated phrase index for the editorial selector (method B, ported)."""

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline.phrases import build_phrases, phrase_lines, phrase_stats, punctuation_marks

# --- a synthetic talk: sentences of 5 words, 0.5 s per word -------------------


def _talk(sentences: list[str], *, pause_after: dict[int, float] | None = None,
          word_punct: bool = False):
    """Transcript with one ASR segment per sentence; words carry punctuation
    only when word_punct (whisper-large-v3 style)."""
    words, segs, t = [], [], 0.0
    for index, sentence in enumerate(sentences):
        tokens = sentence.split()
        start = t
        for token in tokens:
            shown = token if word_punct else token.rstrip(".?!,")
            words.append(TranscriptWord(shown, t, t + 0.45))
            t += 0.5
        segs.append(TranscriptSentence(sentence, start, t - 0.05))
        t += (pause_after or {}).get(index, 0.0)
    return Transcript(" ".join(sentences), words, language="fr", sentences=segs)


SENTENCES = [
    "Voilà comment j'ai perdu tout.",            # P0
    "Et donc on a recommencé à zéro,",           # P1 (comma: not terminal)
    "avec trois clients seulement.",              # P1 continues -> terminal
    "Le premier mois était très dur.",            # P2
    "Mais le deuxième a tout changé.",            # P3 (dependent opener)
    "On a signé dix contrats en mars.",           # P4
    "Personne ne voulait nous croire alors.",     # P5
    "Aujourd'hui on emploie vingt personnes.",    # P6
    "Voilà la vraie leçon de cette histoire.",    # P7
    "Il faut tenir le premier hiver.",            # P8
    "Après tout devient plus simple vraiment.",   # P9
    "Merci à tous de nous avoir suivis.",         # P10
]


def test_punctuation_is_aligned_from_segments_onto_bare_words():
    t = _talk(SENTENCES)
    marks = punctuation_marks(t)
    assert marks[4] == "."  # "tout."
    assert marks[11] == ","  # "zéro," (no terminal: the phrase goes on)
    phrases = build_phrases(t, marks)
    assert phrases[0].text == "Voilà comment j'ai perdu tout."
    assert phrases[0].terminal and phrases[1].terminal
    assert phrases[1].text.startswith("Et donc on a recommencé à zéro, avec")
    assert len(phrases) == 11
    stats = phrase_stats(phrases, marks, len(t.words))
    assert stats.terminal_share == 1.0


def test_words_that_carry_punctuation_win_even_when_segment_clocks_lie():
    t = _talk(SENTENCES, word_punct=True)
    # large-v3: segment clocks seconds away from the words they contain.
    t.sentences = [TranscriptSentence(s.text, s.start + 30, s.end + 30) for s in t.sentences]
    phrases = build_phrases(t)
    assert phrases[0].text == "Voilà comment j'ai perdu tout."  # no doubled "."
    assert all(p.terminal for p in phrases)


def test_unpunctuated_long_speech_closes_on_a_pause_and_is_not_terminal():
    words = [TranscriptWord(f"w{i}", i * 0.5, i * 0.5 + 0.45) for i in range(120)]
    words[101] = TranscriptWord("w101", 50.5, 50.95)
    words = words[:102] + [TranscriptWord(f"v{i}", 51.5 + i * 0.5, 51.95 + i * 0.5)
                           for i in range(10)]
    t = Transcript("x", words)
    phrases = build_phrases(t, {})
    assert not phrases[0].terminal and phrases[0].to_word >= 100
    assert all(not p.terminal for p in phrases)


def test_phrase_lines_are_method_b_format():
    t = _talk(SENTENCES[:2] + SENTENCES[2:3])
    line = phrase_lines(build_phrases(t))[: 60]
    assert line.startswith("P0 [2.5s; terminal=True; clock_valid=True] Voilà comment")


def test_zero_length_word_makes_a_phrase_clock_invalid():
    t = _talk(SENTENCES[:3])
    t.words[1] = TranscriptWord(t.words[1].word, 0.5, 0.5)
    assert build_phrases(t)[0].clock_valid is False
