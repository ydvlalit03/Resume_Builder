"""AI endpoints (HLD §6.3). They return proposals and never write resume data."""

import uuid
from typing import Any, Literal, NoReturn

from fastapi import APIRouter, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field

from app.adapters.db.repo import ResumeNotFoundError
from app.api.deps import AIRepoDep, AIServiceDep, ResumeRepoDep
from app.api.errors import ErrorResponse
from app.domain.ai_inputs import BulletInput
from app.domain.ai_metrics import BulletAction, similarity
from app.services.ai_service import GeneratedBullet, TransformAction

router = APIRouter(prefix="/ai", tags=["ai"])

AI_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "Resume or item not found"},
    429: {"model": ErrorResponse, "description": "Daily AI limit reached; see Retry-After"},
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


class BulletEventRequest(BaseModel):
    generation_id: uuid.UUID
    bullet_index: int = Field(..., ge=0)
    action: BulletAction
    final_text: str | None = Field(
        default=None,
        max_length=1000,
        description="The text the user kept. Required for `edited`; optional for `accepted`.",
    )


@router.post(
    "/events",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"model": ErrorResponse, "description": "Generation not found"},
        422: {"model": ErrorResponse, "description": "Bad bullet_index or missing final_text"},
    },
)
async def record_bullet_event(body: BulletEventRequest, repo: AIRepoDep) -> Response:
    """What the user did with one proposed bullet. Feeds `GET /metrics/ai` (T3.7)."""
    generation = await repo.get_generation(body.generation_id)
    bullets: list[str] = generation.output.get("bullets", [])
    if body.bullet_index >= len(bullets):
        _invalid("bullet_index", f"Generation has {len(bullets)} bullets", "out_of_range")
    if body.action == "edited" and not body.final_text:
        _invalid("final_text", "Required when action is 'edited'", "missing")

    score = None
    if body.action in ("accepted", "edited"):
        generated = bullets[body.bullet_index]
        score = similarity(generated, body.final_text) if body.final_text else 1.0
    await repo.record_event(
        body.generation_id, body.bullet_index, body.action, body.final_text, score
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _invalid(field: str, msg: str, error_type: str) -> NoReturn:
    raise RequestValidationError([{"loc": ("body", field), "msg": msg, "type": error_type}])


class ShortenRequest(BaseModel):
    resume_id: uuid.UUID
    bullet_ids: list[str] = Field(
        ...,
        min_length=1,
        max_length=5,
        description="Usually the overflow's longest_bullets from POST /resumes/{id}/compile",
    )


class ShortenProposal(BaseModel):
    bullet_id: str
    original: str
    proposal: BulletProposal


class ShortenResponse(BaseModel):
    generation_id: uuid.UUID
    bullets: list[ShortenProposal] = Field(description="Index here = bullet_index for events")
    unchanged: list[str] = Field(description="Bullet ids the model could not make shorter")


@router.post("/shorten", response_model=ShortenResponse, responses=AI_ERRORS)
async def shorten_bullets(
    body: ShortenRequest, resumes: ResumeRepoDep, service: AIServiceDep
) -> ShortenResponse:
    """Shorter versions of the resume's longest bullets when it overflows one page (F6).

    Every proposal is shorter than its original and fact-checked against it. Nothing is
    saved: the user accepts proposals and saves through `PUT /resumes/{id}/data`.
    """
    if len(set(body.bullet_ids)) != len(body.bullet_ids):
        _invalid("bullet_ids", "Bullet ids must be unique", "duplicate")
    resume = await resumes.get(body.resume_id)
    if resume is None:
        raise ResumeNotFoundError(f"Resume {body.resume_id} not found")
    result = await service.shorten(resume, body.bullet_ids)
    return ShortenResponse(
        generation_id=result.id,
        bullets=[
            ShortenProposal(
                bullet_id=b.bullet_id, original=b.original, proposal=BulletProposal.of(b.proposal)
            )
            for b in result.bullets
        ],
        unchanged=result.unchanged,
    )
