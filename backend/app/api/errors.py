from collections.abc import Sequence
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.adapters.db.repo import ResumeNotFoundError, StaleVersionError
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
            content=error.model_dump(),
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
            content=error.model_dump(),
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
            content=error.model_dump(),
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
            content=error.model_dump(),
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
            content=error.model_dump(),
        )
