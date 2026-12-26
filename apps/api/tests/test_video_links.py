import json
from pathlib import Path

import pytest

from app.services import video_links

VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
# The site reads the same list (apps/web/lib/workspace/video.test.ts).
LINKS = json.loads((Path(__file__).parents[3] / "tests/video_links.json").read_text())


@pytest.mark.parametrize("known", LINKS, ids=lambda known: known["link"])
def test_every_link_to_a_video_is_the_same_video_and_nothing_else_is_one(known):
    assert video_links.plain(known["link"]) == (VIDEO if known["video"] else None)
    if known["video"]:
        assert video_links.short(known["link"]) == "youtu.be/dQw4w9WgXcQ"


@pytest.mark.parametrize(
    ("link", "name"),
    [
        ("https://vimeo.com/123456789?share=copy", "vimeo.com/123456789"),
        ("https://www.youtube.com/@quelquun/videos", "youtube.com/@quelquun/videos"),
        ("https://user:pass@youtu.be/dQw4w9WgXcQ", "youtu.be/dQw4w9WgXcQ"),
        ("https://youtu.be/trop-court", "youtu.be/trop-court"),
        ("https://vimeo.com/" + "a" * 200, ("vimeo.com/" + "a" * 200)[:80]),
    ],
)
def test_anything_else_has_a_name_and_no_address(link, name):
    assert video_links.plain(link) is None
    assert video_links.short(link) == name
