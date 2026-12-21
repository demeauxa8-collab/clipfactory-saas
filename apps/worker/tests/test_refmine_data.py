import datetime as dt
import json

import httpx
import pytest
from test_refmine_core import _reading

from app.refmine.discovery import Query, discover, french_score, is_french, snapshot
from app.refmine.ranking import Eligibility, score_rows, select_niche
from app.refmine.store import ResearchStore
from app.refmine.subtitles import agreement, normalize, parse_json3
from app.refmine.synthesis import compare, fisher_p, mann_whitney_p
from app.refmine.youtube_api import (
    ChannelRecord,
    VideoRecord,
    YouTubeApiError,
    YouTubeDataApi,
    channel_from_item,
    parse_duration,
    video_from_item,
)


def _video_item(
    vid,
    channel="UCa",
    views=1000,
    duration="PT40S",
    width=720,
    height=1280,
    published="2026-11-01T10:00:00Z",
    lang="fr",
    title="Comment j'ai lancé mon business",
):
    return {
        "id": vid,
        "snippet": {
            "channelId": channel,
            "channelTitle": "Chaîne " + channel,
            "title": title,
            "description": "",
            "publishedAt": published,
            "defaultAudioLanguage": lang,
            "tags": ["business"],
        },
        "statistics": {"viewCount": str(views), "likeCount": "10", "commentCount": "2"},
        "contentDetails": {"duration": duration},
        "player": {"embedWidth": str(width), "embedHeight": str(height)},
    }


def _channel_item(cid, subs=5000, uploads="UU1"):
    return {
        "id": cid,
        "snippet": {"title": "Chaîne " + cid, "country": "FR"},
        "statistics": {
            "subscriberCount": str(subs),
            "hiddenSubscriberCount": False,
            "videoCount": "10",
            "viewCount": "100000",
        },
        "contentDetails": {"relatedPlaylists": {"uploads": uploads}},
    }


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("PT1M44S", 104),
        ("PT42S", 42),
        ("PT1H2M3S", 3723),
        ("P1DT1S", 86401),
        ("", None),
        ("P", None),
        ("PT", None),
        ("garbage", None),
    ],
)
def test_parse_duration(value, seconds):
    assert parse_duration(value) == seconds


def test_video_and_channel_parsing():
    record = video_from_item(_video_item("abcdefghijk"))
    assert record.duration_s == 40 and record.views == 1000 and record.vertical is True
    assert video_from_item(_video_item("x", width=1280, height=720)).vertical is False
    live = _video_item("y")
    live["contentDetails"] = {}
    assert video_from_item(live) is None
    hidden = _channel_item("UCb")
    hidden["statistics"]["hiddenSubscriberCount"] = True
    assert channel_from_item(hidden).subscribers is None
    assert channel_from_item(_channel_item("UCc")).uploads_playlist == "UU1"


def test_api_counts_units_and_refuses_beyond_budget():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        assert request.url.params["key"] == "k"
        if request.url.path.endswith("/search"):
            return httpx.Response(
                200, json={"items": [{"id": {"videoId": "v1"}, "snippet": {"channelId": "UCa"}}]}
            )
        return httpx.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}})

    api = YouTubeDataApi("k", unit_budget=150, transport=httpx.MockTransport(handler))
    hits, token = api.search("q", order="viewCount", published_after="2025-01-01T00:00:00Z")
    assert [h.video_id for h in hits] == ["v1"] and token is None
    assert api.units_used == 100
    with pytest.raises(YouTubeApiError, match="unit_budget"):
        api.search("q", order="viewCount", published_after="2025-01-01T00:00:00Z")
    with pytest.raises(YouTubeApiError, match="quotaExceeded"):
        api.videos(["v1"])
    assert api.units_used == 101  # a refused call still costs its unit


