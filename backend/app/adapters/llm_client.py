"""LLM adapter (HLD §7.3): one small interface, one real provider, one fake for tests.

Services depend on the `LLMClient` protocol, never on Gemini. Swapping models is a config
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

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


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
        raise LLMUnavailableError("AI is not configured: set GEMINI_API_KEY")


class GeminiClient:
    """Gemini `generateContent` over REST with structured (JSON schema) output.

    Retries what a second try can fix: connection errors, timeouts, 429 and 5xx, with
    exponential backoff plus jitter. A 400 (bad request) or a malformed answer is not
    retried here; the service decides whether a re-prompt is worth it.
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
        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "temperature": self._temperature,
            },
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}

        url = f"/models/{self._model}:generateContent"
        headers = {"x-goog-api-key": self._api_key}
        last_error = "no attempt made"
        started = time.perf_counter()
        for attempt in range(self._retries + 1):
            if attempt:
                delay = self._backoff_s * 2 ** (attempt - 1)
                await asyncio.sleep(delay + random.uniform(0, delay / 2))
            try:
                resp = await self._http.post(url, json=body, headers=headers)
            except httpx2.TransportError as exc:  # includes timeouts
                last_error = repr(exc)
                log.warning("llm_retry", attempt=attempt, error=last_error)
                continue

            if resp.status_code == 200:
                result = self._parse(resp.json(), started)
                log.info(
                    "llm_call",
                    model=self._model,
                    latency_ms=result.latency_ms,
                    tokens_in=result.tokens_in,
                    tokens_out=result.tokens_out,
                    attempts=attempt + 1,
                )
                return result
            if resp.status_code == 429 or resp.status_code >= 500:
                last_error = f"gemini status {resp.status_code}"
                log.warning("llm_retry", attempt=attempt, error=last_error)
                continue
            # 400/401/403/404: our request or key is wrong; retrying cannot help.
            raise LLMUnavailableError(f"gemini status {resp.status_code}: {resp.text[:300]}")

        raise LLMUnavailableError(last_error)

    def _parse(self, payload: dict[str, Any], started: float) -> LLMResult:
        latency_ms = round((time.perf_counter() - started) * 1000)
        usage = payload.get("usageMetadata", {})
        candidates = payload.get("candidates") or []
        if not candidates:
            reason = payload.get("promptFeedback", {}).get("blockReason", "no candidates")
            raise LLMBadOutputError(f"gemini returned no answer: {reason}")
        candidate = candidates[0]
        if candidate.get("finishReason") not in (None, "STOP"):
            raise LLMBadOutputError(f"gemini stopped early: {candidate.get('finishReason')}")
        text = "".join(p.get("text", "") for p in candidate.get("content", {}).get("parts", []))
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMBadOutputError(f"gemini answer is not JSON: {text[:200]!r}") from exc
        if not isinstance(data, dict):
            raise LLMBadOutputError("gemini answer is not a JSON object")
        return LLMResult(
            data=data,
            model=str(payload.get("modelVersion") or self._model),
            latency_ms=latency_ms,
            tokens_in=int(usage.get("promptTokenCount", 0)),
            tokens_out=int(usage.get("candidatesTokenCount", 0)),
        )
