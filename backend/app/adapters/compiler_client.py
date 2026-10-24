"""HTTP client for the sandboxed compiler service (HLD §8).

The rest of the app depends on the `Compiler` protocol, not on HTTP, so tests can pass a
fake and the transport can change without touching the service layer.
"""

import asyncio
from typing import Protocol

import httpx2
import structlog

log = structlog.get_logger()


class CompilerError(Exception):
    """Base class for compile failures the API turns into HTTP errors."""


class TexCompileError(CompilerError):
    """TeX rejected the document (compiler 422). Carries the tail of the TeX log."""

    def __init__(self, log_text: str) -> None:
        super().__init__("LaTeX compilation failed")
        self.log = log_text


class CompileTimeoutError(CompilerError):
    """The compiler killed the job at its hard timeout (compiler 504)."""


class CompilerUnavailableError(CompilerError):
    """The compiler is unreachable or stayed busy after retries."""


class Compiler(Protocol):
    async def ping(self) -> None: ...

    async def version(self) -> str: ...

    async def compile(self, tex: str) -> bytes: ...


class HttpCompilerClient:
    """Talks to compiler/server.py.

    Retries only what is safe and likely to succeed on a second try: connection errors and
    503 "busy". A 422 (bad TeX) or 504 (killed at 10 s) would fail again, so they are not
    retried.
    """

    def __init__(self, http: httpx2.AsyncClient, retries: int = 2, backoff_s: float = 0.3) -> None:
        self._http = http
        self._retries = retries
        self._backoff_s = backoff_s
        self._version: str | None = None

    async def ping(self) -> None:
        """Raise unless the compiler answers GET /health right now (never cached)."""
        resp = await self._http.get("/health", timeout=2.0)
        resp.raise_for_status()

    async def version(self) -> str:
        """Engine version from GET /health, cached for the life of the process."""
        if self._version is None:
            try:
                resp = await self._http.get("/health", timeout=3.0)
                resp.raise_for_status()
                self._version = str(resp.json()["version"])
            except (httpx2.HTTPError, KeyError, ValueError) as exc:
                raise CompilerUnavailableError(f"compiler health check failed: {exc!r}") from exc
        return self._version

    async def compile(self, tex: str) -> bytes:
        last_error = "no attempt made"
        for attempt in range(self._retries + 1):
            if attempt:
                await asyncio.sleep(self._backoff_s * 2 ** (attempt - 1))
            try:
                resp = await self._http.post("/compile", json={"tex": tex})
            except httpx2.TimeoutException as exc:
                raise CompileTimeoutError("compiler did not answer in time") from exc
            except httpx2.TransportError as exc:
                last_error = repr(exc)
                log.warning("compiler_retry", attempt=attempt, error=last_error)
                continue

            if resp.status_code == 200:
                return resp.content
            if resp.status_code == 422:
                raise TexCompileError(str(resp.json().get("log", "")))
            if resp.status_code == 504:
                raise CompileTimeoutError("compile exceeded the compiler's hard timeout")
            if resp.status_code == 503:
                last_error = "compiler busy"
                log.warning("compiler_retry", attempt=attempt, error=last_error)
                continue
            raise CompilerUnavailableError(f"unexpected compiler status {resp.status_code}")

        raise CompilerUnavailableError(last_error)
