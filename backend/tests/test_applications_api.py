"""Application tracker API (T5.7): cards, stage moves, history, baseline logging."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.test_resume_api import load_lalit_fixture

pytestmark = pytest.mark.integration


@pytest.fixture
def resume_id(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/resumes",
        json={"title": "ML Engineer", "role_label": "ML", "data": load_lalit_fixture()},
    )
    return str(resp.json()["id"])


def add(client: TestClient, **fields: Any) -> Any:
    body = {"company": "Acme AI", "title": "ML Intern", **fields}
    return client.post("/api/v1/applications", json=body)


def history(client: TestClient, app_id: str) -> list[tuple[str | None, str]]:
    detail = client.get(f"/api/v1/applications/{app_id}").json()
    return [(h["from_stage"], h["to_stage"]) for h in detail["history"]]


def test_create_defaults_to_applied_now_and_links_the_resume(
    client: TestClient, resume_id: str
) -> None:
    resp = add(client, resume_id=resume_id, url="https://jobs.acme.ai/ml-intern", source="LinkedIn")

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert resp.headers["location"] == f"/api/v1/applications/{body['id']}"
    assert body["stage"] == "applied"
    assert body["applied_at"] is not None
    assert body["resume_title"] == "ML Engineer"
    assert body["url"] == "https://jobs.acme.ai/ml-intern"
    assert history(client, body["id"]) == [(None, "applied")]


def test_saved_cards_have_no_applied_date_until_they_are_applied(client: TestClient) -> None:
    app_id = add(client, stage="saved").json()["id"]
    assert client.get(f"/api/v1/applications/{app_id}").json()["applied_at"] is None

    moved = client.patch(f"/api/v1/applications/{app_id}", json={"stage": "applied"}).json()

    assert moved["applied_at"] is not None
    assert history(client, app_id) == [(None, "saved"), ("saved", "applied")]


def test_past_applications_keep_their_date_for_the_baseline(client: TestClient) -> None:
    body = add(client, stage="interview", applied_at="2026-11-10T09:00:00+05:30").json()
    assert body["applied_at"].startswith("2026-11-10T03:30:00")
    assert body["stage"] == "interview"


def test_every_stage_move_is_recorded_including_backwards(client: TestClient) -> None:
    app_id = add(client).json()["id"]
    for stage in ("oa", "interview", "oa", "rejected"):
        assert (
            client.patch(f"/api/v1/applications/{app_id}", json={"stage": stage}).status_code == 200
        )

    assert history(client, app_id) == [
        (None, "applied"),
        ("applied", "oa"),
        ("oa", "interview"),
        ("interview", "oa"),
        ("oa", "rejected"),
    ]


def test_patching_other_fields_does_not_add_history(client: TestClient) -> None:
    app_id = add(client).json()["id"]

    resp = client.patch(
        f"/api/v1/applications/{app_id}", json={"notes": "Referred by Priya", "stage": "applied"}
    )

    assert resp.json()["notes"] == "Referred by Priya"
    assert history(client, app_id) == [(None, "applied")]


def test_moving_does_not_overwrite_an_existing_applied_date(client: TestClient) -> None:
    app_id = add(client, applied_at="2026-11-01T10:00:00Z").json()["id"]
    moved = client.patch(f"/api/v1/applications/{app_id}", json={"stage": "oa"}).json()
    assert moved["applied_at"].startswith("2026-11-01T10:00:00")


def test_list_filters_and_ordering(client: TestClient, resume_id: str) -> None:
    a = add(client, company="A", resume_id=resume_id).json()["id"]
    add(client, company="B", stage="saved")
    client.patch(f"/api/v1/applications/{a}", json={"stage": "interview"})

    everything = client.get("/api/v1/applications").json()
    assert [x["company"] for x in everything] == ["A", "B"]  # last changed first
    assert [x["company"] for x in client.get("/api/v1/applications?stage=saved").json()] == ["B"]
    by_resume = client.get(f"/api/v1/applications?resume_id={resume_id}").json()
    assert [x["company"] for x in by_resume] == ["A"]


def test_delete_hides_the_card(client: TestClient) -> None:
    app_id = add(client).json()["id"]

    assert client.delete(f"/api/v1/applications/{app_id}").status_code == 204

    assert client.get(f"/api/v1/applications/{app_id}").status_code == 404
    assert client.get("/api/v1/applications").json() == []
    assert client.patch(f"/api/v1/applications/{app_id}", json={"stage": "oa"}).status_code == 404


def test_resume_title_survives_deleting_that_version(client: TestClient, resume_id: str) -> None:
    app_id = add(client, resume_id=resume_id).json()["id"]
    client.delete(f"/api/v1/resumes/{resume_id}")
    assert client.get(f"/api/v1/applications/{app_id}").json()["resume_title"] == "ML Engineer"


@pytest.mark.parametrize(
    ("fields", "loc"),
    [
        ({"company": ""}, "company"),
        ({"stage": "ghosted"}, "stage"),
        ({"url": "not a url"}, "url"),
        ({"resume_id": str(uuid.uuid4())}, "resume_id"),
    ],
)
def test_invalid_input_is_422(client: TestClient, fields: dict[str, Any], loc: str) -> None:
    resp = add(client, **fields)
    assert resp.status_code == 422
    assert resp.json()["errors"][0]["loc"][1] == loc


def test_company_cannot_be_cleared(client: TestClient) -> None:
    app_id = add(client).json()["id"]
    resp = client.patch(f"/api/v1/applications/{app_id}", json={"company": None})
    assert resp.status_code == 422


def test_unknown_application_is_404(client: TestClient) -> None:
    resp = client.get(f"/api/v1/applications/{uuid.uuid4()}")
    assert resp.status_code == 404
    assert resp.json()["type"] == "application_not_found"
