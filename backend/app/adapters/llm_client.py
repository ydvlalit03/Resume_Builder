"""LLM adapter (HLD §7.3): one small interface, one real provider, one fake for tests.

Services depend on the `LLMClient` protocol, never on a provider. Swapping models is a config
change (`LLM_MODEL`); swapping providers is a new class with the same `generate_json`.
"""

import asyncio
import json
import random
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx2
import structlog

log = structlog.get_logger()

GROQ_BASE_URL = "https://api.groq.com/openai/v1"


class LLMError(Exception):
    """Base class for LLM failures the API turns into HTTP errors."""


class LLMUnavailableError(LLMError):
    """Not configured, unreachable, rate limited or erroring after retries."""


class LLMBadOutputError(LLMError):
    """The model answered, but not with JSON we can use (blocked, truncated, malformed)."""


@dataclass(frozen=True)
class LLMResult:
    data: dict[str, Any]
    model: str
    latency_ms: int
    tokens_in: int
    tokens_out: int


class LLMClient(Protocol):
    @property
    def model(self) -> str: ...

    async def generate_json(
        self, prompt: str, schema: dict[str, Any], *, system: str | None = None
    ) -> LLMResult:
        """Return the model's answer parsed as a JSON object matching `schema`."""
        ...


class UnconfiguredLLMClient:
    """Stands in when no API key is set, so the app still boots and the rest of it works."""

    model = "unconfigured"

    async def generate_json(
        self, prompt: str, schema: dict[str, Any], *, system: str | None = None
    ) -> LLMResult:
        raise LLMUnavailableError("AI is not configured: set GROQ_API_KEY")


class GroqClient:
    """Groq chat completions (OpenAI-compatible) with strict JSON-schema output.

    Strict mode uses constrained decoding, so the answer always parses against the schema
    (supported by openai/gpt-oss-120b, openai/gpt-oss-20b and a few others; see
    https://console.groq.com/docs/structured-outputs).

    Retries what a second try can fix: connection errors, timeouts, 429 and 5xx, with
    exponential backoff plus jitter (or Groq's Retry-After). A 400 or 401 is not retried;
    an answer that does not fit the schema is LLMBadOutputError, so the service can
    re-prompt.
    """

    def __init__(
        self,
        http: httpx2.AsyncClient,
        api_key: str,
        model: str,
        retries: int = 2,
        backoff_s: float = 1.0,
        temperature: float = 0.4,
    ) -> None:
        self._http = http
        self._api_key = api_key
        self._model = model
        self._retries = retries
        self._backoff_s = backoff_s
        self._temperature = temperature

    @property
    def model(self) -> str:
        return self._model

    async def generate_json(
        self, prompt: str, schema: dict[str, Any], *, system: str | None = None
    ) -> LLMResult:
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": self._temperature,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": strict_schema(schema)},
            },
        }
        headers = {"Authorization": f"Bearer {self._api_key}"}
        last_error = "no attempt made"
        started = time.perf_counter()
        retry_after: float | None = None
        for attempt in range(self._retries + 1):
            if attempt:
                delay = self._backoff_s * 2 ** (attempt - 1)
                await asyncio.sleep(retry_after or delay + random.uniform(0, delay / 2))
            retry_after = None
            try:
                resp = await self._http.post("/chat/completions", json=body, headers=headers)
            except httpx2.TransportError as exc:  # includes timeouts
                last_error = repr(exc)
                log.warning("llm_retry", attempt=attempt, error=last_error)
                continue

            if resp.status_code == 200:
                result = self._parse(resp.json(), started)
                log.info(
                    "llm_call",
                    model=result.model,
                    latency_ms=result.latency_ms,
                    tokens_in=result.tokens_in,
                    tokens_out=result.tokens_out,
                    attempts=attempt + 1,
                )
                return result
            if resp.status_code == 429 or resp.status_code >= 500:
                last_error = f"groq status {resp.status_code}"
                retry_after = _retry_after_s(resp)
                log.warning("llm_retry", attempt=attempt, error=last_error)
                continue
            if resp.status_code == 400 and _is_schema_failure(resp):
                raise LLMBadOutputError(f"groq answer did not match the schema: {resp.text[:300]}")
            # 400/401/403/404: our request, key or model name is wrong; retrying cannot help.
            raise LLMUnavailableError(f"groq status {resp.status_code}: {resp.text[:300]}")

        raise LLMUnavailableError(last_error)

    def _parse(self, payload: dict[str, Any], started: float) -> LLMResult:
        latency_ms = round((time.perf_counter() - started) * 1000)
        usage = payload.get("usage") or {}
        choices = payload.get("choices") or []
        if not choices:
            raise LLMBadOutputError("groq returned no answer")
        choice = choices[0]
        if choice.get("finish_reason") not in (None, "stop"):
            raise LLMBadOutputError(f"groq stopped early: {choice.get('finish_reason')}")
        text = (choice.get("message") or {}).get("content") or ""
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMBadOutputError(f"groq answer is not JSON: {text[:200]!r}") from exc
        if not isinstance(data, dict):
            raise LLMBadOutputError("groq answer is not a JSON object")
        return LLMResult(
            data=data,
            model=str(payload.get("model") or self._model),
            latency_ms=latency_ms,
            tokens_in=int(usage.get("prompt_tokens", 0)),
            tokens_out=int(usage.get("completion_tokens", 0)),
        )


# Validation keywords whose support in Groq's strict mode is not documented. They are
# dropped from what we send; the service checks counts and lengths itself anyway.
_UNSENT_KEYWORDS = {"minItems", "maxItems", "minLength", "maxLength", "pattern", "format"}


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Make a schema valid for strict mode: every object closed, every property required."""
    out = {k: v for k, v in schema.items() if k not in _UNSENT_KEYWORDS}
    if out.get("type") == "object":
        props = {k: strict_schema(v) for k, v in out.get("properties", {}).items()}
        out["properties"] = props
        out["required"] = list(props)
        out["additionalProperties"] = False
    if isinstance(out.get("items"), dict):
        out["items"] = strict_schema(out["items"])
    return out


def _retry_after_s(resp: httpx2.Response) -> float | None:
    try:
        return min(float(resp.headers["retry-after"]), 30.0)
    except (KeyError, ValueError):
        return None


def _is_schema_failure(resp: httpx2.Response) -> bool:
    text = resp.text.lower()
    return "json_validate_failed" in text or "does not match the expected schema" in text
