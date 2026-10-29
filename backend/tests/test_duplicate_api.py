"""POST /resumes/{id}/duplicate (T4.2): independent copies and version_created events."""

import asyncio
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.adapters.db.models import MetricEvent
from tests.test_resume_api import load_lalit_fixture

pytestmark = pytest.mark.integration


def create(client: TestClient, title: str = "ML Engineer") -> dict[str, Any]:
    resp = client.post(
        "/api/v1/resumes",
        json={"title": title, "role_label": title, "data": load_lalit_fixture()},
    )
    assert resp.status_code == 201
    return resp.json()  # type: ignore[no-any-return]


def duplicate(client: TestClient, resume_id: str, title: str = "Data Analyst") -> Any:
    return client.post(
        f"/api/v1/resumes/{resume_id}/duplicate", json={"title": title, "role_label": title}
    )


def events(engine: AsyncEngine, name: str) -> list[MetricEvent]:
    async def load() -> list[MetricEvent]:
        async with async_sessionmaker(engine)() as session:
            rows = await session.scalars(select(MetricEvent).where(MetricEvent.name == name))
            return list(rows)

    return asyncio.run(load())


def test_duplicate_copies_data_template_and_links_the_source(client: TestClient) -> None:
    source = create(client)
    client.patch(f"/api/v1/resumes/{source['id']}", json={"template_id": "jake_ats"})

    resp = duplicate(client, source["id"])

    assert resp.status_code == 201
    copy = resp.json()
    assert copy["id"] != source["id"]
    assert resp.headers["location"] == f"/api/v1/resumes/{copy['id']}"
    assert (copy["title"], copy["role_label"]) == ("Data Analyst", "Data Analyst")
    assert copy["data"] == source["data"]
    assert copy["template_id"] == source["template_id"]
    assert copy["duplicated_from"] == source["id"]
    assert copy["version"] == 1


def test_editing_one_version_leaves_the_other_unchanged(client: TestClient) -> None:
    source = create(client)
    copy = duplicate(client, source["id"]).json()
    edited = {**copy["data"], "summary": "Data analyst who loves SQL."}

    resp = client.put(f"/api/v1/resumes/{copy['id']}/data", json={"version": 1, "data": edited})

    assert resp.status_code == 200
    original = client.get(f"/api/v1/resumes/{source['id']}").json()
    assert original["data"] == source["data"]
    assert original["version"] == source["version"]
    assert client.get(f"/api/v1/resumes/{copy['id']}").json()["data"]["summary"] == (
        "Data analyst who loves SQL."
    )


def test_both_appear_in_the_list(client: TestClient) -> None:
    source = create(client)
    duplicate(client, source["id"])

    titles = {r["title"] for r in client.get("/api/v1/resumes").json()}

    assert titles == {"ML Engineer", "Data Analyst"}


def test_create_and_duplicate_record_version_created(
    client: TestClient, engine: AsyncEngine
) -> None:
    source = create(client)
    copy = duplicate(client, source["id"]).json()

    rows = {str(e.resume_id): e.props for e in events(engine, "version_created")}

    assert rows == {
        source["id"]: {"duplicated_from": None},
        copy["id"]: {"duplicated_from": source["id"]},
    }


def test_duplicating_a_missing_resume_is_404(client: TestClient) -> None:
    assert duplicate(client, str(uuid.uuid4())).status_code == 404


def test_duplicating_a_deleted_resume_is_404(client: TestClient) -> None:
    source = create(client)
    client.delete(f"/api/v1/resumes/{source['id']}")
    assert duplicate(client, source["id"]).status_code == 404


def test_title_is_required(client: TestClient) -> None:
    source = create(client)
    resp = client.post(f"/api/v1/resumes/{source['id']}/duplicate", json={"role_label": "x"})
    assert resp.status_code == 422
