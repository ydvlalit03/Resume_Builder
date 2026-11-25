"""POST /tailor, GET /tailor/{id} (T5.2, HLD §10): proposed edits for one job.

A proposal never changes the resume. Each edit names a path built from stable ids, the
text there now and the suggested text, already through the fact checker.
POST /tailor/{id}/apply (T5.3) writes the accepted edits into a new resume version.
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.adapters.db.repo import ResumeNotFoundError
from app.api.deps import MetricRepoDep, ResumeRepoDep, TailorRepoDep, TailorServiceDep
from app.api.errors import ErrorResponse
from app.api.resumes import ResumeSummary
from app.domain.resume_schema import ResumeData
from app.domain.tailor import TailorConflictError, UnknownEditError, apply_edits

router = APIRouter(prefix="/tailor", tags=["tailor"])

ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse},
    429: {"model": ErrorResponse, "description": "Daily AI limit reached"},
    502: {"model": ErrorResponse, "description": "The model gave no usable answer"},
    503: {"model": ErrorResponse, "description": "The model is unavailable"},
}


class TailorRequest(BaseModel):
    resume_id: uuid.UUID
    jd_text: str = Field(..., min_length=50, max_length=20000, description="The job description")


class ViolationOut(BaseModel):
    kind: Literal["number", "tech"]
    term: str
    action: Literal["replaced", "removed", "flagged"]


class TailorEdit(BaseModel):
    edit_id: str = Field(examples=["e1"])
    kind: Literal["bullet", "summary", "skills_order"]
    path: str = Field(examples=["projects[prj_1].bullets[b_prj_2].text"])
    where: str = Field(examples=["Projects · Pathway RAG Chatbot"])
    before: str | list[str]
    after: str | list[str] = Field(description="A list for skills_order, text otherwise")
    reason: str
    skills_gained: list[str] = Field(description="JD skills this edit alone moves up")
    skills_lost: list[str] = Field(description="JD skills this edit stops showing")
    violations_fixed: list[ViolationOut] = Field(
        description="What the fact checker changed in `after`"
    )
    placeholders: list[list[int]] = Field(description="[start, end) of each [X] to fill in")
    warnings: list[str] = Field(description="too_long, weak_verb, dropped_number")


class TailorProposalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    resume_id: uuid.UUID
    base_version: int = Field(description="Resume version the edits were made against")
    status: Literal["pending", "applied"]
    score_before: int = Field(description="Match score now (tech lexicon skills)")
    score_after: int = Field(description="Match score if every edit is accepted")
    edits: list[TailorEdit]
    note: str | None
    applied_resume_id: uuid.UUID | None
    created_at: datetime


@router.post(
    "",
    response_model=TailorProposalResponse,
    status_code=status.HTTP_201_CREATED,
    responses=ERRORS,
)
async def tailor_resume(
    body: TailorRequest, resumes: ResumeRepoDep, service: TailorServiceDep
) -> TailorProposalResponse:
    """Suggest edits that fit this resume to a job description, for the user to review.

    Bullets may only use facts from their own entry; the summary may use anything the
    resume prints. Skills the resume does not show are never added. Skill categories are
    reordered so the skills the job asks for come first.
    """
    resume = await resumes.get(body.resume_id)
    if resume is None:
        raise ResumeNotFoundError(f"Resume {body.resume_id} not found")
    proposal = await service.propose(resume, body.jd_text)
    return TailorProposalResponse.model_validate(proposal)


@router.get("/{proposal_id}", response_model=TailorProposalResponse, responses=ERRORS)
async def get_proposal(proposal_id: uuid.UUID, repo: TailorRepoDep) -> TailorProposalResponse:
    return TailorProposalResponse.model_validate(await repo.get(proposal_id))


class ApplyRequest(BaseModel):
    accepted_edit_ids: list[str] = Field(..., min_length=1, examples=[["e1", "e3"]])
    edited: dict[str, str] = Field(
        default_factory=dict,
        description="edit_id -> the user's own wording, replacing that edit's `after`",
    )
    title: str | None = Field(
        default=None, min_length=1, description='Default: "<title> (tailored)"'
    )
    role_label: str | None = Field(default=None, min_length=1)


class SkippedEdit(BaseModel):
    edit_id: str
    reason: str


class ApplyResponse(BaseModel):
    resume: ResumeSummary = Field(description="The new version")
    applied: list[str]
    skipped: list[SkippedEdit] = Field(description="Accepted edits whose line changed since")
    proposal: TailorProposalResponse


@router.post(
    "/{proposal_id}/apply",
    response_model=ApplyResponse,
    status_code=status.HTTP_201_CREATED,
    responses={**ERRORS, 409: {"model": ErrorResponse}},
)
async def apply_proposal(
    proposal_id: uuid.UUID,
    body: ApplyRequest,
    response: Response,
    repo: TailorRepoDep,
    resumes: ResumeRepoDep,
    metrics: MetricRepoDep,
) -> ApplyResponse:
    """Create a new resume version with the accepted edits; the original is untouched.

    An edit is skipped (and listed in `skipped`) when its line changed or was deleted
    after the proposal was made. 409 if the proposal was already applied or nothing is
    left to apply.
    """
    proposal = await repo.get(proposal_id)
    if proposal.status == "applied":
        raise TailorConflictError("These suggestions were already applied.")
    source = await resumes.get(proposal.resume_id)
    if source is None:
        raise ResumeNotFoundError(f"Resume {proposal.resume_id} not found")
    try:
        data, applied, skipped = apply_edits(
            source.data, proposal.edits, body.accepted_edit_ids, body.edited
        )
    except UnknownEditError as exc:
        raise RequestValidationError(
            [{"loc": ("body", "accepted_edit_ids"), "msg": str(exc), "type": "unknown_edit"}]
        ) from exc
    if not applied:
        raise TailorConflictError(
            "None of the accepted edits still fit: those lines changed after the suggestions."
        )
    try:
        valid = ResumeData.model_validate(data)
    except ValidationError as exc:
        raise RequestValidationError(
            [{"loc": ("body", "edited"), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        ) from exc

    clone = await resumes.create(
        title=body.title or f"{source.title} (tailored)",
        role_label=body.role_label or source.role_label,
        data=valid.model_dump(mode="json"),
        template_id=source.template_id,
        duplicated_from=source.id,
        schema_version=source.schema_version,
    )
    # Starts the time-to-tailored-resume clock (T4.7), like a duplicate.
    await metrics.record(
        "version_created",
        resume_id=clone.id,
        props={"duplicated_from": str(source.id), "tailor_proposal_id": str(proposal.id)},
    )
    await metrics.record(
        "tailor_applied",
        resume_id=clone.id,
        props={
            "proposal_id": str(proposal.id),
            "proposed": len(proposal.edits),
            "accepted": len(applied),
            "edited": len([i for i in applied if i in body.edited]),
            "skipped": len(skipped),
        },
    )
    proposal = await repo.mark_applied(proposal, applied, clone.id)
    response.headers["Location"] = f"/api/v1/resumes/{clone.id}"
    return ApplyResponse(
        resume=ResumeSummary.model_validate(clone),
        applied=applied,
        skipped=[SkippedEdit(edit_id=s.edit_id, reason=s.reason) for s in skipped],
        proposal=TailorProposalResponse.model_validate(proposal),
    )
