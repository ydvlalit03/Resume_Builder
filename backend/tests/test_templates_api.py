import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

# Every test here goes through `client`, which needs Postgres.
pytestmark = pytest.mark.integration

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def create_resume(client: TestClient, fixture: str = "lalit") -> str:
    resp = client.post(
        "/api/v1/resumes",
        json={"title": "ML Engineer", "role_label": "ML_Engineer", "data": load(fixture)},
    )
    assert resp.status_code == 201
    return str(resp.json()["id"])


def test_list_templates(client: TestClient) -> None:
    resp = client.get("/api/v1/templates")

    assert resp.status_code == 200
    templates = resp.json()
    jake = next(t for t in templates if t["id"] == "jake_ats")
    assert jake["ats"] == "safe"
    assert jake["max_bullet_chars"] == 100
    assert set(jake) == {
        "id",
        "name",
        "ats",
        "version",
        "max_bullet_chars",
        "thumbnail",
        "description",
    }


def test_get_tex_for_lalit(client: TestClient) -> None:
    resume_id = create_resume(client)

    resp = client.get(f"/api/v1/resumes/{resume_id}/tex")

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    tex = resp.text
    assert r"\documentclass" in tex
    assert "Lalit Yadav" in tex
    assert tex.rstrip().endswith(r"\end{document}")


def test_get_tex_for_nasty_is_escaped(client: TestClient) -> None:
    resume_id = create_resume(client, "nasty")

    resp = client.get(f"/api/v1/resumes/{resume_id}/tex")

    assert resp.status_code == 200
    assert r"Nasty \$\#\&\%\_\{\}\textasciitilde{}\textasciicircum{}\textbackslash{}" in resp.text


def test_get_tex_reflects_saved_data(client: TestClient) -> None:
    resume_id = create_resume(client)
    data = load("lalit")
    data["basics"]["name"] = "Renamed Person"
    put = client.put(f"/api/v1/resumes/{resume_id}/data", json={"version": 1, "data": data})
    assert put.status_code == 200

    tex = client.get(f"/api/v1/resumes/{resume_id}/tex").text

    assert "Renamed Person" in tex


def test_get_tex_404_for_missing_resume(client: TestClient) -> None:
    resp = client.get(f"/api/v1/resumes/{uuid.uuid4()}/tex")

    assert resp.status_code == 404
    assert resp.json()["type"] == "not_found"


def test_create_with_unknown_template_is_422(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/resumes",
        json={"title": "x", "role_label": "y", "template_id": "does_not_exist"},
    )

    assert resp.status_code == 422
    body = resp.json()
    assert body["type"] == "validation_error"
    assert body["errors"][0]["loc"] == ["body", "template_id"]
    assert body["errors"][0]["type"] == "unknown_template"


def test_patch_with_unknown_template_is_422(client: TestClient) -> None:
    resume_id = create_resume(client)

    resp = client.patch(f"/api/v1/resumes/{resume_id}", json={"template_id": "nope"})

    assert resp.status_code == 422
    # The stored resume is unchanged.
    assert client.get(f"/api/v1/resumes/{resume_id}").json()["template_id"] == "jake_ats"
