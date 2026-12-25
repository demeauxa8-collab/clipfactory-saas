"""What an interrupted video already has, as the delivery of the editor reads it. Its files and its
rows are tested on PostgreSQL (tests/integration/worker/test_v4_delivery.py)."""

from v4_story import material

from app.pipeline.v4 import product
from app.pipeline.v4.cut import Cut
from app.pipeline.v4.ideas import Idea
from app.pipeline.v4.run import Story, Version
from app.pipeline.v4.voice import Piece, lay

M = material()  # twelve sentences of six words
EVERY = ((0, len(M.transcript.words) - 1),)


def version(name, *sentences):
    """A clip that says these sentences of the episode, in this order."""
    pieces = [Piece(6 * first, 6 * last + 5) for first, last in sentences]
    voice = lay(M, pieces)
    cut = Cut(Idea(0, "droit", "", pieces, voice, EVERY), pieces, voice)
    return Version(name, "", "", 0.0, cut, None, [])


def story(name, *versions):
    return Story(name, versions[0].cut.idea, 0.0, list(versions))


def test_a_story_is_saved_whichever_of_its_versions_its_row_shows():
    # its second version begins on another sentence and keeps a third of the first one
    told = story("1a", version("1a/o1", (0, 8)), version("1a/o2", (8, 8), (4, 5)))
    another = story("2a", version("2a/o1", (9, 11)), version("2a/o2", (11, 11), (9, 10)))
    # the first one could not be rendered, or its owner already prefers the second: the row of the
    # clip shows the second one
    rows = [product._spans(told.versions[1])]
    assert product.saved_already(told, rows)
    assert not product.saved_already(another, rows)
    assert not product.saved_already(told, [])
