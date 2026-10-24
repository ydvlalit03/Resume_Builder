"""Test doubles for the compiler service (no Docker needed)."""

import io

from pypdf import PdfWriter

from app.adapters.compiler_client import CompilerError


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
