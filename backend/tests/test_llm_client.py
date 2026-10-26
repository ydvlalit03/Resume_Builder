"""GeminiClient against a fake HTTP transport: request shape, parsing, retries, errors."""

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from app.adapters.llm_client import (
    GeminiClient,
    LLMBadOutputError,
    LLMUnavailableError,
    UnconfiguredLLMClient,
)
from app.config import Settings
from app.main import build_llm_client

Handler = Callable[[httpx2.Request], httpx2.Response]
SCHEMA = {"type": "object", "properties": {"bullets": {"type": "array"}}}


def gemini_with(handler: Handler, retries: int = 2) -> GeminiClient:
    http = httpx2.AsyncClient(base_url="http://gemini", transport=httpx2.MockTransport(handler))
    return GeminiClient(http, api_key="k-123", model="gemini-test", retries=retries, backoff_s=0)


def ok_payload(answer: Any, finish: str = "STOP") -> dict[str, Any]:
    return {
        "candidates": [
            {"content": {"parts": [{"text": json.dumps(answer)}]}, "finishReason": finish}
        ],
        "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 45},
        "modelVersion": "gemini-test-001",
    }


async def test_sends_schema_system_prompt_and_key() -> None:
    seen: list[httpx2.Request] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append(req)
        return httpx2.Response(200, json=ok_payload({"bullets": []}))

    await gemini_with(handler).generate_json("write bullets", SCHEMA, system="be honest")

    req = seen[0]
    assert req.url.path == "/models/gemini-test:generateContent"
    assert req.headers["x-goog-api-key"] == "k-123"
    body = json.loads(req.content)
    assert body["contents"][0]["parts"][0]["text"] == "write bullets"
    assert body["systemInstruction"]["parts"][0]["text"] == "be honest"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["responseJsonSchema"] == SCHEMA


async def test_parses_json_answer_and_usage() -> None:
    client = gemini_with(lambda req: httpx2.Response(200, json=ok_payload({"bullets": ["a"]})))

    result = await client.generate_json("p", SCHEMA)

    assert result.data == {"bullets": ["a"]}
    assert result.model == "gemini-test-001"
    assert (result.tokens_in, result.tokens_out) == (120, 45)
    assert result.latency_ms >= 0


async def test_answer_split_across_parts_is_joined() -> None:
    payload = ok_payload({})
    payload["candidates"][0]["content"]["parts"] = [{"text": '{"bul'}, {"text": 'lets": []}'}]
    client = gemini_with(lambda req: httpx2.Response(200, json=payload))

    assert (await client.generate_json("p", SCHEMA)).data == {"bullets": []}


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_transient_status_is_retried_then_succeeds(status: int) -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx2.Response(status)
        return httpx2.Response(200, json=ok_payload({"ok": True}))

    assert (await gemini_with(handler).generate_json("p", SCHEMA)).data == {"ok": True}
    assert len(calls) == 3


async def test_timeout_is_retried_then_unavailable() -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        raise httpx2.ReadTimeout("slow", request=req)

    with pytest.raises(LLMUnavailableError):
        await gemini_with(handler, retries=1).generate_json("p", SCHEMA)
    assert len(calls) == 2


@pytest.mark.parametrize("status", [400, 401, 403, 404])
async def test_client_errors_are_not_retried(status: int) -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(status, text="API key not valid")

    with pytest.raises(LLMUnavailableError, match=str(status)):
        await gemini_with(handler).generate_json("p", SCHEMA)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}},
        ok_payload({"bullets": []}, finish="MAX_TOKENS"),
        {"candidates": [{"content": {"parts": [{"text": "not json"}]}, "finishReason": "STOP"}]},
        {"candidates": [{"content": {"parts": [{"text": "[1, 2]"}]}, "finishReason": "STOP"}]},
    ],
    ids=["blocked", "truncated", "not-json", "not-object"],
)
async def test_unusable_answer_is_bad_output(payload: dict[str, Any]) -> None:
    client = gemini_with(lambda req: httpx2.Response(200, json=payload))

    with pytest.raises(LLMBadOutputError):
        await client.generate_json("p", SCHEMA)


async def test_unconfigured_client_raises_unavailable() -> None:
    with pytest.raises(LLMUnavailableError, match="GEMINI_API_KEY"):
        await UnconfiguredLLMClient().generate_json("p", SCHEMA)


def test_without_key_the_app_gets_the_unconfigured_client() -> None:
    http = httpx2.AsyncClient()
    assert isinstance(build_llm_client(Settings(gemini_api_key=None), http), UnconfiguredLLMClient)
    configured = build_llm_client(Settings(gemini_api_key="k", llm_model="m"), http)
    assert isinstance(configured, GeminiClient)
    assert configured.model == "m"
