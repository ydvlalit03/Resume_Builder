"""Time to a tailored resume (T4.7): version_created -> first pdf_exported."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.domain.version_metrics import Event, time_to_export
from tests.test_resume_api import load_lalit_fixture

T0 = datetime(2026, 10, 1, 10, 0, tzinfo=UTC)


def created(rid: uuid.UUID, minute: float, source: uuid.UUID | None = None) -> Event:
    return Event(
        "version_created",
        rid,
        T0 + timedelta(minutes=minute),
        {"duplicated_from": str(source) if source else None},
    )


def exported(rid: uuid.UUID, minute: float) -> Event:
    return Event("pdf_exported", rid, T0 + timedelta(minutes=minute), {})


def test_minutes_to_first_export_per_version() -> None:
    base, a, b, c = (uuid.uuid4() for _ in range(4))
    result = time_to_export(
        [
            created(base, 0),
            exported(base, 50),
            created(a, 60, base),
            exported(a, 72),
            exported(a, 90),  # later exports do not count
            created(b, 100, base),
            exported(b, 125),
            created(c, 130, base),  # never exported
        ],
        duplicates_only=True,
    )
    by_id = {v.resume_id: v.minutes_to_export for v in result.versions}
    assert by_id == {a: 12.0, b: 25.0, c: None}
    assert (result.exported, result.not_exported, result.under_target) == (2, 1, 1)
    assert result.median_minutes == 18.5
    assert result.p90_minutes == 25.0


def test_all_versions_includes_from_scratch_ones() -> None:
    base = uuid.uuid4()
    result = time_to_export([created(base, 0), exported(base, 50)])
    assert [v.minutes_to_export for v in result.versions] == [50.0]
    assert result.versions[0].duplicated is False


def test_export_without_creation_event_is_ignored() -> None:
    result = time_to_export([exported(uuid.uuid4(), 5)])
    assert result.versions == []
    assert result.median_minutes is None


@pytest.mark.integration
def test_endpoint_measures_a_duplicate_until_its_export(client: TestClient) -> None:
    source = client.post(
        "/api/v1/resumes",
        json={"title": "ML Engineer", "role_label": "ML", "data": load_lalit_fixture()},
    ).json()
    copy = client.post(
        f"/api/v1/resumes/{source['id']}/duplicate",
        json={"title": "Data Analyst", "role_label": "Data Analyst"},
    ).json()
    assert client.get(f"/api/v1/resumes/{copy['id']}/export").status_code == 200

    body: dict[str, Any] = client.get("/api/v1/metrics/time-to-export").json()

    assert body["target_minutes"] == 15.0
    assert [v["title"] for v in body["versions"]] == ["Data Analyst"]  # duplicates only
    assert body["versions"][0]["minutes_to_export"] < 1
    assert (body["exported"], body["under_target"]) == (1, 1)

    everything = client.get("/api/v1/metrics/time-to-export?duplicates_only=false").json()
    assert {v["title"] for v in everything["versions"]} == {"ML Engineer", "Data Analyst"}
