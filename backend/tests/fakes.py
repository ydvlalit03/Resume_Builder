"""Test doubles for the compiler, the LLM and GitHub (no Docker, key or network needed)."""

import io
from collections.abc import Callable
from typing import Any

import httpx2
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


SHA = "a" * 40


class FakeGitHub:
    """Serves one repo the way api.github.com does, and counts requests per path."""

    def __init__(self) -> None:
        self.sha: str | None = SHA
        self.readme = "# Sports bot\nBuilt with LangChain and Pathway."
        self.private = False
        self.requests: list[str] = []
        self.override: Callable[[httpx2.Request], httpx2.Response | None] | None = None

    def handler(self, req: httpx2.Request) -> httpx2.Response:
        path = req.url.path.lower()  # GitHub matches owner/repo case-insensitively
        self.requests.append(path)
        if self.override and (resp := self.override(req)) is not None:
            return resp
        base = "/repos/lalit/sports-bot"
        if path == base:
            return httpx2.Response(200, json=self.meta())
        if path == f"{base}/commits/main":
            if self.sha is None:
                return httpx2.Response(409, json={"message": "Git Repository is empty."})
            return httpx2.Response(200, text=self.sha)
        if path == f"{base}/readme":
            return httpx2.Response(200, text=self.readme)
        if path == f"{base}/languages":
            return httpx2.Response(200, json={"TypeScript": 250, "Python": 750})
        if path == f"{base}/contents":
            return httpx2.Response(
                200,
                json=[
                    {"name": "README.md", "type": "file"},
                    {"name": "src", "type": "dir"},
                    {"name": "Dockerfile", "type": "file"},
                    {"name": "api", "type": "dir"},
                ],
            )
        if path == f"{base}/commits":
            return httpx2.Response(200, json=[commit(m) for m in self.commit_messages()])
        return httpx2.Response(404, json={"message": "Not Found"})

    def meta(self) -> dict[str, Any]:
        return {
            "name": "sports-bot",
            "owner": {"login": "lalit"},
            "html_url": "https://github.com/lalit/sports-bot",
            "private": self.private,
            "default_branch": "main",
            "description": "RAG chatbot for live sports",
            "topics": ["rag", "langchain"],
        }

    @staticmethod
    def commit_messages() -> list[str]:
        return [
            "feat: stream match updates with Pathway\n\nLonger body",
            "Merge pull request #3 from lalit/feature",
            "fix: retry LangChain calls",
        ]


def commit(message: str) -> dict[str, Any]:
    return {"commit": {"message": message}}
