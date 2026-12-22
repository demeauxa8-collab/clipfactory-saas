from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
import respx
import yt_dlp

import app.niche.providers.ytdlp_metadata as metadata_module
import app.niche.worker as worker_module
from app.niche.budget import Budget
from app.niche.cli import dry_run
from app.niche.models import (
    Evidence,
    ResearchError,
    SubtitleCue,
    VideoAnalysis,
    add_view_velocity,
    inspiration_url,
)
from app.niche.providers.discovery import DiscoveryProvider, ThirdPartyDiscoveryProvider
from app.niche.providers.youtube import YouTubeProvider
from app.niche.providers.ytdlp_metadata import (
    YtDlpMetadataProvider,
    analyze_subtitles,
    parse_vtt,
)
from app.niche.settings import NicheSettings
from app.niche.validator import build_profile, validate_synthesis

URLS = [
    "https://www.tiktok.com/@fixture/video/1234567890123456789",
    "https://www.instagram.com/reel/FixtureAbcd/",
    "https://www.youtube.com/shorts/fixture0001",
]
VTT = """WEBVTT

00:00:00.000 --> 00:00:01.500
<b>Voici le problème</b>

00:00:01.500 --> 00:00:03.000
Regardez cette méthode

00:00:03.000 --> 00:00:06.000
La solution est accessible

00:00:25.000 --> 00:00:27.000
Abonnez-vous pour la suite
"""


@pytest.fixture
def settings():
    return NicheSettings(
        _env_file=None,
        database_url="postgresql://localhost/unused_test",
        openai_api_key="fixture",
        openrouter_api_key="fixture",
        youtube_api_key="fixture",
        exa_api_key="fixture",
        storage_backend="local",
        storage_local_dir="/tmp/niche-discovery-test",
    )


@pytest.fixture
def evidence():
    return Evidence.model_validate(dry_run("podcast", "fr")["evidence"][0])


class FakeProcess:
    def __init__(self, stdout: bytes, *, returncode=0, stalled=False):
        self.stdout, self.stderr = asyncio.StreamReader(), asyncio.StreamReader()
        self.stdout.feed_data(stdout)
        self.stderr.feed_data(b"private provider body must never escape")
        if not stalled:
            self.stdout.feed_eof()
            self.stderr.feed_eof()
        self.returncode = None if stalled else returncode
        self.killed = False
        self.done = asyncio.Event()
        if not stalled:
            self.done.set()

    async def wait(self):
        await self.done.wait()
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9
        self.stdout.feed_eof()
        self.stderr.feed_eof()
        self.done.set()


@pytest.fixture
def extractor(monkeypatch):
    calls = []

    def install(*, metadata=None, captions=VTT, returncode=0, stalled=False, raw=None):
        async def spawn(*args, **kwargs):
            calls.append(args)
            if captions is not None:
                (Path(kwargs["cwd"]) / "source.fr.vtt").write_text(captions)
            data = (
                metadata
                if metadata is not None
                else {
                    "title": "Conseils accessibles",
                    "description": "Exemple public",
                    "duration": 27.5,
                    "view_count": 2400,
                    "like_count": 70,
                    "timestamp": datetime(2026, 12, 1, tzinfo=UTC).timestamp(),
                }
            )
            process = FakeProcess(
                raw if raw is not None else json.dumps(data).encode(),
                returncode=returncode,
                stalled=stalled,
            )
            calls.append(process)
            return process

        monkeypatch.setattr(metadata_module.asyncio, "create_subprocess_exec", spawn)
        return calls

    return install


