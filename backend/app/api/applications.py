"""Application tracker (T5.7, HLD §10): one card per job application, moved across stages."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from app.adapters.db.models import Application
from app.adapters.db.repo import ResumeRepository
from app.api.deps import ApplicationRepoDep, JobRepoDep, ResumeRepoDep
from app.api.errors import ErrorResponse
from app.domain.applications import Stage

router = APIRouter(prefix="/applications", tags=["applications"])

NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "Application not found or deleted"}
}


class ApplicationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    company: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=200, description="Role, e.g. ML Intern")
    url: HttpUrl | None = None
    resume_id: uuid.UUID | None = Field(default=None, description="The resume version sent")
    stage: Stage = "applied"
    applied_at: datetime | None = Field(
        default=None,
        description="When you applied. Leave empty for now; set a past date to log older ones.",
    )
    source: str | None = Field(default=None, max_length=100, examples=["LinkedIn", "Referral"])
    notes: str = Field(default="", max_length=5000)
    job_id: uuid.UUID | None = Field(default=None, description="The job from GET /jobs, if any")


class ApplicationUpdate(BaseModel):
    """Only the fields sent are changed. A new `stage` is recorded in the history."""

    model_config = ConfigDict(str_strip_whitespace=True)

    company: str | None = Field(default=None, min_length=1, max_length=200)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    url: HttpUrl | None = None
    resume_id: uuid.UUID | None = None
    stage: Stage | None = None
    applied_at: datetime | None = None
    source: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=5000)


class StageChange(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_stage: Stage | None
    to_stage: Stage
    created_at: datetime


class ApplicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company: str
    title: str
    url: str | None
    resume_id: uuid.UUID | None
    resume_title: str | None = None
    job_id: uuid.UUID | None = None
    stage: Stage
    applied_at: datetime | None
    source: str | None
    notes: str
    created_at: datetime
    updated_at: datetime


class ApplicationDetail(ApplicationResponse):
    history: list[StageChange]


async def _ensure_resume(resumes: ResumeRepository, resume_id: uuid.UUID | None) -> None:
    if resume_id is not None and await resumes.get(resume_id) is None:
        raise RequestValidationError(
            [{"loc": ("body", "resume_id"), "msg": "Unknown resume", "type": "unknown_resume"}]
        )


async def _titles(resumes: ResumeRepository) -> dict[uuid.UUID, str]:
    return {r.id: r.title for r in await resumes.list(include_deleted=True)}


def _response(app: Application, titles: dict[uuid.UUID, str]) -> ApplicationResponse:
    out = ApplicationResponse.model_validate(app)
    out.resume_title = titles.get(app.resume_id) if app.resume_id else None
    return out


@router.post("", response_model=ApplicationResponse, status_code=status.HTTP_201_CREATED)
async def create_application(
    body: ApplicationCreate,
    response: Response,
    repo: ApplicationRepoDep,
    resumes: ResumeRepoDep,
    jobs: JobRepoDep,
) -> ApplicationResponse:
    """Add a card. Applications created in a submitted stage get `applied_at` = now
    unless you give a date, so past applications can be logged for the baseline."""
    await _ensure_resume(resumes, body.resume_id)
    if body.job_id is not None:
        await jobs.get(body.job_id)  # 404 for an unknown job
    data = body.model_dump()
    data["url"] = str(body.url) if body.url else None
    created = await repo.create(**data)
    response.headers["Location"] = f"/api/v1/applications/{created.id}"
    return _response(created, await _titles(resumes))


@router.get("", response_model=list[ApplicationResponse])
async def list_applications(
    repo: ApplicationRepoDep,
    resumes: ResumeRepoDep,
    stage: Annotated[Stage | None, Query()] = None,
    resume_id: Annotated[uuid.UUID | None, Query()] = None,
) -> list[ApplicationResponse]:
    """All cards, most recently changed first."""
    titles = await _titles(resumes)
    return [_response(a, titles) for a in await repo.list_active(stage=stage, resume_id=resume_id)]


@router.get("/{application_id}", response_model=ApplicationDetail, responses=NOT_FOUND)
async def get_application(
    application_id: uuid.UUID, repo: ApplicationRepoDep, resumes: ResumeRepoDep
) -> ApplicationDetail:
    app = await repo.get(application_id)
    base = _response(app, await _titles(resumes))
    history = [StageChange.model_validate(e) for e in await repo.history(application_id)]
    return ApplicationDetail(**base.model_dump(), history=history)


@router.patch("/{application_id}", response_model=ApplicationResponse, responses=NOT_FOUND)
async def update_application(
    application_id: uuid.UUID,
    body: ApplicationUpdate,
    repo: ApplicationRepoDep,
    resumes: ResumeRepoDep,
) -> ApplicationResponse:
    """Edit a card or move it to another stage (any stage to any stage)."""
    fields = body.model_dump(exclude_unset=True)
    for required in ("company", "title"):
        if required in fields and fields[required] is None:
            raise RequestValidationError(
                [{"loc": ("body", required), "msg": "Cannot be empty", "type": "missing"}]
            )
    if "stage" in fields and fields["stage"] is None:
        del fields["stage"]
    if "notes" in fields and fields["notes"] is None:
        fields["notes"] = ""
    if "url" in fields:
        fields["url"] = str(fields["url"]) if fields["url"] else None
    if fields.get("resume_id") is not None:
        await _ensure_resume(resumes, fields["resume_id"])
    updated = await repo.update(application_id, **fields)
    return _response(updated, await _titles(resumes))


@router.delete("/{application_id}", status_code=status.HTTP_204_NO_CONTENT, responses=NOT_FOUND)
async def delete_application(application_id: uuid.UUID, repo: ApplicationRepoDep) -> Response:
    await repo.soft_delete(application_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
