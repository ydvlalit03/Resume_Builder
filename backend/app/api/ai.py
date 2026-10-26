"""AI endpoints (HLD §6.3). They return proposals and never write resume data."""

import uuid
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.adapters.db.repo import ResumeNotFoundError
from app.api.deps import AIServiceDep, ResumeRepoDep
from app.api.errors import ErrorResponse
from app.domain.ai_inputs import BulletInput
from app.services.ai_service import GeneratedBullet, TransformAction

router = APIRouter(prefix="/ai", tags=["ai"])

AI_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "Resume or item not found"},
    502: {"model": ErrorResponse, "description": "The model's answer was unusable; retry"},
    503: {"model": ErrorResponse, "description": "AI not configured or provider unavailable"},
}


class BulletsRequest(BaseModel):
    resume_id: uuid.UUID
    item_id: str = Field(..., min_length=1, description="Id of a project, internship or position")
    input: BulletInput


class Span(BaseModel):
    start: int
    end: int


class FixedViolation(BaseModel):
    kind: Literal["number", "tech"]
    term: str
    action: Literal["replaced", "removed", "flagged"]


class BulletProposal(BaseModel):
    text: str
    placeholders: list[Span] = Field(description="[X%] / [X] spans the user must fill in")
    violations_fixed: list[FixedViolation]
    warnings: list[Literal["too_long", "weak_verb"]]

    @classmethod
    def of(cls, bullet: GeneratedBullet) -> "BulletProposal":
        return cls(
            text=bullet.text,
            placeholders=[Span(start=s, end=e) for s, e in bullet.placeholders],
            violations_fixed=[
                FixedViolation(kind=v.kind, term=v.term, action=v.action)
                for v in bullet.violations_fixed
            ],
            warnings=bullet.warnings,
        )


class BulletsResponse(BaseModel):
    generation_id: uuid.UUID
    bullets: list[BulletProposal] = Field(min_length=3, max_length=3)


@router.post("/bullets", response_model=BulletsResponse, responses=AI_ERRORS)
async def generate_bullets(
    body: BulletsRequest, resumes: ResumeRepoDep, service: AIServiceDep
) -> BulletsResponse:
    """Three fact-checked bullet proposals for one project, internship or position.

    Numbers the user did not give become `[X%]` / `[X]` placeholders. Technologies the
    user did not mention are removed. Save accepted bullets with `PUT /resumes/{id}/data`.
    """
    resume = await resumes.get(body.resume_id)
    if resume is None:
        raise ResumeNotFoundError(f"Resume {body.resume_id} not found")
    generation = await service.generate_bullets(resume, body.item_id, body.input)
    return BulletsResponse(
        generation_id=generation.id,
        bullets=[BulletProposal.of(b) for b in generation.bullets],
    )


class TransformRequest(BaseModel):
    generation_id: uuid.UUID | None = Field(
        default=None,
        description="The generation the bullet came from, so the same facts are used",
    )
    resume_id: uuid.UUID
    item_id: str = Field(..., min_length=1)
    bullet_text: str = Field(..., min_length=10, max_length=400)
    action: TransformAction


class TransformResponse(BaseModel):
    generation_id: uuid.UUID
    bullet: BulletProposal


@router.post("/bullets/transform", response_model=TransformResponse, responses=AI_ERRORS)
async def transform_bullet(
    body: TransformRequest, resumes: ResumeRepoDep, service: AIServiceDep
) -> TransformResponse:
    """Rewrite one bullet: `regenerate` (a different one), `shorter`, or `more_technical`.

    The result goes through the same fact check as `/ai/bullets`. `shorter` always returns
    fewer characters than `bullet_text`, or a 502 if the model could not manage it.
    """
    resume = await resumes.get(body.resume_id)
    if resume is None:
        raise ResumeNotFoundError(f"Resume {body.resume_id} not found")
    generation = await service.transform(
        resume, body.item_id, body.bullet_text, body.action, body.generation_id
    )
    return TransformResponse(
        generation_id=generation.id, bullet=BulletProposal.of(generation.bullets[0])
    )
