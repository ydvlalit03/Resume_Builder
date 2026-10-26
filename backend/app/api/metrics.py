"""Product metrics (T3.7). Small and read-only: numbers to decide with, not a dashboard."""

from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import AIRepoDep
from app.domain.ai_metrics import (
    LIGHT_EDIT_MIN_SIMILARITY,
    FinalAction,
    GenerationRow,
    summarise,
)

router = APIRouter(prefix="/metrics", tags=["metrics"])


class AIMetricsResponse(BaseModel):
    window_days: int
    since: datetime
    light_edit_min_similarity: float
    generations: dict[str, int]
    llm_calls: int
    tokens_in: int
    tokens_out: int
    avg_latency_ms: int | None
    bullets_generated: int
    accepted_as_is: int
    accepted_light_edit: int
    accepted_heavy_edit: int
    regenerated: int
    discarded: int
    pending: int
    acceptance_rate: float | None
    generations_with_violations: int
    number_violations: int
    tech_violations: int
    reprompted: int


@router.get("/ai", response_model=AIMetricsResponse)
async def ai_metrics(
    repo: AIRepoDep, days: int = Query(default=30, ge=1, le=365)
) -> AIMetricsResponse:
    """Acceptance rate of AI bullets (gate M3: >= 0.7) and how often the fact check fired.

    `acceptance_rate` = bullets kept as generated or after a light edit, divided by bullets
    the user acted on. A bullet's outcome is its latest event; `pending` ones are excluded.
    """
    since = datetime.now(UTC) - timedelta(days=days)
    generations = [
        GenerationRow(
            kind=g.kind,
            bullet_count=len(g.output.get("bullets", [])),
            attempts=g.attempts,
            latency_ms=g.latency_ms,
            tokens_in=g.tokens_in,
            tokens_out=g.tokens_out,
            factcheck=g.factcheck,
        )
        for g in await repo.generations_since(since)
    ]
    finals = [FinalAction(e.action, e.similarity) for e in await repo.final_actions_since(since)]
    return AIMetricsResponse(
        window_days=days,
        since=since,
        light_edit_min_similarity=LIGHT_EDIT_MIN_SIMILARITY,
        **asdict(summarise(generations, finals)),
    )
