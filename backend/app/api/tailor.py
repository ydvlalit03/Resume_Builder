"""POST /tailor, GET /tailor/{id} (T5.2, HLD §10): proposed edits for one job.

A proposal never changes the resume. Each edit names a path built from stable ids, the
text there now and the suggested text, already through the fact checker. Applying the
accepted edits as a new version is T5.3.
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, status
from pydantic import BaseModel, ConfigDict, Field

from app.adapters.db.repo import ResumeNotFoundError
from app.api.deps import ResumeRepoDep, TailorRepoDep, TailorServiceDep
from app.api.errors import ErrorResponse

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
