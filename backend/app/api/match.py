"""POST /match (T5.1, HLD §10): explainable resume-to-job match."""

import uuid
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.adapters.db.repo import ResumeNotFoundError
from app.api.deps import MatchServiceDep, ResumeRepoDep
from app.api.errors import ErrorResponse
from app.domain.jd_match import SkillMatch

router = APIRouter(tags=["match"])

ERRORS: dict[int | str, dict[str, Any]] = {404: {"model": ErrorResponse}}


class MatchRequest(BaseModel):
    resume_id: uuid.UUID
    jd_text: str = Field(..., min_length=50, max_length=20000, description="The job description")
    use_llm: bool = Field(
        default=True, description="false: tech lexicon only (no AI call, no daily-cap use)"
    )


class EvidenceOut(BaseModel):
    where: str
    text: str


class SkillOut(BaseModel):
    name: str
    importance: Literal["required", "preferred"]
    source: Literal["lexicon", "llm"]
    jd_evidence: str = Field(description="The JD line or quote that asks for it")
    status: Literal["demonstrated", "listed", "missing"]
    evidence: list[EvidenceOut] = Field(description="Where the resume shows it (up to 3)")
    weight: float
    points: float

    @classmethod
    def of(cls, m: SkillMatch) -> "SkillOut":
        return cls(
            name=m.skill.name,
            importance=m.skill.importance,
            source=m.skill.source,
            jd_evidence=m.skill.jd_evidence,
            status=m.status,
            evidence=[EvidenceOut(where=e.where, text=e.text) for e in m.evidence],
            weight=m.weight,
            points=m.points,
        )


class MatchCounts(BaseModel):
    demonstrated: int
    listed: int
    missing: int


class MatchResponse(BaseModel):
    score: int = Field(description="points / possible, 0-100")
    points: float
    possible: float
    counts: MatchCounts
    skills: list[SkillOut] = Field(description="Missing first, then listed, then demonstrated")
    llm_used: bool
    note: str | None
    dropped: list[str] = Field(description="AI skills discarded: their quote is not in the JD")
    generation_id: uuid.UUID | None


@router.post("/match", response_model=MatchResponse, responses=ERRORS)
async def match_resume(
    body: MatchRequest, resumes: ResumeRepoDep, service: MatchServiceDep
) -> MatchResponse:
    """How well a resume fits a job description, and why.

    Each skill the JD asks for is *demonstrated* (a bullet, project or role names it: full
    points), only *listed* in the skills section (0.75), or *missing*. Required skills
    weigh 2, preferred 1. Only what the PDF prints counts: hidden bullets and sections
    do not.
    """
    resume = await resumes.get(body.resume_id)
    if resume is None:
        raise ResumeNotFoundError(f"Resume {body.resume_id} not found")
    outcome = await service.match(resume, body.jd_text, use_llm=body.use_llm)
    r = outcome.result
    statuses = [m.status for m in r.skills]
    return MatchResponse(
        score=r.score,
        points=r.points,
        possible=r.possible,
        counts=MatchCounts(
            demonstrated=statuses.count("demonstrated"),
            listed=statuses.count("listed"),
            missing=statuses.count("missing"),
        ),
        skills=[SkillOut.of(m) for m in r.skills],
        llm_used=outcome.llm_used,
        note=outcome.note,
        dropped=outcome.dropped,
        generation_id=outcome.generation_id,
    )
