"""Response rate of job applications (T5.8). Gate M5: higher than the week-1 baseline.

- A *response* is any reply after applying: the card moved to oa, interview, offer or
  rejected. A rejection is a reply; silence is not.
- A *positive* response reached oa, interview or offer.
- Applications are grouped by the ISO week (Monday, UTC) they were applied in. The first
  week with applications is the baseline.
- Recent applications have had little time to get a reply, so each week reports how many
  are still younger than `min_age_days`; compare weeks once they have matured.
"""

import statistics
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

RESPONSE_STAGES = frozenset({"oa", "interview", "offer", "rejected"})
POSITIVE_STAGES = frozenset({"oa", "interview", "offer"})


@dataclass(frozen=True)
class AppliedApplication:
    id: uuid.UUID
    applied_at: datetime
    resume_id: uuid.UUID | None


@dataclass(frozen=True)
class StageEvent:
    application_id: uuid.UUID
    to_stage: str
    created_at: datetime


@dataclass
class Cohort:
    week_start: date
    applied: int = 0
    responded: int = 0
    positive: int = 0
    too_recent: int = 0
    response_rate: float | None = None
    positive_rate: float | None = None
    median_days_to_response: float | None = None


@dataclass
class ResponseRates:
    weeks: list[Cohort] = field(default_factory=list)
    baseline: Cohort | None = None
    latest: Cohort | None = None
    overall_response_rate: float | None = None
    beats_baseline: bool | None = None


def week_start(moment: datetime) -> date:
    day = moment.date()
    return day - timedelta(days=day.weekday())


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def response_rates(
    applications: list[AppliedApplication],
    events: list[StageEvent],
    now: datetime,
    min_age_days: int = 14,
) -> ResponseRates:
    first_response: dict[uuid.UUID, datetime] = {}
    positive: set[uuid.UUID] = set()
    for e in sorted(events, key=lambda e: e.created_at):
        if e.to_stage in RESPONSE_STAGES:
            first_response.setdefault(e.application_id, e.created_at)
        if e.to_stage in POSITIVE_STAGES:
            positive.add(e.application_id)

    cohorts: dict[date, Cohort] = {}
    delays: dict[date, list[float]] = {}
    for app in applications:
        week = week_start(app.applied_at)
        c = cohorts.setdefault(week, Cohort(week))
        c.applied += 1
        responded_at = first_response.get(app.id)
        if responded_at is not None:
            c.responded += 1
            days = max(0.0, (responded_at - app.applied_at).total_seconds() / 86400)
            delays.setdefault(week, []).append(days)
        elif now - app.applied_at < timedelta(days=min_age_days):
            c.too_recent += 1
        c.positive += app.id in positive

    result = ResponseRates(weeks=[cohorts[w] for w in sorted(cohorts)])
    for c in result.weeks:
        c.response_rate = _rate(c.responded, c.applied)
        c.positive_rate = _rate(c.positive, c.applied)
        if delays.get(c.week_start):
            c.median_days_to_response = round(statistics.median(delays[c.week_start]), 1)
    if result.weeks:
        result.baseline = result.weeks[0]
        result.latest = result.weeks[-1]
        result.overall_response_rate = _rate(
            sum(c.responded for c in result.weeks), sum(c.applied for c in result.weeks)
        )
        if len(result.weeks) > 1:
            latest_rate = result.latest.response_rate or 0.0
            result.beats_baseline = latest_rate > (result.baseline.response_rate or 0.0)
    return result
