"""Which clips an interrupted video already has. The rows themselves are tested on PostgreSQL."""

import pytest

from app.pipeline.clip_store import shown_again


@pytest.mark.parametrize(
    ("spans", "repeats"),
    [
        ([(10.0, 30.0)], True),
        # the same story, begun by another sentence of it
        ([(24.0, 27.0), (10.0, 24.0)], True),
        # half of it elsewhere: another clip
        ([(20.0, 30.0), (60.0, 70.0)], False),
        ([(30.0, 50.0)], False),
        ([], False),
    ],
)
def test_a_clip_repeats_another_when_most_of_it_was_already_shown(spans, repeats):
    saved = [[(100.0, 130.0)], [(10.0, 20.0), (20.0, 30.0)]]
    assert shown_again(spans, saved) is repeats