class FakeApi:
    def __init__(self):
        self.units_used = 0
        self.items = {
            "s1": _video_item("s1", "UCa", views=90000),
            "s2": _video_item("s2", "UCb", views=50, width=1280, height=720),
            "f1": _video_item("f1", "UCa", views=300),
            "f2": _video_item("f2", "UCa", views=200),
        }

    def search(self, query, *, order, published_after, page_token=None):
        from app.refmine.youtube_api import SearchHit

        self.units_used += 100
        return [SearchHit("s1", "UCa", 0), SearchHit("s2", "UCb", 1)], None

    def videos(self, ids):
        self.units_used += 1
        return [video_from_item(self.items[i]) for i in ids if i in self.items]

    def channels(self, ids):
        self.units_used += 1
        return [channel_from_item(_channel_item(c, uploads="UU" + c)) for c in ids]

    def recent_uploads(self, playlist, limit=50):
        self.units_used += 1
        return ["s1", "f1", "f2"] if playlist == "UUUCa" else []


def test_discover_scrolls_only_accounts_with_vertical_shorts_and_snapshot(tmp_path):
    store = ResearchStore(tmp_path / "r.sqlite")
    api = FakeApi()
    run = store.start_run("discover", {})
    result = discover(
        api,
        store,
        [Query("business", "infopreneur")],
        run_id=run,
        published_after="2025-01-01T00:00:00Z",
        orders=("viewCount",),
        log=lambda r: None,
    )
    assert result["channels_scrolled"] == 1  # UCb only posted a horizontal video
    assert result["feed_videos"] == 2
    rows = {r["video_id"]: r for r in store.latest_videos()}
    assert set(rows) == {"s1", "s2", "f1", "f2"}
    assert rows["f1"]["discovered"] == [("infopreneur", "channel_feed")]
    assert rows["s1"]["subscribers"] == 5000
    snap_run = store.start_run("snapshot", {})
    assert snapshot(api, store, run_id=snap_run, log=lambda r: None)["videos"] == 4


def test_store_velocity_and_readings(tmp_path):
    store = ResearchStore(tmp_path / "r.sqlite")
    record = video_from_item(_video_item("v1", views=100))
    store.upsert_videos([record], "run")
    store.db.execute("UPDATE video_snapshots SET taken_at='2026-12-01T00:00:00+00:00'")
    store.db.execute(
        "INSERT INTO video_snapshots VALUES ('v1', '2026-12-03T00:00:00+00:00', 500, 1, 1, 'r2')"
    )
    assert store.velocity("v1") == pytest.approx(200)
    assert store.latest_videos()[0]["views"] == 500
    analysis = store.add_analysis(
        {
            "video_id": "v1",
            "source": "u",
            "model": "m",
            "analyzer_version": "x",
            "ok": True,
            "reading": {"a": 1},
            "cost_usd": 0.01,
        }
    )
    assert store.readings("x")["v1"]["analysis_id"] == analysis
    assert store.readings("other") == {}
    store.save_selection(
        "sel", [{"id": "v1", "niche": "n", "tier": "top", "rank": 1, "score": 1.0}]
    )
    assert store.selection("sel")[0]["id"] == "v1"
    store.close()
    with pytest.raises(RuntimeError):
        reopened = ResearchStore(tmp_path / "r.sqlite")
        reopened.db.execute("UPDATE meta SET value='99' WHERE key='schema_version'")
        reopened.db.commit()
        ResearchStore(tmp_path / "r.sqlite")


def test_french_detection():
    assert french_score("Comment j'ai créé mon entreprise avec 0 €") > 0.8
    assert french_score("How I built my business with no money") < 0.2
    assert is_french("fr-FR", "How I built it")
    assert not is_french("en", "Comment j'ai fait")
    assert is_french(None, "Pourquoi tu dois arrêter de faire ça")


def _row(
    vid,
    channel,
    views,
    published="2026-10-01T00:00:00Z",
    subs=10000,
    duration=40,
    niche="infopreneur",
    width=720,
    height=1280,
    title="Comment réussir dans la vie",
):
    return {
        "video_id": vid,
        "channel_id": channel,
        "views": views,
        "published_at": published,
        "subscribers": subs,
        "duration_s": duration,
        "embed_width": width,
        "embed_height": height,
        "audio_language": "fr",
        "title": title,
        "description": "",
        "discovered": [(niche, "search:viewCount")],
        "taken_at": "2026-12-21T00:00:00+00:00",
    }


