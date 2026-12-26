import pytest

from app.services import video_links

VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "shared",
    [
        VIDEO,
        "https://youtu.be/dQw4w9WgXcQ?si=who-shared-it&t=95",
        "https://m.youtube.com/watch?t=12&v=dQw4w9WgXcQ&list=PL1234567890",
        "https://www.youtube.com/live/dQw4w9WgXcQ?feature=share",
        "https://youtube.com/shorts/dQw4w9WgXcQ",
    ],
)
def test_every_link_to_a_video_is_the_same_video(shared):
    assert video_links.plain(shared) == VIDEO
    assert video_links.short(shared) == "youtu.be/dQw4w9WgXcQ"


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
