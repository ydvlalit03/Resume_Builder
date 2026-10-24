"""Render -> hash -> cache -> compile (HLD §7.1).

resume data
  -> RenderService.render_tex        (escaped .tex)
  -> pdf_id = sha256(tex, template version, compiler version)
  -> cache hit?  return it            (no compiler call: ~ms)
  -> compiler.compile(tex)            (sandboxed Tectonic: ~1-2 s)
  -> page count from the PDF (pypdf) -> cache.put
"""

import asyncio
import io
import time
from dataclasses import dataclass

import structlog
from pypdf import PdfReader

from app.adapters.compiler_client import Compiler, CompilerUnavailableError
from app.adapters.pdf_cache import PdfCache
from app.domain.overflow import LongBullet, longest_bullets
from app.domain.pdf_id import pdf_id_for
from app.domain.resume_schema import ResumeData
from app.services.render_service import RenderService

log = structlog.get_logger()


@dataclass(frozen=True)
class CompileOutcome:
    pdf_id: str
    page_count: int
    cached: bool
    compile_ms: int
    longest_bullets: list[LongBullet] | None  # only when the resume overflows one page


def count_pages(pdf: bytes) -> int:
    """Page count read from the PDF itself, so it is right even for cached entries."""
    pages = len(PdfReader(io.BytesIO(pdf)).pages)
    if pages < 1:
        raise CompilerUnavailableError("compiler returned a PDF with no pages")
    return pages


class CompileService:
    def __init__(self, renderer: RenderService, cache: PdfCache, compiler: Compiler) -> None:
        self.renderer = renderer
        self.cache = cache
        self.compiler = compiler

    async def compile(self, template_id: str, data: ResumeData) -> CompileOutcome:
        started = time.perf_counter()
        meta = self.renderer.registry.get(template_id)
        tex = self.renderer.render_tex(template_id, data)
        pdf_id = pdf_id_for(tex, meta.version, await self.compiler.version())

        entry = await asyncio.to_thread(self.cache.get, pdf_id)
        cached = entry is not None
        if entry is None:
            pdf = await self.compiler.compile(tex)
            page_count = await asyncio.to_thread(count_pages, pdf)
            entry = await asyncio.to_thread(self.cache.put, pdf_id, pdf, page_count)

        compile_ms = round((time.perf_counter() - started) * 1000)
        log.info(
            "compile",
            pdf_id=pdf_id,
            template_id=template_id,
            template_version=meta.version,
            cached=cached,
            compile_ms=compile_ms,
            page_count=entry.page_count,
        )
        return CompileOutcome(
            pdf_id=pdf_id,
            page_count=entry.page_count,
            cached=cached,
            compile_ms=compile_ms,
            longest_bullets=longest_bullets(data) if entry.page_count > 1 else None,
        )
