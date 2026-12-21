import pytest

from app.pipeline.effects.captions import (
    STOPWORDS,
    CaptionWord,
    lexical,
    plan_caption_groups,
    write_pop_ass,
)
from app.pipeline.effects.settings import EffectsSettings

SETTINGS = EffectsSettings()


def test_group_pop_keyword_timing_and_tool_words(tmp_path):
    text = "le secret 2026 de la réussite et vos choix jamais votre peur".split()
    words = tuple(CaptionWord(i, t, i * 0.3, i * 0.3 + 0.28) for i, t in enumerate(text))
    groups = plan_caption_groups(words, "secret réussite peur", SETTINGS)
    assert groups[0].keyword_id == 1
    assert all(g.keyword_id is None for g in groups[1:3])
    assert all(
        90 <= g.bounds[0] < g.bounds[2] <= 990 and 260 <= g.bounds[1] < g.bounds[3] <= 1660
        for g in groups
    )
    for g in groups:
        if g.keyword_id is not None:
            assert lexical(words[g.keyword_id].text) not in STOPWORDS
    out = tmp_path / "captions.ass"
    write_pop_ass(groups, out, SETTINGS)
    ass = out.read_text()
    assert r"\t(0,90,\fscx106\fscy106)" in ass
    assert r"\fscx100\fscy100" in ass
    assert "&H76E600&" in ass and "&H0AD6FF&" in ass
    write_pop_ass(groups, out, SETTINGS, animated=False)
    assert r"\t(" not in out.read_text()


def test_limits_long_words_pauses_escaping_and_bad_clocks(tmp_path):
    words = (
        CaptionWord(0, "Extraordinairement", 0, 0.05),
        CaptionWord(1, r"{\pos(0,0)}", 0.05, 0.1),
        CaptionWord(2, "bonjour", 1, 1.3),
    )
    groups = plan_caption_groups(words, "bonjour", SETTINGS)
    assert len(groups) == 2
    out = tmp_path / "safe.ass"
    write_pop_ass(groups, out, SETTINGS)
    assert r"{\POS(0,0)}" not in out.read_text()
    with pytest.raises(ValueError, match="non_monotonic"):
        plan_caption_groups(
            (CaptionWord(1, "first", 0.2, 0.5), CaptionWord(2, "bad", 0.1, 1)), "", SETTINGS
        )
    with pytest.raises(ValueError, match="cannot_fit"):
        plan_caption_groups((CaptionWord(0, "X" * 300, 0, 1),), "", SETTINGS)
    assert plan_caption_groups((), "", SETTINGS) == ()
    with pytest.raises(ValueError):
        CaptionWord(0, "word", 1, 0)
    assert lexical(" RÉUSSITE! ") == "réussite"