@pytest.mark.parametrize("url", URLS)
@pytest.mark.parametrize("lang", ["fr", "en"])
async def test_public_inspiration_metadata_and_no_media(settings, extractor, url, lang):
    calls = extractor()
    result = await YtDlpMetadataProvider(settings).collect(url, lang)
    assert result.source == "client_inspiration" and result.provider == "yt_dlp"
    assert result.url == url and result.metrics["duration_seconds"] == 27.5
    assert result.metrics["view_count"] == 2400 and result.metrics["views_per_day"] > 0
    assert result.fetched_at < result.expires_at <= result.fetched_at + timedelta(days=30)
    command = calls[0]
    # Parse the actual flags with the installed yt-dlp, without running extraction.
    options = yt_dlp.parse_options(list(command[3:])).ydl_opts
    assert options["skip_download"] and not options["simulate"]
    assert options["writeautomaticsub"] and options["writesubtitles"]
    assert options["noplaylist"] and options["cachedir"] is False
    assert options.get("cookiefile") is None and options.get("cookiesfrombrowser") is None
    assert "--ignore-config" in command and "--no-plugin-dirs" in command
    # A closed extractor list: "generic" would fetch any address found in a page.
    assert options["allowed_extractors"] == ["youtube", "TikTok", "Instagram", "vm.tiktok"]
    assert options["proxy"] == "" and options["js_runtimes"] == {}
    assert command[1:3] == ("-I", str(Path(metadata_module.__file__).with_name("ytdlp_guard.py")))
    assert command[-2:] == ("--", url)
    assert not Path(command[command.index("--paths") + 1]).exists()
    if lang == "fr":
        assert result.analysis.hook_text == "Voici le problème Regardez cette méthode"
        assert result.analysis.cta_text == "Abonnez-vous pour la suite"
        assert len(result.analysis.subtitle_cues) == 4
        assert result.analysis.fetched_at is not None
    else:
        assert result.analysis.subtitles_status == "unavailable"


