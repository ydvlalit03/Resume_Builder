"""HttpCompilerClient against a fake HTTP transport: retries and error mapping."""

from collections.abc import Callable

import httpx2
import pytest

from app.adapters.compiler_client import (
    CompilerUnavailableError,
    CompileTimeoutError,
    HttpCompilerClient,
    TexCompileError,
)

Handler = Callable[[httpx2.Request], httpx2.Response]


def client_with(handler: Handler, retries: int = 2) -> HttpCompilerClient:
    http = httpx2.AsyncClient(base_url="http://compiler", transport=httpx2.MockTransport(handler))
    return HttpCompilerClient(http, retries=retries, backoff_s=0)


async def test_success_returns_pdf_bytes() -> None:
    client = client_with(lambda req: httpx2.Response(200, content=b"%PDF-ok"))

    assert await client.compile("tex") == b"%PDF-ok"


async def test_busy_is_retried_then_succeeds() -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(503 if len(calls) < 3 else 200, content=b"%PDF")

    assert await client_with(handler).compile("tex") == b"%PDF"
    assert len(calls) == 3


async def test_busy_after_all_retries_is_unavailable() -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(503)

    with pytest.raises(CompilerUnavailableError):
        await client_with(handler, retries=2).compile("tex")
    assert len(calls) == 3


async def test_connection_error_is_retried_then_unavailable() -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        raise httpx2.ConnectError("refused", request=req)

    with pytest.raises(CompilerUnavailableError):
        await client_with(handler, retries=1).compile("tex")
    assert len(calls) == 2


async def test_tex_error_is_not_retried_and_keeps_log() -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(422, json={"error": "tex_error", "log": "! Undefined control"})

    with pytest.raises(TexCompileError) as info:
        await client_with(handler).compile("tex")
    assert info.value.log == "! Undefined control"
    assert len(calls) == 1


async def test_compiler_timeout_is_not_retried() -> None:
    calls: list[int] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(504, json={"error": "timeout"})

    with pytest.raises(CompileTimeoutError):
        await client_with(handler).compile("tex")
    assert len(calls) == 1


async def test_version_is_fetched_once() -> None:
    calls: list[str] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(req.url.path)
        return httpx2.Response(200, json={"status": "ok", "version": "tectonic 0.15.0"})

    client = client_with(handler)
    assert await client.version() == "tectonic 0.15.0"
    assert await client.version() == "tectonic 0.15.0"
    assert calls == ["/health"]


async def test_version_failure_is_unavailable() -> None:
    client = client_with(lambda req: httpx2.Response(200, json={"status": "ok"}))

    with pytest.raises(CompilerUnavailableError):
        await client.version()
