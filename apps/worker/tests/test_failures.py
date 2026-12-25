"""Whose fault a refused model call is decides whether everybody's videos wait."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from anthropic import APIStatusError

from app.pipeline.failures import account_refused, provider_unavailable
from app.providers.anthropic import AnthropicProvider
from app.providers.base import ProviderError

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("call", "content"),
    [("chat_json", {"user": "u"}), ("vision_json", {"user_text": "u", "images": []})],
)
@pytest.mark.parametrize(
    ("status", "outage", "refused"),
    [
        (400, False, False),  # this request, too long for instance: no other video is concerned
        (413, False, False),
        (401, True, True),
        (429, True, False),
        (529, True, False),
    ],
)
async def test_a_refusal_of_the_backup_provider_keeps_its_meaning(
    monkeypatch, call, content, status, outage, refused
):
    response = httpx.Response(status, request=httpx.Request("POST", "https://provider.test"))
    create = AsyncMock(side_effect=APIStatusError("refused", response=response, body={}))
    provider = AnthropicProvider()
    monkeypatch.setattr(
        provider, "_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create))
    )
    with pytest.raises(ProviderError) as failed:
        await getattr(provider, call)(model="fixture", system="s", **content)
    assert provider_unavailable(failed.value) is outage
    assert account_refused(failed.value) is refused
