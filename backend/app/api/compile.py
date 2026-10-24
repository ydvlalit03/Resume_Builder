"""Compile a resume to PDF and serve cached PDFs (HLD §6.2, §7.1)."""

import asyncio
import uuid

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.adapters.db.repo import ResumeNotFoundError
from app.adapters.pdf_cache import InvalidPdfIdError
from app.api.deps import CompileServiceDep, PdfCacheDep, ResumeRepoDep
from app.api.errors import ErrorResponse
from app.domain.resume_schema import ResumeData

router = APIRouter(tags=["compile"])

# pdf ids are content hashes: the bytes behind an id never change, so caches may keep
# them forever. "immutable" also stops browsers revalidating on reload.
IMMUTABLE = "public, max-age=31536000, immutable"


class LongestBullet(BaseModel):
    id: str
    text: str
    length: int


class Overflow(BaseModel):
    longest_bullets: list[LongestBullet]


class CompileResponse(BaseModel):
    pdf_id: str
    page_count: int
    cached: bool
    compile_ms: int
    overflow: Overflow | None


@router.post(
    "/resumes/{resume_id}/compile",
    response_model=CompileResponse,
    responses={
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse, "description": "LaTeX failed; `log` has the TeX log"},
        503: {"model": ErrorResponse, "description": "Compiler unavailable or busy"},
        504: {"model": ErrorResponse, "description": "Compile exceeded the hard timeout"},
    },
)
async def compile_resume(
    resume_id: uuid.UUID, repo: ResumeRepoDep, service: CompileServiceDep
) -> CompileResponse:
    """Render the resume's current data with its template and compile it to PDF.

    Identical input returns the cached PDF without calling the compiler (`cached: true`).
    Fetch the bytes from `GET /pdfs/{pdf_id}`.
    """
    resume = await repo.get(resume_id)
    if resume is None:
        raise ResumeNotFoundError(f"Resume {resume_id} not found")

    outcome = await service.compile(resume.template_id, ResumeData.model_validate(resume.data))
    overflow = (
        Overflow(
            longest_bullets=[
                LongestBullet(id=b.id, text=b.text, length=b.length)
                for b in outcome.longest_bullets
            ]
        )
        if outcome.longest_bullets is not None
        else None
    )
    return CompileResponse(
        pdf_id=outcome.pdf_id,
        page_count=outcome.page_count,
        cached=outcome.cached,
        compile_ms=outcome.compile_ms,
        overflow=overflow,
    )


@router.get(
    "/pdfs/{pdf_id}",
    response_class=FileResponse,
    responses={
        200: {"content": {"application/pdf": {}}, "description": "The PDF bytes"},
        304: {"description": "Not modified (If-None-Match matched)"},
        404: {"model": ErrorResponse},
    },
)
async def get_pdf(pdf_id: str, request: Request, cache: PdfCacheDep) -> Response:
    """Cached PDF bytes. Ids are content hashes, so responses are cacheable forever."""
    try:
        entry = await asyncio.to_thread(cache.get, pdf_id)
    except InvalidPdfIdError:
        entry = None  # malformed ids (incl. path traversal attempts) are simply not found
    if entry is None:
        return _not_found(pdf_id)

    etag = f'"{pdf_id}"'
    if request.headers.get("if-none-match") == etag:
        return Response(
            status_code=status.HTTP_304_NOT_MODIFIED,
            headers={"ETag": etag, "Cache-Control": IMMUTABLE},
        )
    return FileResponse(
        entry.path,
        media_type="application/pdf",
        headers={
            "ETag": etag,
            "Cache-Control": IMMUTABLE,
            "Content-Disposition": f'inline; filename="{pdf_id[:12]}.pdf"',
            "X-Page-Count": str(entry.page_count),
        },
    )


def _not_found(pdf_id: str) -> Response:
    error = ErrorResponse(
        type="not_found",
        title="PDF Not Found",
        status=status.HTTP_404_NOT_FOUND,
        detail="No compiled PDF with this id. Compile the resume first.",
    )
    return Response(
        content=error.model_dump_json(),
        status_code=status.HTTP_404_NOT_FOUND,
        media_type="application/json",
    )
