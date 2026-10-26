"""Test doubles for the compiler service and the LLM (no Docker, no API key needed)."""

import io
from typing import Any

from pypdf import PdfWriter

from app.adapters.compiler_client import CompilerError
from app.adapters.llm_client import LLMError, LLMResult


def make_pdf(pages: int = 1) -> bytes:
    """A real, minimal PDF with `pages` blank A4 pages."""
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class FakeCompiler:
    """Implements the Compiler protocol in memory and records every call."""

    def __init__(self, pages: int = 1, version: str = "tectonic 0.15.0") -> None:
        self.pages = pages
        self._version = version
        self.compiled: list[str] = []
        self.error: CompilerError | None = None  # set to make compile() raise
        self.up = True

    async def ping(self) -> None:
        if not self.up:
            raise ConnectionError("fake compiler is down")

    async def version(self) -> str:
        return self._version

    async def compile(self, tex: str) -> bytes:
        self.compiled.append(tex)
        if self.error is not None:
            raise self.error
        return make_pdf(self.pages)


class FakeLLMClient:
    """Implements the LLMClient protocol: answers from a queue and records every prompt.

    Queue dicts (returned as the model's JSON) or LLMError instances (raised). When the
    queue is empty, `default` is returned, so tests only script the calls they care about.
    """

    def __init__(self, model: str = "fake-llm") -> None:
        self._model = model
        self.queue: list[dict[str, Any] | LLMError] = []
        self.default: dict[str, Any] | None = None
        self.calls: list[tuple[str, dict[str, Any], str | None]] = []

    @property
    def model(self) -> str:
        return self._model

    def answer(self, *responses: dict[str, Any] | LLMError) -> None:
        self.queue.extend(responses)

    async def generate_json(
        self, prompt: str, schema: dict[str, Any], *, system: str | None = None
    ) -> LLMResult:
        self.calls.append((prompt, schema, system))
        if self.queue:
            response = self.queue.pop(0)
        elif self.default is not None:
            response = self.default
        else:
            raise AssertionError(f"FakeLLMClient got an unscripted call:\n{prompt[:500]}")
        if isinstance(response, LLMError):
            raise response
        return LLMResult(
            data=response, model=self._model, latency_ms=5, tokens_in=100, tokens_out=50
        )
