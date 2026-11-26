from collections.abc import Sequence
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.adapters.compiler_client import (
    CompilerUnavailableError,
    CompileTimeoutError,
    TexCompileError,
)
from app.adapters.db.repo import (
    ApplicationNotFoundError,
    GenerationNotFoundError,
    JobNotFoundError,
    ResumeNotFoundError,
    StaleVersionError,
    TailorProposalNotFoundError,
)
from app.adapters.github_client import (
    GitHubRateLimitError,
    GitHubUnavailableError,
    InvalidRepoUrlError,
    RepoNotFoundError,
)
from app.adapters.llm_client import LLMBadOutputError, LLMUnavailableError
from app.domain.resume_items import ItemNotFoundError
from app.domain.tailor import TailorConflictError
from app.services.ai_service import AIDailyCapError
from app.services.job_fetch_service import JobFetchBusyError
from app.services.template_registry import TemplateNotFoundError


class ErrorDetail(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ErrorResponse(BaseModel):
    type: str
    title: str
    status: int
    detail: str
    errors: list[ErrorDetail] = []
    # Extension member (RFC 7807 allows them): the TeX log when a compile fails.
    log: str | None = None


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ResumeNotFoundError)
    async def resume_not_found_handler(request: Request, exc: ResumeNotFoundError) -> JSONResponse:
        error = ErrorResponse(
            type="not_found",
            title="Resume Not Found",
            status=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(ItemNotFoundError)
    async def item_not_found_handler(request: Request, exc: ItemNotFoundError) -> JSONResponse:
        error = ErrorResponse(
            type="item_not_found",
            title="Resume Item Not Found",
            status=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(ApplicationNotFoundError)
    async def application_not_found_handler(
        request: Request, exc: ApplicationNotFoundError
    ) -> JSONResponse:
        error = ErrorResponse(
            type="application_not_found",
            title="Application Not Found",
            status=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(GenerationNotFoundError)
    async def generation_not_found_handler(
        request: Request, exc: GenerationNotFoundError
    ) -> JSONResponse:
        error = ErrorResponse(
            type="generation_not_found",
            title="AI Generation Not Found",
            status=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(TailorProposalNotFoundError)
    async def tailor_not_found_handler(
        request: Request, exc: TailorProposalNotFoundError
    ) -> JSONResponse:
        error = ErrorResponse(
            type="tailor_proposal_not_found",
            title="Tailor Proposal Not Found",
            status=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(TailorConflictError)
    async def tailor_conflict_handler(request: Request, exc: TailorConflictError) -> JSONResponse:
        error = ErrorResponse(
            type="tailor_conflict",
            title="Cannot Apply These Edits",
            status=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content=error.model_dump(exclude_none=True)
        )

    @app.exception_handler(JobNotFoundError)
    async def job_not_found_handler(request: Request, exc: JobNotFoundError) -> JSONResponse:
        error = ErrorResponse(
            type="job_not_found",
            title="Job Not Found",
            status=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND, content=error.model_dump(exclude_none=True)
        )

    @app.exception_handler(JobFetchBusyError)
    async def job_fetch_busy_handler(request: Request, exc: JobFetchBusyError) -> JSONResponse:
        error = ErrorResponse(
            type="job_fetch_busy",
            title="Job Fetch Already Running",
            status=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content=error.model_dump(exclude_none=True)
        )

    @app.exception_handler(TemplateNotFoundError)
    async def template_not_found_handler(
        request: Request, exc: TemplateNotFoundError
    ) -> JSONResponse:
        # Reached when a stored resume points at a template that was removed from the repo.
        error = ErrorResponse(
            type="template_not_found",
            title="Template Not Found",
            status=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(TexCompileError)
    async def tex_compile_error_handler(request: Request, exc: TexCompileError) -> JSONResponse:
        # Users never write LaTeX, so this means a template bug or an input the template
        # cannot typeset. The log goes back so the UI (T2.4) can show what failed.
        error = ErrorResponse(
            type="compile_failed",
            title="PDF Compilation Failed",
            status=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            log=exc.log,
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(CompileTimeoutError)
    async def compile_timeout_handler(request: Request, exc: CompileTimeoutError) -> JSONResponse:
        error = ErrorResponse(
            type="compile_timeout",
            title="PDF Compilation Timed Out",
            status=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(CompilerUnavailableError)
    async def compiler_unavailable_handler(
        request: Request, exc: CompilerUnavailableError
    ) -> JSONResponse:
        error = ErrorResponse(
            type="compiler_unavailable",
            title="Compiler Unavailable",
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The PDF compiler is unavailable or busy. Try again shortly.",
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=error.model_dump(exclude_none=True),
            headers={"Retry-After": "2"},
        )

    @app.exception_handler(LLMUnavailableError)
    async def llm_unavailable_handler(request: Request, exc: LLMUnavailableError) -> JSONResponse:
        error = ErrorResponse(
            type="ai_unavailable",
            title="AI Unavailable",
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=error.model_dump(exclude_none=True),
            headers={"Retry-After": "10"},
        )

    @app.exception_handler(AIDailyCapError)
    async def ai_daily_cap_handler(request: Request, exc: AIDailyCapError) -> JSONResponse:
        error = ErrorResponse(
            type="ai_daily_cap",
            title="Daily AI Limit Reached",
            status=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content=error.model_dump(exclude_none=True),
            headers={"Retry-After": str(exc.retry_after_s)},
        )

    @app.exception_handler(LLMBadOutputError)
    async def llm_bad_output_handler(request: Request, exc: LLMBadOutputError) -> JSONResponse:
        # The model answered with something unusable even after a re-prompt. Trying
        # again usually works, so this is a 502 (bad upstream answer), not a 500.
        error = ErrorResponse(
            type="ai_bad_output",
            title="AI Returned an Unusable Answer",
            status=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(InvalidRepoUrlError)
    async def invalid_repo_url_handler(request: Request, exc: InvalidRepoUrlError) -> JSONResponse:
        error = ErrorResponse(
            type="invalid_repo_url",
            title="Invalid GitHub URL",
            status=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(RepoNotFoundError)
    async def repo_not_found_handler(request: Request, exc: RepoNotFoundError) -> JSONResponse:
        error = ErrorResponse(
            type="repo_not_found",
            title="GitHub Repository Not Found",
            status=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(GitHubRateLimitError)
    async def github_rate_limit_handler(
        request: Request, exc: GitHubRateLimitError
    ) -> JSONResponse:
        error = ErrorResponse(
            type="github_rate_limited",
            title="GitHub Rate Limit Reached",
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=error.model_dump(exclude_none=True),
            headers={"Retry-After": str(exc.retry_after_s)},
        )

    @app.exception_handler(GitHubUnavailableError)
    async def github_unavailable_handler(
        request: Request, exc: GitHubUnavailableError
    ) -> JSONResponse:
        error = ErrorResponse(
            type="github_unavailable",
            title="GitHub Unavailable",
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(StaleVersionError)
    async def stale_version_handler(request: Request, exc: StaleVersionError) -> JSONResponse:
        error = ErrorResponse(
            type="version_conflict",
            title="Version Conflict",
            status=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        raw_errors: Sequence[Any] = exc.errors()
        formatted_errors = [
            ErrorDetail(
                loc=list(err.get("loc", [])),
                msg=str(err.get("msg", "")),
                type=str(err.get("type", "")),
            )
            for err in raw_errors
            if isinstance(err, dict)
        ]
        error = ErrorResponse(
            type="validation_error",
            title="Validation Error",
            status=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Request validation failed",
            errors=formatted_errors,
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=error.model_dump(exclude_none=True),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        error = ErrorResponse(
            type="http_error",
            title="HTTP Error",
            status=exc.status_code,
            detail=str(exc.detail),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=error.model_dump(exclude_none=True),
        )
