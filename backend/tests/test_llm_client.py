"""GroqClient against a fake HTTP transport: request shape, parsing, retries, errors."""

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from app.adapters.llm_client import (
    GroqClient,
    LLMBadOutputError,
    LLMUnavailableError,
    UnconfiguredLLMClient,
    strict_schema,
)
from app.config import Settings
from app.main import build_llm_client

Handler = Callable[[httpx2.Request], httpx2.Response]
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "bullets": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3}
    },
    "required": ["bullets"],
}


def groq_with(handler: Handler, retries: int = 2) -> GroqClient:
    http = httpx2.AsyncClient(base_url="http://groq", transport=httpx2.MockTransport(handler))
    return GroqClient(
        http, api_key="k-123", model="openai/gpt-oss-120b", retries=retries, backoff_s=0
    )


def ok_payload(answer: Any, finish: str = "stop") -> dict[str, Any]:
    return {
        "model": "openai/gpt-oss-120b",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": json.dumps(answer)},
                "finish_reason": finish,
            }
        ],
        "usage": {"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165},
    }


async def test_sends_strict_schema_system_prompt_and_key() -> None:
    seen: list[httpx2.Request] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append(req)
        return httpx2.Response(200, json=ok_payload({"bullets": []}))

    await groq_with(handler).generate_json("write bullets", SCHEMA, system="be honest")

    req = seen[0]
    assert req.url.path == "/chat/completions"
    assert req.headers["authorization"] == "Bearer k-123"
    body = json.loads(req.content)
    assert body["model"] == "openai/gpt-oss-120b"
    assert body["messages"] == [
        {"role": "system", "content": "be honest"},
        {"role": "user", "content": "write bullets"},
    ]
    fmt = body["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["schema"]["additionalProperties"] is False


async def test_without_system_prompt_only_the_user_message_is_sent() -> None:
    seen: list[httpx2.Request] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append(req)
        return httpx2.Response(200, json=ok_payload({}))

    await groq_with(handler).generate_json("p", SCHEMA)

    assert json.loads(seen[0].content)["messages"] == [{"role": "user", "content": "p"}]


def test_strict_schema_closes_objects_and_drops_unsupported_keywords() -> None:
    nested = {
        "type": "object",
        "properties": {
            "a": {"type": "string", "maxLength": 5},
            "b": {
                "type": "array",
                "items": {"type": "object", "properties": {"c": {"type": "integer"}}},
            },
        },
    }

    out = strict_schema(nested)

    assert out["required"] == ["a", "b"]
    assert out["additionalProperties"] is False
    assert out["properties"]["a"] == {"type": "string"}
    item = out["properties"]["b"]["items"]
    assert item["required"] == ["c"] and item["additionalProperties"] is False
    assert "minItems" not in strict_schema(SCHEMA)["properties"]["bullets"]
    assert SCHEMA["properties"]["bullets"]["minItems"] == 3  # input left untouched


async def test_parses_json_answer_and_usage() -> None:
    client = groq_with(lambda req: httpx2.Response(200, json=ok_payload({"bullets": ["a"]})))

    result = await client.generate_json("p", SCHEMA)

    assert result.data == {"bullets": ["a"]}
    assert result.model == "openai/gpt-oss-120b"
    assert (result.tokens_in, result.tokens_out) == (120, 45)
    assert result.latency_ms >= 0


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_transient_status_is_retried_then_succeeds(status: int) -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx2.Response(status, headers={"retry-after": "0"})
        return httpx2.Response(200, json=ok_payload({"ok": True}))

    assert (await groq_with(handler).generate_json("p", SCHEMA)).data == {"ok": True}
    assert len(calls) == 3


async def test_rate_limit_after_all_retries_is_unavailable() -> None:
    client = groq_with(lambda req: httpx2.Response(429, headers={"retry-after": "0"}), retries=1)

    with pytest.raises(LLMUnavailableError, match="429"):
        await client.generate_json("p", SCHEMA)


async def test_timeout_is_retried_then_unavailable() -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        raise httpx2.ReadTimeout("slow", request=req)

    with pytest.raises(LLMUnavailableError):
        await groq_with(handler, retries=1).generate_json("p", SCHEMA)
    assert len(calls) == 2


@pytest.mark.parametrize("status", [400, 401, 403, 404])
async def test_client_errors_are_not_retried(status: int) -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(status, json={"error": {"message": "Invalid API Key"}})

    with pytest.raises(LLMUnavailableError, match=str(status)):
        await groq_with(handler).generate_json("p", SCHEMA)
    assert len(calls) == 1


async def test_schema_mismatch_is_bad_output_so_the_service_can_reprompt() -> None:
    error = {
        "error": {
            "message": "Generated JSON does not match the expected schema. "
            "Please adjust your prompt.",
            "code": "json_validate_failed",
        }
    }
    client = groq_with(lambda req: httpx2.Response(400, json=error))

    with pytest.raises(LLMBadOutputError):
        await client.generate_json("p", SCHEMA)


@pytest.mark.parametrize(
    "payload",
    [
        {"choices": []},
        ok_payload({"bullets": []}, finish="length"),
        {"choices": [{"message": {"content": "not json"}, "finish_reason": "stop"}]},
        {"choices": [{"message": {"content": "[1, 2]"}, "finish_reason": "stop"}]},
        {"choices": [{"message": {"content": None}, "finish_reason": "stop"}]},
    ],
    ids=["no-choices", "truncated", "not-json", "not-object", "empty"],
)
async def test_unusable_answer_is_bad_output(payload: dict[str, Any]) -> None:
    client = groq_with(lambda req: httpx2.Response(200, json=payload))

    with pytest.raises(LLMBadOutputError):
        await client.generate_json("p", SCHEMA)


async def test_unconfigured_client_raises_unavailable() -> None:
    with pytest.raises(LLMUnavailableError, match="GROQ_API_KEY"):
        await UnconfiguredLLMClient().generate_json("p", SCHEMA)


def test_without_key_the_app_gets_the_unconfigured_client() -> None:
    http = httpx2.AsyncClient()
    assert isinstance(build_llm_client(Settings(groq_api_key=None), http), UnconfiguredLLMClient)
    configured = build_llm_client(Settings(groq_api_key="k", llm_model="m"), http)
    assert isinstance(configured, GroqClient)
    assert configured.model == "m"


def test_default_model_supports_strict_structured_output() -> None:
    default = Settings(_env_file=None).llm_model
    assert default in {"openai/gpt-oss-120b", "openai/gpt-oss-20b"}
