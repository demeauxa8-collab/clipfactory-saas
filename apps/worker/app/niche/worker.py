"""Run from apps/worker: python -m app.niche.worker.

The research DB rows form a durable outbox. Dedicated Redis messages wake the
consumer; a lost/duplicate notification cannot lose or repeat a paid run.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import signal
from contextlib import suppress
from decimal import Decimal
from uuid import UUID

import asyncpg
import redis.asyncio as redis_async
import structlog
from redis.exceptions import RedisError

from ..log_sanitize import configure_logging
from .budget import Budget
from .models import ResearchError
from .providers.discovery import DiscoveryProvider, ThirdPartyDiscoveryProvider
from .providers.exa import ExaProvider
from .providers.youtube import YouTubeProvider
from .providers.ytdlp_metadata import YtDlpMetadataProvider
from .repository import ResearchRepository
from .settings import NicheSettings, get_niche_settings
from .synthesis import synthesize
from .validator import Synthesis, build_profile

QUEUE_KEY = "clipfactory:niche:queue"
log = structlog.get_logger()


async def process_run(
    run,
    repository: ResearchRepository,
    settings: NicheSettings,
    *,
    discovery_adapter: DiscoveryProvider | None = None,
) -> None:
    """A run always reaches a final state, even when its result cannot be stored."""
    try:
        await _research(run, repository, settings, discovery_adapter)
    except asyncio.CancelledError:
        await repository.finish(run, status="interrupted", error_code="niche_worker_interrupted")
        raise
    except Exception as exc:
        log.error("niche.research_failed", run_id=str(run["id"]), exception_type=type(exc).__name__)
        await repository.finish(run, status="failed", error_code="niche_internal_error")
        raise


async def _research(
    run,
    repository: ResearchRepository,
    settings: NicheSettings,
    discovery_adapter: DiscoveryProvider | None,
) -> None:
    async def checkpoint(cost: Decimal, quota: int) -> None:
        await repository.checkpoint(run["id"], cost, quota)

    budget = Budget(min(run["max_cost_usd"], settings.niche_max_cost_usd), checkpoint=checkpoint)
    evidence, gaps, synthesis = [], [], Synthesis([], {}, [])
    client_urls: set[str] = set()
    error_code = None
    youtube = YouTubeProvider(settings, budget)
    try:
        metadata = YtDlpMetadataProvider(settings, budget)
        semaphore = asyncio.Semaphore(settings.niche_metadata_concurrency)
        providers: tuple[tuple[str, DiscoveryProvider], ...] = (
            ("youtube", youtube),
            # Web pages are a complement: without a key, the profile says so and stands.
            *([("exa", ExaProvider(settings, budget))] if settings.exa_api_key else []),
            ("third_party", ThirdPartyDiscoveryProvider(settings, budget, discovery_adapter)),
        )
        for step, provider in providers:
            await repository.step(run["id"], step)
            try:
                collected = await provider.search(run["niche_key"], run["lang"])
                known_urls = {e.url for e in evidence}
                collected = [e for e in collected if e.url not in known_urls]
                if step == "youtube":
                    # Preserve official evidence before optional subtitle work.
                    await repository.evidence(run["id"], collected)

                    async def enrich(e, semaphore=semaphore):
                        async with semaphore:
                            return await metadata.enrich(e, run["lang"])

                    async with asyncio.TaskGroup() as group:
                        tasks = [group.create_task(enrich(e)) for e in collected]
                    collected = [task.result() for task in tasks]
                    if any("metadata_throttled" in e.analysis.limitations for e in collected):
                        gaps.append("captions_throttled")
                        error_code = "captions_throttled"
                await repository.evidence(run["id"], collected)
                evidence.extend(collected)
                if not collected and (
                    step != "third_party" or settings.niche_third_party_discovery_enabled
                ):
                    gaps.append(f"{step}_empty")
            except ResearchError as exc:
                if exc.code == "niche_cost_limit":
                    raise
                log.warning(
                    "niche.provider_failed", run_id=str(run["id"]), provider=step, code=exc.code
                )
                gaps.append(exc.code)
                error_code = exc.code
        # Client examples are private to this run. They never enter provider queries
        # or the generic cross-campaign cache, and each URL can fail independently.
        await repository.step(run["id"], "inspirations")
        known_urls = {e.url for e in evidence}
        client_urls.update(run.get("inspiration_urls", []))
        requests = [
            (i, u) for i, u in enumerate(run.get("inspiration_urls", [])) if u not in known_urls
        ]

        async def collect_inspiration(url):
            async with semaphore:
                try:
                    return await metadata.collect(url, run["lang"])
                except ResearchError as exc:
                    return exc

        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(collect_inspiration(url)) for _, url in requests]
        results = [task.result() for task in tasks]
        for (index, _url), result in zip(requests, results, strict=True):
            if isinstance(result, ResearchError):
                log.warning("niche.inspiration_failed", index=index, code=result.code)
                gaps.append(f"inspiration_{index + 1}_{result.code}")
                error_code = result.code
            elif result.url not in known_urls:
                # Two links can lead to the same video once a share link is followed.
                known_urls.add(result.url)
                client_urls.add(result.url)
                await repository.evidence(run["id"], [result])
                evidence.append(result)
            else:
                client_urls.add(result.url)
        await repository.step(run["id"], "synthesis")
        synthesis, synthesis_gaps = await synthesize(
            evidence, run["niche_key"], run["lang"], settings, budget
        )
        gaps.extend(synthesis_gaps)
        if synthesis_gaps and error_code is None:
            error_code = synthesis_gaps[0]
    except ResearchError as exc:
        log.warning("niche.research_partial", run_id=str(run["id"]), code=exc.code)
        gaps.append(exc.code)
        error_code = exc.code
    profile = build_profile(
        run["niche_key"],
        run["lang"],
        synthesis,
        evidence,
        expires_at=run["expires_at"],
        gaps=gaps,
        client_urls=client_urls,
        web_search=bool(settings.exa_api_key),
        youtube_search=youtube.report,
        third_party_status=(
            "disabled_no_approved_provider"
            if not settings.niche_third_party_discovery_enabled
            else "adapter_supplied"
            if discovery_adapter is not None
            else "unavailable_no_approved_provider"
        ),
    )
    status = "completed" if synthesis.items and not gaps else "partial"
    request_hash = hashlib.sha256(
        json.dumps(
            {
                "niche": run["niche_key"],
                "lang": run["lang"],
                "inspiration_urls": run.get("inspiration_urls", []),
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    await repository.finish(
        run,
        status=status,
        profile=profile,
        error_code=error_code,
        audit={
            "request_hash": request_hash,
            "http_response_hashes": budget.response_hashes,
            "cost_kind": "reserved_upper_estimate_usd",
            "openrouter_billed_usd": str(budget.billed),
        },
    )
    log.info(
        "niche.finished",
        run_id=str(run["id"]),
        status=status,
        evidence_count=len(evidence),
        item_count=len(synthesis.items),
        off_topic_count=len(synthesis.off_topic),
        copy_count=len(profile["coverage"]["copy_evidence_ids"]),
        rejected_claims=synthesis.rejected,
        cost_upper_usd=str(budget.spent),
        billed_usd=str(budget.billed),
    )


async def consume(
    repository: ResearchRepository, client, settings: NicheSettings, stop: asyncio.Event
) -> None:
    loop = asyncio.get_running_loop()
    next_maintenance = 0.0
    log.info("niche.consumer_ready", queue=QUEUE_KEY, enabled=settings.niche_research_enabled)
    while not stop.is_set():
        if loop.time() >= next_maintenance:
            await repository.maintenance(settings.niche_run_timeout_seconds)
            next_maintenance = loop.time() + settings.niche_maintenance_seconds
        if not settings.niche_research_enabled:
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), settings.niche_poll_seconds)
            continue
        run = await repository.claim()
        if run is None:
            try:
                message = await client.blpop(QUEUE_KEY, timeout=settings.niche_poll_seconds)
            except RedisError:
                log.warning("niche.redis_unavailable", recovery="database_poll")
                await asyncio.sleep(settings.niche_poll_seconds)
                continue
            if message:
                try:
                    run_id = UUID(message[1])
                except (ValueError, TypeError, AttributeError):
                    log.warning("niche.invalid_queue_message")
                    continue
                run = await repository.claim(run_id)
        if run is not None:
            try:
                await asyncio.wait_for(
                    process_run(run, repository, settings),
                    timeout=settings.niche_run_timeout_seconds,
                )
            except TimeoutError:
                log.warning("niche.timeout", run_id=str(run["id"]))
            except Exception as exc:
                # process_run persists the error and re-raises; keep consuming.
                log.error(
                    "niche.consumer_run_failed",
                    run_id=str(run["id"]),
                    exception_type=type(exc).__name__,
                )
    log.info("niche.consumer_stopped")


async def serve() -> None:
    settings = get_niche_settings()
    configure_logging(settings.log_level)
    keys = (settings.youtube_api_key, settings.openrouter_api_key)
    if settings.niche_research_enabled and not all(keys):
        raise ResearchError(
            "niche_research_unavailable",
            "YOUTUBE_API_KEY and OPENROUTER_API_KEY are required.",
        )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stop.set)
    pool, client = None, None
    try:
        pool = await asyncpg.create_pool(
            settings.database_url,
            min_size=1,
            max_size=4,
            statement_cache_size=0,
            command_timeout=30,
        )
        client = redis_async.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=settings.niche_poll_seconds + 3,
        )
        await consume(ResearchRepository(pool), client, settings, stop)
    finally:
        if client is not None:
            await client.aclose()
        if pool is not None:
            await pool.close()
        for signum in (signal.SIGTERM, signal.SIGINT):
            loop.remove_signal_handler(signum)


if __name__ == "__main__":
    asyncio.run(serve())
