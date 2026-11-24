"""Response rate by weekly cohort (T5.8)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.domain.application_metrics import (
    AppliedApplication,
    StageEvent,
    response_rates,
    week_start,
)

# Monday 2026-11-02 and Monday 2026-11-09.
W1 = datetime(2026, 11, 3, 10, tzinfo=UTC)
W2 = datetime(2026, 11, 10, 10, tzinfo=UTC)
NOW = datetime(2026, 11, 30, tzinfo=UTC)


def app(applied: datetime) -> AppliedApplication:
    return AppliedApplication(uuid.uuid4(), applied, None)


def ev(a: AppliedApplication, stage: str, days_after: float) -> StageEvent:
    return StageEvent(a.id, stage, a.applied_at + timedelta(days=days_after))


def test_week_start_is_monday() -> None:
    assert week_start(datetime(2026, 11, 8, 23, tzinfo=UTC)) == date(2026, 11, 2)
    assert week_start(datetime(2026, 11, 9, 0, tzinfo=UTC)) == date(2026, 11, 9)


def test_rejection_is_a_response_but_not_positive() -> None:
    a, b, c, d = app(W1), app(W1), app(W1), app(W1)
    events = [
        ev(a, "applied", 0),
        ev(a, "oa", 3),
        ev(a, "rejected", 9),
        ev(b, "applied", 0),
        ev(b, "rejected", 5),
        ev(c, "applied", 0),  # silence
        ev(d, "applied", 0),
        ev(d, "interview", 7),
    ]
    week = response_rates([a, b, c, d], events, NOW).weeks[0]
    assert (week.applied, week.responded, week.positive) == (4, 3, 2)
    assert (week.response_rate, week.positive_rate) == (0.75, 0.5)
    assert week.median_days_to_response == 5.0  # first replies: 3, 5, 7 days


def test_baseline_is_the_first_week_and_latest_is_compared() -> None:
    w1 = [app(W1) for _ in range(4)]
    w2 = [app(W2) for _ in range(2)]
    events = [ev(w1[0], "rejected", 4), ev(w2[0], "oa", 2)]
    result = response_rates([*w1, *w2], events, NOW)
    assert [w.week_start for w in result.weeks] == [date(2026, 11, 2), date(2026, 11, 9)]
    assert result.baseline is not None and result.baseline.response_rate == 0.25
    assert result.latest is not None and result.latest.response_rate == 0.5
    assert result.beats_baseline is True
    assert result.overall_response_rate == round(2 / 6, 3)


def test_one_week_cannot_beat_itself() -> None:
    a = app(W1)
    assert response_rates([a], [ev(a, "oa", 1)], NOW).beats_baseline is None


def test_unanswered_recent_applications_are_marked_too_recent() -> None:
    old, fresh, answered = (
        app(NOW - timedelta(days=20)),
        app(NOW - timedelta(days=3)),
        app(NOW - timedelta(days=2)),
    )
    events = [ev(answered, "interview", 1)]
    weeks = response_rates([old, fresh, answered], events, NOW, min_age_days=14).weeks
    assert sum(w.too_recent for w in weeks) == 1  # only `fresh`


def test_no_applications() -> None:
    result = response_rates([], [], NOW)
    assert result.weeks == [] and result.baseline is None and result.beats_baseline is None


@pytest.mark.integration
def test_endpoint_uses_real_history(client: TestClient) -> None:
    def add(applied_at: str, **extra: Any) -> str:
        body = {"company": "C", "title": "T", "applied_at": applied_at, **extra}
        return str(client.post("/api/v1/applications", json=body).json()["id"])

    a = add("2026-11-03T10:00:00Z")
    add("2026-11-04T10:00:00Z")
    add("2026-11-05T10:00:00Z", stage="saved")  # not sent yet: not counted
    client.patch(f"/api/v1/applications/{a}", json={"stage": "oa"})

    body = client.get("/api/v1/metrics/applications").json()

    assert body["baseline"]["week_start"] == "2026-11-02"
    assert body["baseline"]["applied"] == 2
    assert body["baseline"]["responded"] == 1
    assert body["baseline"]["positive"] == 1
    assert body["beats_baseline"] is None
