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


def version(name, *sentences, episode=M):
    """A clip that says these sentences of the episode, in this order."""
    pieces = [Piece(6 * first, 6 * last + 5) for first, last in sentences]
    voice = lay(episode, pieces)
    cut = Cut(Idea(0, "droit", "", pieces, voice, EVERY), pieces, voice)
    return Version(name, "", "", 0.0, cut, None, [])


def story(name, *versions):
    return Story(name, versions[0].cut.idea, 0.0, list(versions))


def test_every_passage_of_a_clip_is_kept_whole():
    """Its owner reads it beside the film, and a message to somebody may quote it."""
    told = version("1a/o1", (0, 11))
    [segment] = product._segments(M, told)
    assert segment["transcript_excerpt"] == M.said((0, 71)) and len(M.said((0, 71))) > 280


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


def test_a_passage_says_when_it_starts_in_the_clip():
    """The player goes to a passage by that number, and the silences cut out before it count."""
    quiet = material(gaps={1: 1.5})  # nobody speaks for a while after the second sentence
    told = version("1a/o1", (0, 2), (5, 7), (3, 3), episode=quiet)
    voice, segments = told.cut.voice, product._segments(quiet, told)
    for n, segment in enumerate(segments):
        first = next(word for word in voice.spoken if word.piece == n)
        assert segment["at"] <= first.at < segment["at"] + 0.5
    assert segments[0]["at"] == 0
    # the lengths of the passages in the video would send the player more than a second too far
    in_the_video = segments[0]["end"] - segments[0]["start"]
    assert segments[1]["at"] < in_the_video - 1
