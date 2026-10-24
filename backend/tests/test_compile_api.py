import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.adapters.compiler_client import (
    CompilerUnavailableError,
    CompileTimeoutError,
    TexCompileError,
)
from tests.fakes import FakeCompiler

# Every test here goes through `client`, which needs Postgres.
pytestmark = pytest.mark.integration

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def create_resume(client: TestClient, **data_changes: Any) -> str:
    data = json.loads((FIXTURES_DIR / "lalit.json").read_text(encoding="utf-8"))
    data.update(data_changes)
    resp = client.post(
        "/api/v1/resumes", json={"title": "ML", "role_label": "ML_Engineer", "data": data}
    )
    assert resp.status_code == 201
    return str(resp.json()["id"])


def test_compile_then_cache_hit(client: TestClient, fake_compiler: FakeCompiler) -> None:
    resume_id = create_resume(client)

    first = client.post(f"/api/v1/resumes/{resume_id}/compile")
    second = client.post(f"/api/v1/resumes/{resume_id}/compile")

    assert first.status_code == 200
    body = first.json()
    assert set(body) == {"pdf_id", "page_count", "cached", "compile_ms", "overflow"}
    assert len(body["pdf_id"]) == 64
    assert body["page_count"] == 1
    assert body["cached"] is False
    assert body["overflow"] is None
    assert second.json()["cached"] is True
    assert second.json()["pdf_id"] == body["pdf_id"]
    assert len(fake_compiler.compiled) == 1


def test_saving_new_data_changes_the_pdf(client: TestClient) -> None:
    resume_id = create_resume(client)
    first = client.post(f"/api/v1/resumes/{resume_id}/compile").json()

    data = client.get(f"/api/v1/resumes/{resume_id}").json()["data"]
    data["interests"] = ["Robotics"]
    client.put(f"/api/v1/resumes/{resume_id}/data", json={"version": 1, "data": data})
    second = client.post(f"/api/v1/resumes/{resume_id}/compile").json()

    assert second["pdf_id"] != first["pdf_id"]
    assert second["cached"] is False


def test_overflow_lists_longest_bullets(client: TestClient, fake_compiler: FakeCompiler) -> None:
    fake_compiler.pages = 2
    resume_id = create_resume(client)

    body = client.post(f"/api/v1/resumes/{resume_id}/compile").json()

    assert body["page_count"] == 2
    longest = body["overflow"]["longest_bullets"]
    assert len(longest) == 3
    assert set(longest[0]) == {"id", "text", "length"}
    assert longest[0]["length"] >= longest[1]["length"] >= longest[2]["length"]


def test_compile_missing_resume_is_404(client: TestClient) -> None:
    resp = client.post(f"/api/v1/resumes/{uuid.uuid4()}/compile")

    assert resp.status_code == 404
    assert resp.json()["type"] == "not_found"


def test_tex_error_is_422_with_log(client: TestClient, fake_compiler: FakeCompiler) -> None:
    fake_compiler.error = TexCompileError("! Undefined control sequence.")
    resume_id = create_resume(client)

    resp = client.post(f"/api/v1/resumes/{resume_id}/compile")

    assert resp.status_code == 422
    body = resp.json()
    assert body["type"] == "compile_failed"
    assert body["log"] == "! Undefined control sequence."


def test_timeout_is_504(client: TestClient, fake_compiler: FakeCompiler) -> None:
    fake_compiler.error = CompileTimeoutError("too slow")
    resume_id = create_resume(client)

    resp = client.post(f"/api/v1/resumes/{resume_id}/compile")

    assert resp.status_code == 504
    assert resp.json()["type"] == "compile_timeout"


def test_compiler_down_is_503_with_retry_after(
    client: TestClient, fake_compiler: FakeCompiler
) -> None:
    fake_compiler.error = CompilerUnavailableError("refused")
    resume_id = create_resume(client)

    resp = client.post(f"/api/v1/resumes/{resume_id}/compile")

    assert resp.status_code == 503
    assert resp.json()["type"] == "compiler_unavailable"
    assert resp.headers["Retry-After"] == "2"


def test_get_pdf_with_immutable_caching(client: TestClient) -> None:
    resume_id = create_resume(client)
    pdf_id = client.post(f"/api/v1/resumes/{resume_id}/compile").json()["pdf_id"]

    resp = client.get(f"/api/v1/pdfs/{pdf_id}")

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF")
    assert resp.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert resp.headers["etag"] == f'"{pdf_id}"'
    assert resp.headers["x-page-count"] == "1"


def test_get_pdf_conditional_request_is_304(client: TestClient) -> None:
    resume_id = create_resume(client)
    pdf_id = client.post(f"/api/v1/resumes/{resume_id}/compile").json()["pdf_id"]

    resp = client.get(f"/api/v1/pdfs/{pdf_id}", headers={"If-None-Match": f'"{pdf_id}"'})

    assert resp.status_code == 304
    assert resp.content == b""


def test_get_unknown_pdf_is_404(client: TestClient) -> None:
    resp = client.get(f"/api/v1/pdfs/{'0' * 64}")

    assert resp.status_code == 404
    assert resp.json()["type"] == "not_found"


def test_get_pdf_rejects_malformed_ids(client: TestClient) -> None:
    for bad in ("not-a-hash", "..%2F..%2Fetc%2Fpasswd", "A" * 64):
        resp = client.get(f"/api/v1/pdfs/{bad}")
        assert resp.status_code == 404, bad
