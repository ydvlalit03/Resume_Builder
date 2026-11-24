"""Product metrics (T3.7). Small and read-only: numbers to decide with, not a dashboard."""

import uuid
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import AIRepoDep, ApplicationRepoDep, MetricRepoDep, ResumeRepoDep
from app.domain.ai_metrics import (
    LIGHT_EDIT_MIN_SIMILARITY,
    FinalAction,
    GenerationRow,
    summarise,
)
from app.domain.application_metrics import (
    AppliedApplication,
    Cohort,
    StageEvent,
    response_rates,
)
from app.domain.version_metrics import Event, time_to_export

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


class VersionTimingOut(BaseModel):
    resume_id: uuid.UUID
    title: str | None
    created_at: datetime
    duplicated: bool
    minutes_to_export: float | None


class TimeToExportResponse(BaseModel):
    window_days: int
    target_minutes: float
    versions: list[VersionTimingOut]
    exported: int
    not_exported: int
    median_minutes: float | None
    p90_minutes: float | None
    under_target: int


@router.get("/time-to-export", response_model=TimeToExportResponse)
async def time_to_tailored_resume(
    metrics: MetricRepoDep,
    resumes: ResumeRepoDep,
    days: int = Query(default=30, ge=1, le=365),
    duplicates_only: bool = Query(
        default=True, description="Only versions made with Duplicate, i.e. tailored copies"
    ),
) -> TimeToExportResponse:
    """Minutes from creating a version to its first PDF export (gate M4: < 15 min)."""
    since = datetime.now(UTC) - timedelta(days=days)
    rows = await metrics.events_since(since, ["version_created", "pdf_exported"])
    events = [
        Event(e.name, e.resume_id, e.created_at, e.props) for e in rows if e.resume_id is not None
    ]
    result = time_to_export(events, duplicates_only=duplicates_only)
    titles = {r.id: r.title for r in await resumes.list(include_deleted=True)}
    return TimeToExportResponse(
        window_days=days,
        target_minutes=result.target_minutes,
        versions=[
            VersionTimingOut(title=titles.get(v.resume_id), **asdict(v)) for v in result.versions
        ],
        exported=result.exported,
        not_exported=result.not_exported,
        median_minutes=result.median_minutes,
        p90_minutes=result.p90_minutes,
        under_target=result.under_target,
    )


class CohortOut(BaseModel):
    week_start: date
    applied: int
    responded: int
    positive: int
    too_recent: int
    response_rate: float | None
    positive_rate: float | None
    median_days_to_response: float | None

    @classmethod
    def of(cls, c: Cohort) -> "CohortOut":
        return cls(**asdict(c))


class ResponseRateResponse(BaseModel):
    min_age_days: int
    weeks: list[CohortOut]
    baseline: CohortOut | None
    latest: CohortOut | None
    overall_response_rate: float | None
    beats_baseline: bool | None


@router.get("/applications", response_model=ResponseRateResponse)
async def application_response_rate(
    repo: ApplicationRepoDep,
    min_age_days: int = Query(
        default=14, ge=0, le=90, description="Applications younger than this count as too recent"
    ),
) -> ResponseRateResponse:
    """Weekly response rates of your applications (gate M5: latest week beats week 1).

    A response is any reply after applying (online test, interview, offer or rejection).
    Week 1 is the first week you logged applications in.
    """
    applications = [
        AppliedApplication(a.id, a.applied_at, a.resume_id)
        for a in await repo.submitted()
        if a.applied_at is not None
    ]
    events = [
        StageEvent(e.application_id, e.to_stage, e.created_at) for e in await repo.all_events()
    ]
    result = response_rates(applications, events, datetime.now(UTC), min_age_days)
    return ResponseRateResponse(
        min_age_days=min_age_days,
        weeks=[CohortOut.of(c) for c in result.weeks],
        baseline=CohortOut.of(result.baseline) if result.baseline else None,
        latest=CohortOut.of(result.latest) if result.latest else None,
        overall_response_rate=result.overall_response_rate,
        beats_baseline=result.beats_baseline,
    )
