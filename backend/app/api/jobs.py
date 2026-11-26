"""GET /jobs, GET /jobs/{id}, POST /jobs/refresh (T5.6, HLD §10).

Jobs come from the scheduled fetch (services/job_fetch_service.py), which searches the
Greenhouse and Lever boards in app/data/job_boards.yaml and, with a key, Adzuna. Ranked
as in the HLD: YC companies first, then roles that say intern or entry level, newest.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.adapters.db.repo import JobFilters
from app.api.deps import JobFetchServiceDep, JobRepoDep
from app.api.errors import ErrorResponse

router = APIRouter(prefix="/jobs", tags=["jobs"])

LevelParam = Literal["intern", "entry", "unspecified", "senior"]


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    company: str
    title: str
    url: str
    location: str
    work_mode: Literal["remote", "hybrid", "onsite", "unknown"]
    level: LevelParam
    yc: bool
    team: str | None
    employment: str | None
    posted_at: datetime | None
    first_seen_at: datetime
    closed_at: datetime | None
    description_is_snippet: bool = Field(
        description="Only a ~500-character snippet: open `url` for the full description"
    )


class JobDetail(JobSummary):
    description: str = Field(description="Plain text, ready for /match and /tailor")


class FetchRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trigger: Literal["schedule", "manual"]
    started_at: datetime
    finished_at: datetime | None
    sources: list[str]
    found: int
    new: int
    closed: int
    failures: list[str]


class JobList(BaseModel):
    total: int
    items: list[JobSummary]
    last_run: FetchRunOut | None = Field(description="The latest fetch, to show freshness")


@router.get("", response_model=JobList)
async def list_jobs(
    repo: JobRepoDep,
    level: Annotated[
        list[LevelParam] | None,
        Query(description="Default: intern, entry and unspecified (no senior roles)"),
    ] = None,
    remote: Annotated[bool, Query(description="Remote only")] = False,
    yc: Annotated[bool, Query(description="YC companies only")] = False,
    q: Annotated[str | None, Query(max_length=100, description="In title or company")] = None,
    location: Annotated[
        str | None, Query(max_length=100, description="In the location; remote jobs always match")
    ] = None,
    include_closed: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobList:
    """Open jobs, best first: YC companies, then intern or entry roles, then newest."""
    filters = JobFilters(
        levels=tuple(level) if level else JobFilters.levels,
        remote_only=remote,
        yc_only=yc,
        q=q.strip() or None if q else None,
        location=location.strip() or None if location else None,
        include_closed=include_closed,
    )
    rows, total = await repo.list(filters, limit, offset)
    latest = await repo.latest_run()
    return JobList(
        total=total,
        items=[JobSummary.model_validate(r) for r in rows],
        last_run=FetchRunOut.model_validate(latest) if latest else None,
    )


REFRESH_ERRORS: dict[int | str, dict[str, Any]] = {
    409: {"model": ErrorResponse, "description": "A fetch is already running"}
}


@router.post("/refresh", response_model=FetchRunOut, responses=REFRESH_ERRORS)
async def refresh_jobs(service: JobFetchServiceDep) -> FetchRunOut:
    """Fetch now instead of waiting for the schedule (takes ~15-30 s). Each run uses
    Adzuna calls from the free plan, when Adzuna is configured."""
    return FetchRunOut.model_validate(await service.run("manual"))


@router.get("/{job_id}", response_model=JobDetail, responses={404: {"model": ErrorResponse}})
async def get_job(job_id: uuid.UUID, repo: JobRepoDep) -> JobDetail:
    return JobDetail.model_validate(await repo.get(job_id))
