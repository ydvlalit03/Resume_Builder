import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

# Every test here goes through `client`, which needs Postgres.
pytestmark = pytest.mark.integration

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load_lalit_fixture() -> dict[str, Any]:
    fixture_path = FIXTURES_DIR / "lalit.json"
    return json.loads(fixture_path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_create_resume_with_data_and_location_header(client: TestClient) -> None:
    lalit_data = load_lalit_fixture()
    payload = {
        "title": "ML Engineer Resume",
        "role_label": "ML_Engineer",
        "template_id": "jake_ats",
        "data": lalit_data,
    }

    resp = client.post("/api/v1/resumes", json=payload)

    assert resp.status_code == 201
    data = resp.json()
    assert "id" in data
    assert data["title"] == "ML Engineer Resume"
    assert data["role_label"] == "ML_Engineer"
    assert data["template_id"] == "jake_ats"
    assert data["version"] == 1
    assert data["data"]["basics"]["name"] == "Lalit Yadav"

    # Location header verification
    expected_location = f"/api/v1/resumes/{data['id']}"
    assert resp.headers.get("Location") == expected_location


def test_create_resume_default_empty_data(client: TestClient) -> None:
    payload = {
        "title": "Blank Resume",
        "role_label": "General",
    }
    resp = client.post("/api/v1/resumes", json=payload)
    assert resp.status_code == 201
    data = resp.json()
    assert data["data"]["basics"]["name"] == "Your Name"


def test_create_resume_422_on_missing_fields(client: TestClient) -> None:
    # Missing role_label
    resp = client.post("/api/v1/resumes", json={"title": "Missing Role"})

    assert resp.status_code == 422
    body = resp.json()
    assert body["type"] == "validation_error"
    assert body["status"] == 422
    assert len(body["errors"]) > 0


def test_list_resumes(client: TestClient) -> None:
    lalit_data = load_lalit_fixture()

    client.post(
        "/api/v1/resumes",
        json={"title": "Resume 1", "role_label": "Role 1", "data": lalit_data},
    )
    client.post(
        "/api/v1/resumes",
        json={"title": "Resume 2", "role_label": "Role 2", "data": lalit_data},
    )

    resp = client.get("/api/v1/resumes")
    assert resp.status_code == 200
    resumes = resp.json()
    assert len(resumes) >= 2
    # Ensure 'data' is not included in list endpoint to keep response lightweight
    assert "data" not in resumes[0]
    assert "id" in resumes[0]
    assert "title" in resumes[0]


def test_get_resume_by_id(client: TestClient) -> None:
    lalit_data = load_lalit_fixture()
    create_resp = client.post(
        "/api/v1/resumes",
        json={"title": "Target Resume", "role_label": "ML", "data": lalit_data},
    )
    resume_id = create_resp.json()["id"]

    resp = client.get(f"/api/v1/resumes/{resume_id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == resume_id
    assert resp.json()["data"]["basics"]["name"] == "Lalit Yadav"


def test_get_resume_404_not_found(client: TestClient) -> None:
    non_existent_id = uuid.uuid4()
    resp = client.get(f"/api/v1/resumes/{non_existent_id}")

    assert resp.status_code == 404
    body = resp.json()
    assert body["type"] == "not_found"
    assert body["status"] == 404
    assert str(non_existent_id) in body["detail"]


def test_update_resume_data_optimistic_locking(client: TestClient) -> None:
    lalit_data = load_lalit_fixture()
    create_resp = client.post(
        "/api/v1/resumes",
        json={"title": "Editable", "role_label": "ML", "data": lalit_data},
    )
    resume_id = create_resp.json()["id"]
    current_version = create_resp.json()["version"]
    assert current_version == 1

    # Modify data
    updated_data = dict(lalit_data)
    updated_data["basics"] = dict(lalit_data["basics"])
    updated_data["basics"]["name"] = "Lalit Updated"

    update_resp = client.put(
        f"/api/v1/resumes/{resume_id}/data",
        json={"version": 1, "data": updated_data},
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["version"] == 2
    assert update_resp.json()["data"]["basics"]["name"] == "Lalit Updated"


def test_update_resume_data_stale_version_returns_409(client: TestClient) -> None:
    lalit_data = load_lalit_fixture()
    create_resp = client.post(
        "/api/v1/resumes",
        json={"title": "Concurrent", "role_label": "ML", "data": lalit_data},
    )
    resume_id = create_resp.json()["id"]

    # First update: bumps version to 2
    updated_data = dict(lalit_data)
    client.put(
        f"/api/v1/resumes/{resume_id}/data",
        json={"version": 1, "data": updated_data},
    )

    # Second update sending stale version 1 -> Must return 409 Conflict
    conflict_resp = client.put(
        f"/api/v1/resumes/{resume_id}/data",
        json={"version": 1, "data": updated_data},
    )
    assert conflict_resp.status_code == 409
    body = conflict_resp.json()
    assert body["type"] == "version_conflict"
    assert body["status"] == 409
    assert "version conflict" in body["detail"]


def test_update_resume_data_invalid_schema_returns_422(client: TestClient) -> None:
    lalit_data = load_lalit_fixture()
    create_resp = client.post(
        "/api/v1/resumes",
        json={"title": "Invalid Test", "role_label": "ML", "data": lalit_data},
    )
    resume_id = create_resp.json()["id"]

    # CGPA 11.0 on scale 10.0 is invalid
    bad_data = dict(lalit_data)
    bad_data["education"] = [dict(bad_data["education"][0])]
    bad_data["education"][0]["grade"] = {"type": "cgpa", "value": 11.0, "scale": 10.0}

    resp = client.put(
        f"/api/v1/resumes/{resume_id}/data",
        json={"version": 1, "data": bad_data},
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["type"] == "validation_error"
    assert body["status"] == 422


def test_patch_resume_metadata(client: TestClient) -> None:
    lalit_data = load_lalit_fixture()
    create_resp = client.post(
        "/api/v1/resumes",
        json={"title": "Original Title", "role_label": "Original_Role", "data": lalit_data},
    )
    resume_id = create_resp.json()["id"]

    resp = client.patch(
        f"/api/v1/resumes/{resume_id}",
        json={"title": "Patched Title", "role_label": "New_Role"},
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Patched Title"
    assert resp.json()["role_label"] == "New_Role"
    assert resp.json()["template_id"] == "jake_ats"


def test_delete_resume_soft_delete(client: TestClient) -> None:
    lalit_data = load_lalit_fixture()
    create_resp = client.post(
        "/api/v1/resumes",
        json={"title": "To Delete", "role_label": "Role", "data": lalit_data},
    )
    resume_id = create_resp.json()["id"]

    # Delete returns 204 No Content
    del_resp = client.delete(f"/api/v1/resumes/{resume_id}")
    assert del_resp.status_code == 204

    # Subsequent GET returns 404
    get_resp = client.get(f"/api/v1/resumes/{resume_id}")
    assert get_resp.status_code == 404

    # Subsequent DELETE returns 404
    second_del = client.delete(f"/api/v1/resumes/{resume_id}")
    assert second_del.status_code == 404


def test_openapi_schema_contains_resumes(client: TestClient) -> None:
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    schema = resp.json()
    assert "/api/v1/resumes" in schema["paths"]
    assert "/api/v1/resumes/{resume_id}" in schema["paths"]
    assert "/api/v1/resumes/{resume_id}/data" in schema["paths"]


def test_patch_missing_resume_is_404(client: TestClient) -> None:
    resp = client.patch(f"/api/v1/resumes/{uuid.uuid4()}", json={"title": "x"})

    assert resp.status_code == 404
    assert resp.json()["type"] == "not_found"


def test_put_data_missing_resume_is_404(client: TestClient) -> None:
    resp = client.put(
        f"/api/v1/resumes/{uuid.uuid4()}/data",
        json={"version": 1, "data": load_lalit_fixture()},
    )

    assert resp.status_code == 404
    assert resp.json()["type"] == "not_found"


def test_delete_twice_is_404(client: TestClient) -> None:
    resume_id = client.post("/api/v1/resumes", json={"title": "x", "role_label": "y"}).json()["id"]

    assert client.delete(f"/api/v1/resumes/{resume_id}").status_code == 204
    second = client.delete(f"/api/v1/resumes/{resume_id}")

    assert second.status_code == 404
    assert second.json()["type"] == "not_found"


def test_openapi_documents_error_responses(client: TestClient) -> None:
    # The frontend generates its types from this spec (T2.1), so errors must be declared.
    paths = client.get("/openapi.json").json()["paths"]

    assert "404" in paths["/api/v1/resumes/{resume_id}"]["get"]["responses"]
    assert "404" in paths["/api/v1/resumes/{resume_id}"]["patch"]["responses"]
    assert "404" in paths["/api/v1/resumes/{resume_id}"]["delete"]["responses"]
    put = paths["/api/v1/resumes/{resume_id}/data"]["put"]["responses"]
    assert {"404", "409", "422"} <= set(put)
    compile_ = paths["/api/v1/resumes/{resume_id}/compile"]["post"]["responses"]
    assert {"404", "422", "503", "504"} <= set(compile_)
