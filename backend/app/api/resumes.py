import copy
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from app.adapters.db.repo import ResumeNotFoundError
from app.api.deps import MetricRepoDep, RenderServiceDep, ResumeRepoDep, TemplateRegistryDep
from app.api.errors import ErrorResponse
from app.domain.resume_schema import Basics, ResumeData
from app.services.template_registry import TemplateRegistry

router = APIRouter(prefix="/resumes", tags=["resumes"])

# Documented error shapes, so generated frontend types (T2.1) know about them.
NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "Resume not found or deleted"}
}
CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {"model": ErrorResponse, "description": "Stale version: reload, then retry"}
}


class ResumeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    role_label: str
    template_id: str
    version: int
    schema_version: int
    duplicated_from: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class ResumeResponse(ResumeSummary):
    data: ResumeData


def get_default_resume_data() -> ResumeData:
    return ResumeData(
        basics=Basics(
            name="Your Name",
            email="you@example.com",
            phone="+1 (555) 000-0000",
            location="City, Country",
            links=[],
        )
    )


def ensure_template_exists(registry: TemplateRegistry, template_id: str | None) -> None:
    """Reject unknown template ids with the same 422 shape as schema errors."""
    if template_id is not None and not registry.exists(template_id):
        raise RequestValidationError(
            [
                {
                    "loc": ("body", "template_id"),
                    "msg": f"Unknown template '{template_id}'",
                    "type": "unknown_template",
                }
            ]
        )


class ResumeCreateRequest(BaseModel):
    title: str = Field(..., min_length=1)
    role_label: str = Field(..., min_length=1)
    template_id: str = Field(default="jake_ats", min_length=1)
    data: ResumeData | None = None


class ResumeDuplicateRequest(BaseModel):
    title: str = Field(..., min_length=1, examples=["Data Analyst"])
    role_label: str = Field(..., min_length=1, examples=["Data Analyst"])


class ResumeDataUpdateRequest(BaseModel):
    version: int = Field(..., ge=1, description="Expected current version for optimistic locking")
    data: ResumeData


class ResumeMetadataUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1)
    role_label: str | None = Field(default=None, min_length=1)
    template_id: str | None = Field(default=None, min_length=1)


@router.get("", response_model=list[ResumeSummary])
async def list_resumes(
    repo: ResumeRepoDep,
) -> list[ResumeSummary]:
    """List all active resumes without heavy document data."""
    resumes = await repo.list()
    return [ResumeSummary.model_validate(r) for r in resumes]


@router.post("", response_model=ResumeResponse, status_code=status.HTTP_201_CREATED)
async def create_resume(
    payload: ResumeCreateRequest,
    response: Response,
    repo: ResumeRepoDep,
    metrics: MetricRepoDep,
    registry: TemplateRegistryDep,
) -> ResumeResponse:
    """Create a new resume with structured data and set Location header."""
    ensure_template_exists(registry, payload.template_id)
    resume_data = payload.data or get_default_resume_data()
    data_dict = resume_data.model_dump(mode="json")

    created = await repo.create(
        title=payload.title,
        role_label=payload.role_label,
        data=data_dict,
        template_id=payload.template_id,
    )
    await metrics.record("version_created", resume_id=created.id, props={"duplicated_from": None})
    response.headers["Location"] = f"/api/v1/resumes/{created.id}"
    return ResumeResponse.model_validate(created)


@router.post(
    "/{resume_id}/duplicate",
    response_model=ResumeResponse,
    status_code=status.HTTP_201_CREATED,
    responses=NOT_FOUND,
)
async def duplicate_resume(
    resume_id: uuid.UUID,
    payload: ResumeDuplicateRequest,
    response: Response,
    repo: ResumeRepoDep,
    metrics: MetricRepoDep,
) -> ResumeResponse:
    """Copy a resume into a new, independent version (F7), e.g. "ML Engineer" -> "Data Analyst".

    Data and template are copied; later edits to either never affect the other. Records a
    `version_created` event, the start of the time-to-tailored-resume metric (T4.7).
    """
    source = await repo.get(resume_id)
    if source is None:
        raise ResumeNotFoundError(f"Resume {resume_id} not found")
    clone = await repo.create(
        title=payload.title,
        role_label=payload.role_label,
        data=copy.deepcopy(source.data),
        template_id=source.template_id,
        duplicated_from=source.id,
        schema_version=source.schema_version,
    )
    await metrics.record(
        "version_created", resume_id=clone.id, props={"duplicated_from": str(source.id)}
    )
    response.headers["Location"] = f"/api/v1/resumes/{clone.id}"
    return ResumeResponse.model_validate(clone)


@router.get("/{resume_id}", response_model=ResumeResponse, responses=NOT_FOUND)
async def get_resume(
    resume_id: uuid.UUID,
    repo: ResumeRepoDep,
) -> ResumeResponse:
    """Get complete resume including structured document data."""
    resume = await repo.get(resume_id)
    if resume is None:
        raise ResumeNotFoundError(f"Resume {resume_id} not found")
    return ResumeResponse.model_validate(resume)


@router.get(
    "/{resume_id}/tex",
    response_class=PlainTextResponse,
    responses={
        200: {"content": {"text/plain": {}}, "description": "Rendered LaTeX source"},
        **NOT_FOUND,
    },
)
async def get_resume_tex(
    resume_id: uuid.UUID,
    repo: ResumeRepoDep,
    renderer: RenderServiceDep,
) -> PlainTextResponse:
    """Rendered .tex for the resume's current template (debugging and learning, HLD §6.2)."""
    resume = await repo.get(resume_id)
    if resume is None:
        raise ResumeNotFoundError(f"Resume {resume_id} not found")
    data = ResumeData.model_validate(resume.data)
    tex = renderer.render_tex(resume.template_id, data)
    return PlainTextResponse(tex)


@router.put("/{resume_id}/data", response_model=ResumeResponse, responses={**NOT_FOUND, **CONFLICT})
async def update_resume_data(
    resume_id: uuid.UUID,
    payload: ResumeDataUpdateRequest,
    repo: ResumeRepoDep,
) -> ResumeResponse:
    """Atomic update of the whole document with optimistic locking version check."""
    updated = await repo.update_data(
        resume_id=resume_id,
        expected_version=payload.version,
        data=payload.data.model_dump(mode="json"),
    )
    return ResumeResponse.model_validate(updated)


@router.patch("/{resume_id}", response_model=ResumeResponse, responses=NOT_FOUND)
async def update_resume_metadata(
    resume_id: uuid.UUID,
    payload: ResumeMetadataUpdateRequest,
    repo: ResumeRepoDep,
    registry: TemplateRegistryDep,
) -> ResumeResponse:
    """Update resume metadata (title, role_label, template_id)."""
    ensure_template_exists(registry, payload.template_id)
    updated = await repo.update_metadata(
        resume_id=resume_id,
        title=payload.title,
        role_label=payload.role_label,
        template_id=payload.template_id,
    )
    return ResumeResponse.model_validate(updated)


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT, responses=NOT_FOUND)
async def delete_resume(
    resume_id: uuid.UUID,
    repo: ResumeRepoDep,
) -> Response:
    """Soft delete resume."""
    await repo.soft_delete(resume_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