@pytest.mark.parametrize(
    "url",
    [
        "http://www.tiktok.com/@fixture/video/123",
        "https://127.0.0.1/reel/a",
        "https://www.instagram.com.evil.example/reel/a/",
        "https://www.instagram.com/fixture/",
        "https://www.youtube.com/playlist?list=a",
        "https://user:pass@www.youtube.com/shorts/fixture0001",
        "https://www.tiktok.com/@fixture/video/123\n",
        "https://vm.tiktok.com/",
        "https://vm.tiktok.com/../@fixture/video/123",
        "https://vm.tiktok.com.evil.example/ZMfixture/",
        "https://bit.ly/fixture",
        "https://www.instagram.com:42/reel/a/",
        "https://www.tiktok.com/@fixture/video/%31",
    ],
)
async def test_invalid_urls_never_start_extractor(settings, monkeypatch, url):
    spawn = AsyncMock()
    monkeypatch.setattr(metadata_module.asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(ValueError):
        await YtDlpMetadataProvider(settings).collect(url, "fr")
    spawn.assert_not_called()


@pytest.mark.parametrize(
    "url,expected",
    [
        (
            "https://m.tiktok.com/@fixture/video/123?tracking=private",
            "https://www.tiktok.com/@fixture/video/123",
        ),
        (
            "https://instagram.com/reels/Ab_cd/?igsh=private#fragment",
            "https://www.instagram.com/reel/Ab_cd/",
        ),
        ("https://instagr.am/reel/Ab_cd/", "https://www.instagram.com/reel/Ab_cd/"),
        ("https://www.instagram.com/a.name/reel/Ab_cd/", "https://www.instagram.com/reel/Ab_cd/"),
        ("https://vm.tiktok.com/ZMfixture?_t=private", "https://vm.tiktok.com/ZMfixture/"),
        ("https://vt.tiktok.com/ZSfixture/", "https://vt.tiktok.com/ZSfixture/"),
        ("https://tiktok.com/t/ZTfixture", "https://www.tiktok.com/t/ZTfixture/"),
        ("https://youtu.be/fixture0001?si=private", URLS[2]),
        ("https://www.youtube.com/watch?v=fixture0001&list=private", URLS[2]),
    ],
)
def test_url_canonicalization(url, expected):
    assert inspiration_url(url) == expected


@pytest.mark.parametrize(
    "raw", [b"not json", b"[]", b'{"_type":"playlist"}', b'{"webpage_url":"https://example.com"}']
)
async def test_extractor_rejects_bad_metadata(settings, extractor, raw):
    extractor(raw=raw)
    with pytest.raises(ResearchError) as error:
        await YtDlpMetadataProvider(settings).collect(URLS[0], "fr")
    assert error.value.code == "metadata_unavailable"
    assert "private provider body" not in str(error.value)


@pytest.mark.parametrize(
    "change",
    [
        {"view_count": -1},
        {"view_count": True},
        {"view_count": 1.5},
        {"duration": float("nan")},
        {"timestamp": "today"},
        {"timestamp": 10**30},
        {"upload_date": "bad"},
        {"title": None},
    ],
)
async def test_extractor_rejects_invalid_fields(settings, extractor, change):
    data = {"title": "Example", **change}
    extractor(metadata=data)
    with pytest.raises(ResearchError) as error:
        await YtDlpMetadataProvider(settings).collect(URLS[0], "fr")
    assert error.value.code == "metadata_invalid_response"


async def test_day_precision_and_unavailable_metrics_remain_explicit(settings, extractor):
    extractor(metadata={"title": "Example", "upload_date": "20261201"}, captions=None)
    result = await YtDlpMetadataProvider(settings).collect(URLS[1], "fr")
    assert result.published_at == datetime(2026, 12, 1, tzinfo=UTC)
    assert result.metrics == {} and result.analysis.hook_text is None
    assert result.analysis.cta_text is None


async def test_subtitle_failure_keeps_available_metadata(settings, extractor):
    extractor(returncode=1, captions=None)
    result = await YtDlpMetadataProvider(settings).collect(URLS[0], "fr")
    assert result.metrics["view_count"] == 2400
    assert "subtitle_fetch_failed" in result.analysis.limitations


@pytest.mark.parametrize("case", ["timeout", "stdout", "subtitles", "cancelled"])
async def test_extraction_resource_limits_and_cleanup(settings, extractor, case):
    if case == "stdout":
        settings.niche_ytdlp_max_output_bytes = 1024
    settings.niche_ytdlp_timeout_seconds = 0.01
    calls = extractor(
        raw=b"x" * 1025 if case == "stdout" else None,
        captions="x" * (settings.niche_subtitle_max_bytes + 1) if case == "subtitles" else None,
        stalled=case in ("timeout", "cancelled"),
    )
    if case == "cancelled":
        task = asyncio.create_task(YtDlpMetadataProvider(settings).collect(URLS[0], "fr"))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        with pytest.raises(ResearchError) as error:
            await YtDlpMetadataProvider(settings).collect(URLS[0], "fr")
        assert (
            error.value.code
            == {
                "timeout": "metadata_timeout",
                "stdout": "metadata_output_too_large",
                "subtitles": "subtitle_too_large",
            }[case]
        )
    process = calls[1]
    assert process.returncode is not None
    if case in ("timeout", "cancelled"):
        assert process.killed
    assert not Path(calls[0][calls[0].index("--paths") + 1]).exists()


async def test_startup_error_is_sanitized_and_unsupported_language_never_starts(
    settings, monkeypatch
):
    spawn = AsyncMock(side_effect=OSError("sensitive environment"))
    monkeypatch.setattr(metadata_module.asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(ResearchError, match="cannot start"):
        await YtDlpMetadataProvider(settings).collect(URLS[0], "fr")
    with pytest.raises(ResearchError, match="Unsupported"):
        await YtDlpMetadataProvider(settings).collect(URLS[0], "es")
    assert spawn.await_count == 1


async def test_subtitles_do_not_override_official_statistics(settings, evidence, extractor):
    calls = extractor(metadata={"view_count": 999999, "duration": 99})
    source = evidence.model_copy(update={"kind": "youtube_short", "url": URLS[2]})
    result = await YtDlpMetadataProvider(settings).enrich(source, "fr")
    assert result.metrics == evidence.metrics and result.fetched_at == evidence.fetched_at
    assert result.title == evidence.title and result.id == evidence.id
    assert result.analysis.subtitles_status == "available" and calls
    extractor(raw=b"blocked", captions=None)
    result = await YtDlpMetadataProvider(settings).enrich(source, "fr")
    assert result.metrics == evidence.metrics and result.analysis.subtitles_status == "unavailable"
    assert "metadata_unavailable" in result.analysis.limitations


def test_vtt_is_sanitized_timed_and_bounded(settings):
    assert parse_vtt("WEBVTT\n\nNothing timed") == []
    cues = parse_vtt(VTT + "\n00:00:28.000 --> 00:00:27.000\nInvalid\n")
    assert len(cues) == 4 and cues[0].start_seconds == 0
    assert "<b>" not in cues[0].text
    assert parse_vtt("1\n00:00:00,000 --> 00:00:02,000\nSRT caption\n")[0].text == "SRT caption"
    cues = [SubtitleCue(start_seconds=i, end_seconds=i + 1, text=f"Cue {i}") for i in range(500)]
    result = analyze_subtitles(cues, "en", settings)
    assert len(result.subtitle_cues) == settings.niche_subtitle_max_cues
    assert result.subtitle_cues[0].start_seconds == 0
    assert result.subtitle_cues[-1].start_seconds == 499
    assert result.hook_text == "Cue 0 Cue 1 Cue 2"
    assert result.cta_text is None
    with pytest.raises(ValueError):
        SubtitleCue(start_seconds=3, end_seconds=2, text="Invalid")


async def test_srt_and_regional_subtitles_are_supported(settings, extractor, monkeypatch):
    calls = extractor(captions=None)
    spawn = metadata_module.asyncio.create_subprocess_exec

    async def with_srt(*args, **kwargs):
        result = await spawn(*args, **kwargs)
        (Path(kwargs["cwd"]) / "source.en-US.srt").write_text(
            "1\n00:00:00,000 --> 00:00:02,000\nPublic opening\n"
        )
        return result

    monkeypatch.setattr(metadata_module.asyncio, "create_subprocess_exec", with_srt)
    budget = Budget(Decimal("0.50"))
    result = await YtDlpMetadataProvider(settings, budget).collect(URLS[0], "en")
    assert result.analysis.subtitle_language == "en-US"
    assert result.analysis.hook_text == "Public opening"
    assert budget.response_hashes[0]["provider"] == "yt_dlp"
    assert calls


@pytest.mark.parametrize(
    "updates",
    [
        {"metrics": {"duration_seconds": float("inf")}},
        {"metrics": {"view_count": 1.25}},
        {"metrics": {"views_per_day": float("nan")}},
        {"published_at": datetime(2026, 12, 1)},
    ],
)
def test_evidence_rejects_nonfinite_or_untyped_metrics(evidence, updates):
    with pytest.raises(ValueError):
        Evidence.model_validate({**evidence.model_dump(), **updates})


async def test_short_inspiration_requires_short_duration_and_matching_url(settings, extractor):
    extractor(metadata={"title": "Long form", "duration": 181})
    with pytest.raises(ResearchError, match="malformed"):
        await YtDlpMetadataProvider(settings).collect(URLS[2], "fr")
    extractor(
        metadata={"title": "Other", "webpage_url": "https://www.youtube.com/shorts/fixture0002"}
    )
    with pytest.raises(ResearchError, match="unavailable"):
        await YtDlpMetadataProvider(settings).collect(URLS[2], "fr")


async def test_share_link_becomes_the_video_it_leads_to(settings, extractor):
    extractor(metadata={"title": "Shared", "webpage_url": URLS[0] + "?_r=1&_t=private"})
    provider = YtDlpMetadataProvider(settings)
    result = await provider.collect("https://vm.tiktok.com/ZMfixture/", "fr")
    assert result.url == URLS[0] and result.kind == "tiktok_video"
    # An expired link leads to the home page, a chained one to another share link.
    for target in ("https://www.tiktok.com/?_r=1", "https://vt.tiktok.com/ZSfixture/"):
        extractor(metadata={"title": "Shared", "webpage_url": target})
        with pytest.raises(ResearchError, match="unavailable"):
            await provider.collect("https://vm.tiktok.com/ZMfixture/", "fr")


async def test_two_links_to_one_video_make_one_piece_of_evidence(settings, evidence, monkeypatch):
    monkeypatch.setattr(worker_module.YouTubeProvider, "search", AsyncMock(return_value=[]))
    monkeypatch.setattr(worker_module.ExaProvider, "search", AsyncMock(return_value=[]))
    monkeypatch.setattr(worker_module, "synthesize", AsyncMock(return_value=([], [], [])))

    async def collect(self, url, lang):
        return evidence.model_copy(
            update={"id": uuid4(), "url": URLS[0], "source": "client_inspiration"}
        )

    monkeypatch.setattr(worker_module.YtDlpMetadataProvider, "collect", collect)
    repo = AsyncMock()
    run = {
        "id": "fixture",
        "campaign_id": "fixture",
        "niche_key": "podcast",
        "lang": "fr",
        "max_cost_usd": Decimal("0.50"),
        "expires_at": evidence.expires_at,
        "inspiration_urls": ["https://vm.tiktok.com/ZMfixture/", URLS[0]],
    }
    await worker_module.process_run(run, repo, settings)
    stored = [e for call in repo.evidence.await_args_list for e in call.args[1]]
    assert [e.url for e in stored] == [URLS[0]]
    coverage = repo.finish.call_args.kwargs["profile"]["coverage"]
    assert coverage["client_inspiration_evidence_ids"] == [str(stored[0].id)]


def test_average_velocity_never_extrapolates_the_first_day():
    now = datetime(2026, 12, 21, tzinfo=UTC)
    for age, expected in ((timedelta(hours=2), 100), (timedelta(days=4), 25)):
        metrics = add_view_velocity({"view_count": 100}, now - age, now)
        assert metrics["views_per_day"] == expected
    for date in (None, now, now + timedelta(days=1)):
        assert "views_per_day" not in add_view_velocity({"view_count": 100}, date, now)
    assert add_view_velocity({}, now - timedelta(days=1), now) == {}


@respx.mock
async def test_shorts_filter_rank_deduplicate_and_limit(settings):
    settings.niche_max_videos = 10
    ids = [f"sample{i:05d}" for i in range(15)]
    respx.get(settings.niche_youtube_base_url + "/search").mock(
        return_value=httpx.Response(
            200, json={"items": [{"id": {"videoId": i}} for i in [*ids, ids[0], "bad"]]}
        )
    )
    details = [
        {
            "id": i,
            "snippet": {"title": i, "channelId": i, "publishedAt": "2026-12-01T00:00:00Z"},
            "statistics": {"viewCount": str(1000 + n * 100)},
            "contentDetails": {"duration": "PT45S" if n < 13 else "PT3M20S"},
        }
        for n, i in enumerate(ids)
    ]
    respx.get(settings.niche_youtube_base_url + "/videos").mock(
        return_value=httpx.Response(200, json={"items": [*details, details[0]]})
    )
    result = await YouTubeProvider(settings, Budget(Decimal("0.50"))).search("podcast", "fr")
    assert len(result) == 10 and result[0].metrics["view_count"] == 2200
    assert all(e.metrics["duration_seconds"] <= 180 for e in result)
    assert len({e.url for e in result}) == 10


class SimulatedApifyProvider:
    """Synthetic provider used only in tests; no live endpoint or account."""

    name = "apify_simulated"

    def __init__(self, evidence):
        self.evidence = evidence
        self.calls = []

    async def search(self, niche, lang):
        self.calls.append((niche, lang))
        return [
            self.evidence.model_copy(
                update={
                    "kind": "tiktok_video",
                    "url": URLS[0],
                    "source": "third_party",
                    "provider": self.name,
                }
            )
        ]


async def test_third_party_is_disabled_even_with_simulated_adapter(settings, evidence):
    adapter = SimulatedApifyProvider(evidence)
    assert isinstance(adapter, DiscoveryProvider)
    budget = Budget(Decimal("0.50"))
    assert (
        await ThirdPartyDiscoveryProvider(settings, budget, adapter).search("podcast", "fr") == []
    )
    assert not adapter.calls and budget.spent == 0


async def test_enabled_flag_alone_never_enables_live_discovery(settings):
    settings.niche_third_party_discovery_enabled = True
    with pytest.raises(ResearchError) as error:
        await ThirdPartyDiscoveryProvider(settings, Budget(Decimal("0.50"))).search("podcast", "fr")
    assert error.value.code == "third_party_discovery_unavailable"


@pytest.mark.parametrize("lang", ["fr", "en"])
async def test_simulated_adapter_obeys_budget_and_provenance(settings, evidence, lang):
    settings.niche_third_party_discovery_enabled = True
    settings.niche_third_party_request_cost_usd = Decimal("0.01")
    adapter = SimulatedApifyProvider(evidence)
    budget = Budget(Decimal("0.50"))
    result = await ThirdPartyDiscoveryProvider(settings, budget, adapter).search("podcast", lang)
    assert result[0].source == "third_party" and adapter.calls == [("podcast", lang)]
    assert budget.spent == Decimal("0.011")
    with pytest.raises(ResearchError, match="ceiling"):
        await ThirdPartyDiscoveryProvider(settings, Budget(Decimal("0.001")), adapter).search(
            "podcast", lang
        )
    assert len(adapter.calls) == 1
    adapter.search = AsyncMock(return_value=[evidence])
    with pytest.raises(ResearchError, match="provenance"):
        await ThirdPartyDiscoveryProvider(settings, budget, adapter).search("podcast", lang)
    adapter.search.side_effect = ResearchError("fixture_failure", "Simulated unavailable")
    with pytest.raises(ResearchError, match="Simulated unavailable"):
        await ThirdPartyDiscoveryProvider(settings, budget, adapter).search("podcast", lang)
    adapter.search = AsyncMock(return_value=[{"unexpected": "record"}])
    with pytest.raises(ResearchError, match="Invalid third-party data"):
        await ThirdPartyDiscoveryProvider(settings, budget, adapter).search("podcast", lang)


async def test_simulated_provider_is_exercised_through_worker(settings, evidence, monkeypatch):
    settings.niche_third_party_discovery_enabled = True
    settings.niche_third_party_request_cost_usd = Decimal("0.01")
    monkeypatch.setattr(worker_module.YouTubeProvider, "search", AsyncMock(return_value=[]))
    monkeypatch.setattr(worker_module.ExaProvider, "search", AsyncMock(return_value=[]))
    monkeypatch.setattr(worker_module, "synthesize", AsyncMock(return_value=([], [], [])))
    run = {
        "id": "fixture",
        "campaign_id": "fixture",
        "niche_key": "podcast",
        "lang": "fr",
        "max_cost_usd": Decimal("0.50"),
        "expires_at": evidence.expires_at,
    }
    repo = AsyncMock()
    adapter = SimulatedApifyProvider(evidence)
    await worker_module.process_run(run, repo, settings, discovery_adapter=adapter)
    profile = repo.finish.call_args.kwargs["profile"]
    assert adapter.calls == [("podcast", "fr")]
    assert profile["coverage"]["by_source"]["third_party"]["platforms"] == ["tiktok"]
    assert profile["coverage"]["third_party_discovery"] == "adapter_supplied"


async def test_failed_concurrent_extraction_cancels_siblings(settings, evidence, monkeypatch):
    monkeypatch.setattr(worker_module.YouTubeProvider, "search", AsyncMock(return_value=[]))
    monkeypatch.setattr(worker_module.ExaProvider, "search", AsyncMock(return_value=[]))
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def collect(self, url, lang):
        if url == URLS[0]:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        else:
            await started.wait()
            raise RuntimeError("Unexpected extraction failure")

    monkeypatch.setattr(worker_module.YtDlpMetadataProvider, "collect", collect)
    run = {
        "id": "fixture",
        "campaign_id": "fixture",
        "niche_key": "podcast",
        "lang": "fr",
        "max_cost_usd": Decimal("0.50"),
        "expires_at": evidence.expires_at,
        "inspiration_urls": URLS,
    }
    repo = AsyncMock()
    with pytest.raises(ExceptionGroup):
        await worker_module.process_run(run, repo, settings)
    assert cancelled.is_set()
    repo.finish.assert_awaited_once_with(run, status="failed", error_code="niche_internal_error")


def test_profile_distinguishes_sources_and_requires_observed_text(settings, evidence):
    analysis = analyze_subtitles(parse_vtt(VTT), "fr", settings)
    video = evidence.model_copy(
        update={
            "kind": "instagram_reel",
            "source": "client_inspiration",
            "provider": "yt_dlp",
            "url": URLS[1],
            "analysis": analysis,
        }
    )
    payload = {
        "items": [
            {
                "category": "hook_patterns",
                "text": "Présenter le problème",
                "evidence_ids": [str(video.id)],
            }
        ]
    }
    items = validate_synthesis(payload, [video])
    assert items[0]["example_text"] == analysis.hook_text
    assert items[0]["example_basis"] == "subtitles"
    assert items[0]["sources"][0]["platform"] == "instagram"
    for category in ("structures", "calls_to_action"):
        payload["items"][0]["category"] = category
        assert validate_synthesis(payload, [video])
        with pytest.raises(ResearchError):
            validate_synthesis(payload, [video.model_copy(update={"analysis": VideoAnalysis()})])
    profile = build_profile("podcast", "fr", items, [video], expires_at=video.expires_at)
    assert profile["schema_version"] == 2
    assert profile["coverage"]["by_platform"]["instagram"]["n_with_subtitles"] == 1
    assert "titles_and_descriptions_only" not in profile["coverage"]["gaps"]