def test_score_and_select_respect_eligibility_caps_and_contrast_rules():
    as_of = dt.datetime(2026, 12, 21, tzinfo=dt.UTC).timestamp()
    rows = [
        _row("a1", "A", 900000),
        _row("a2", "A", 800000),
        _row("a3", "A", 700000),
        _row("b1", "B", 50000),
        _row("c1", "C", 10, subs=200),
        _row("d1", "D", 20),
        _row("h1", "H", 10**7, width=1280, height=720),
        _row("l1", "L", 10**7, duration=300),
        _row("n1", "N", 10**7, published="2026-12-15T00:00:00Z"),
        _row("e1", "E", 10**7, title="How to get rich fast", niche="infopreneur"),
        _row("x1", "X", 10**7, niche="other"),
    ]
    rows[9]["audio_language"] = None
    scored, rejected = score_rows(rows, as_of, Eligibility(), ["infopreneur"])
    assert rejected == {"not_vertical": 1, "duration": 1, "age": 1, "language": 1, "no_niche": 1}
    top, bottom = select_niche(scored, "infopreneur", top_n=3, bottom_n=2, per_channel_cap=2)
    assert [r["video_id"] for r in top] == ["a1", "a2", "b1"]  # cap of 2 for channel A
    # c1 is excluded from the contrast group: its channel has under 1000 subscribers.
    assert [r["video_id"] for r in bottom] == ["d1", "a3"]
    assert all(0 <= r["score"] <= 1 for r in scored)


def test_scrolled_videos_need_a_niche_keyword():
    from app.refmine.ranking import primary_niche

    feed = _row("f", "F", 10)
    feed["discovered"] = [("infopreneur", "channel_feed")]
    feed["tags"] = []
    assert primary_niche(feed, ["infopreneur"], {"infopreneur": ["business"]}) is None
    feed["title"] = "Mon BUSINESS à 19 ans"
    assert primary_niche(feed, ["infopreneur"], {"infopreneur": ["business"]}) == "infopreneur"
    found = _row("s", "S", 10, title="Recette de cuisine")
    found["tags"] = []
    assert primary_niche(found, ["infopreneur"], {"infopreneur": ["business"]}) == "infopreneur"


def test_parse_json3_and_agreement(tmp_path):
    path = tmp_path / "v.fr-orig.json3"
    path.write_text(
        json.dumps(
            {
                "events": [
                    {
                        "tStartMs": 0,
                        "segs": [{"utf8": "j'ai"}, {"utf8": " levé", "tOffsetMs": 400}],
                    },
                    {"tStartMs": 1000, "segs": [{"utf8": "\n"}]},
                    {
                        "tStartMs": 1200,
                        "segs": [{"utf8": "500"}, {"utf8": " millions", "tOffsetMs": 300}],
                    },
                    {"tStartMs": 3200, "segs": [{"utf8": "d'euros"}]},
                    {"tStartMs": 5000, "segs": [{"utf8": "ensuite"}]},
                ]
            }
        )
    )
    tokens = parse_json3(path)
    assert [t.text for t in tokens][:2] == ["j'ai", "levé"]
    assert normalize("J\u2019ai levé") == ["j", "ai", "levé"]
    perfect = agreement("J'ai levé 500 millions d'euros", tokens)
    assert perfect.recall == 1 and perfect.precision == 1
    wrong = agreement("Bonjour à tous", tokens)
    assert wrong.f1 == 0
    assert agreement("", []).f1 == 1


def test_compare_and_small_sample_tests():
    from app.refmine.schema import ShortReading

    top = [ShortReading.model_validate(_reading()) for _ in range(5)]
    bottom = [
        ShortReading.model_validate(_reading(hook_text_on_screen="", cut_times_s=[]))
        for _ in range(5)
    ]
    result = compare(top, bottom)
    assert result["binary"]["hook_text_present"]["top"] == [5, 5]
    assert result["binary"]["hook_text_present"]["bottom"] == [0, 5]
    assert result["binary"]["hook_text_present"]["p_fisher"] < 0.01
    assert result["numeric"]["cuts_per_10s"]["top"]["median"] == pytest.approx(4.0)
    assert fisher_p(2, 4, 2, 4) == pytest.approx(1.0)
    assert mann_whitney_p([1, 2, 3, 4, 5], [6, 7, 8, 9, 10]) < 0.02
    assert mann_whitney_p([1, 2], [3, 4]) is None


def test_channel_record_type_is_exported():
    assert ChannelRecord.__name__ == "ChannelRecord" and VideoRecord.__name__ == "VideoRecord"
