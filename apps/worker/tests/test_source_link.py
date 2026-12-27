"""What the worker refuses before it opens anything: the last door, whatever the API let through."""

import socket
from functools import partial

import httpx
import pytest

from app.pipeline import runner

VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
SOMEWHERE_ELSE = "https://example.com/film"


@pytest.fixture
def sites(monkeypatch):
    """``pages``: where each address sends to. ``hosts``: the machine behind a name."""
    pages, hosts, asked = {}, {}, []

    def answer(request):
        asked.append(str(request.url))
        to = pages.get(str(request.url))
        return httpx.Response(302, headers={"location": to}) if to else httpx.Response(200)

    def look_up(host, _port):
        return [(None, None, None, "", (hosts.get(host, "142.250.74.238"), 0))]

    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(answer))
    monkeypatch.setattr(runner.httpx, "AsyncClient", client)
    monkeypatch.setattr(socket, "getaddrinfo", look_up)
    return pages, hosts, asked


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "link",
    [
        VIDEO,
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1234567890&index=4",
        "https://m.youtube.com/watch?list=PL1234567890&v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ?si=who-shared-it&t=95",
        "https://youtube.com/shorts/dQw4w9WgXcQ",
        "https://www.youtube.com/live/dQw4w9WgXcQ?feature=share",
        "https://vimeo.com/123456789",
    ],
)
async def test_one_video_goes_through(sites, link):
    await runner._validate_url(link)
    assert sites[2] == [link]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "link",
    [
        "https://www.youtube.com/@quelquun",
        "https://www.youtube.com/@quelquun?from=https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/channel/UC1234567890123456789012",
        "https://www.youtube.com/playlist?list=PL1234567890",
        "https://www.youtube.com/watch?list=PL1234567890",
        "https://www.youtube.com/embed/videoseries?list=PL1234567890",
        "https://www.youtube.com/results?search_query=dQw4w9WgXcQ",
        "https://www.youtube.com/",
        "https://youtu.be/dQw4w9WgXcQ-and-more",
        "https://vimeo.com/channels/staffpicks",
        SOMEWHERE_ELSE,
        "https://youtu.be@example.com/dQw4w9WgXcQ",
        "file:///etc/passwd",
    ],
)
async def test_anything_else_is_refused_before_a_single_page_is_asked(sites, link):
    with pytest.raises(runner.PipelineFailure) as refused:
        await runner._validate_url(link)
    assert (refused.value.code, refused.value.step) == ("invalid_url", "validate_url")
    assert sites[2] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("machine", ["10.0.0.8", "127.0.0.1", "169.254.169.254", "fe80::1%en0"])
async def test_a_name_that_leads_inside_our_network_is_refused(sites, machine):
    _, hosts, asked = sites
    hosts["www.youtube.com"] = machine
    with pytest.raises(runner.PipelineFailure):
        await runner._validate_url(VIDEO)
    assert asked == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "to", [SOMEWHERE_ELSE, "http://169.254.169.254/", "ftp://youtu.be/film", VIDEO]
)
async def test_a_video_that_sends_elsewhere_is_not_followed(sites, to):
    """The last one sends to itself without end."""
    pages, _, asked = sites
    pages[VIDEO] = to
    with pytest.raises(runner.PipelineFailure):
        await runner._validate_url(VIDEO)
    assert set(asked) == {VIDEO}


@pytest.mark.asyncio
async def test_the_consent_page_of_youtube_does_not_refuse_the_video(sites):
    """In Europe a visitor without cookies is sent there first, from some pages. It is not opened:
    the download gets past it by itself."""
    pages, _, asked = sites
    pages[VIDEO] = f"https://consent.youtube.com/m?continue={VIDEO}&gl=FR"
    await runner._validate_url(VIDEO)
    assert asked == [VIDEO]
    pages[VIDEO] = "https://consent.youtube.com.example.com/m"
    with pytest.raises(runner.PipelineFailure):
        await runner._validate_url(VIDEO)


@pytest.mark.asyncio
async def test_a_video_that_moved_on_the_same_site_is_followed(sites):
    pages, hosts, asked = sites
    short, long = "https://youtu.be/dQw4w9WgXcQ", VIDEO + "&feature=youtu.be"
    pages[short] = long
    await runner._validate_url(short)
    assert asked == [short, long]
    hosts["www.youtube.com"] = "192.168.1.10"
    with pytest.raises(runner.PipelineFailure):
        await runner._validate_url(short)
