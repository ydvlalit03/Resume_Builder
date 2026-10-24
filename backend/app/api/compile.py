"""Compile, serve and export resume PDFs (HLD §6.2, §7.1)."""

import asyncio
import uuid

import structlog
from fastapi import APIRouter, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.adapters.compiler_client import CompilerUnavailableError
from app.adapters.db.repo import ResumeNotFoundError
from app.adapters.pdf_cache import InvalidPdfIdError
from app.api.deps import CompileServiceDep, MetricRepoDep, PdfCacheDep, ResumeRepoDep
from app.api.errors import ErrorResponse
from app.domain.filename import export_filename
from app.domain.resume_schema import ResumeData

router = APIRouter(tags=["compile"])
log = structlog.get_logger()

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


@router.get(
    "/resumes/{resume_id}/export",
    response_class=FileResponse,
    responses={
        200: {
            "content": {"application/pdf": {}},
            "description": "Download, named Name_Role_Resume.pdf",
        },
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse, "description": "LaTeX failed; `log` has the TeX log"},
        503: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
)
async def export_resume(
    resume_id: uuid.UUID,
    repo: ResumeRepoDep,
    metrics: MetricRepoDep,
    service: CompileServiceDep,
    cache: PdfCacheDep,
) -> Response:
    """Final PDF as a download named `Name_Role_Resume.pdf` (F5).

    Compiles through the same cache as `/compile`, so exporting what is already previewed
    costs no compile. Records a `pdf_exported` metric event (HLD §5.2).
    """
    resume = await repo.get(resume_id)
    if resume is None:
        raise ResumeNotFoundError(f"Resume {resume_id} not found")

    data = ResumeData.model_validate(resume.data)
    outcome = await service.compile(resume.template_id, data)
    entry = await asyncio.to_thread(cache.get, outcome.pdf_id)
    if entry is None:  # only if the cache entry vanished between compile and read
        raise CompilerUnavailableError("compiled PDF missing from cache")

    filename = export_filename(data.basics.name, resume.role_label)
    props = {
        "pdf_id": outcome.pdf_id,
        "page_count": outcome.page_count,
        "template_id": resume.template_id,
        "cached": outcome.cached,
        "filename": filename.unicode,
    }
    await metrics.record("pdf_exported", resume_id=resume.id, props=props)
    log.info("pdf_exported", resume_id=str(resume.id), **props)

    return FileResponse(
        entry.path,
        media_type="application/pdf",
        headers={
            "Content-Disposition": filename.content_disposition(),
            # Same URL, different bytes after every save: never cache the export itself.
            "Cache-Control": "no-store",
            "X-Page-Count": str(outcome.page_count),
            "X-Pdf-Id": outcome.pdf_id,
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
