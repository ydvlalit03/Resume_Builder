"""End-to-end compile against the real sandboxed compiler (T1.8 acceptance).

Needs the compiler reachable at COMPILER_URL (default http://127.0.0.1:8080):
    docker compose --profile dev up -d compiler-proxy
Skipped when it is not running, so the normal test run does not need Docker.
"""

import io
import json
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.config import Settings, get_settings
from app.main import create_app

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def compiler_reachable(url: str) -> bool:
    try:
        return httpx2.get(f"{url}/health", timeout=2.0).status_code == 200
    except httpx2.HTTPError:
        return False


pytestmark = [
    pytest.mark.integration,
    pytest.mark.compiler,
    pytest.mark.skipif(
        not compiler_reachable(get_settings().compiler_url),
        reason="compiler not running (docker compose --profile dev up -d compiler-proxy)",
    ),
]


@pytest.fixture
def real_client(tmp_path: Path, setup_tables: None) -> Iterator[TestClient]:
    # No dependency overrides: the real HTTP compiler client and an empty cache folder.
    app = create_app(Settings(env="test", pdf_cache_dir=tmp_path / "pdf-cache"))
    with TestClient(app) as c:
        yield c


def test_real_compile_first_under_3s_then_cache_hit_under_50ms(real_client: TestClient) -> None:
    data = json.loads((FIXTURES_DIR / "lalit.json").read_text(encoding="utf-8"))
    resume_id = real_client.post(
        "/api/v1/resumes", json={"title": "ML", "role_label": "ML_Engineer", "data": data}
    ).json()["id"]

    first = real_client.post(f"/api/v1/resumes/{resume_id}/compile").json()
    second = real_client.post(f"/api/v1/resumes/{resume_id}/compile").json()

    assert first["cached"] is False
    assert first["compile_ms"] < 3000, first
    assert second["cached"] is True
    assert second["compile_ms"] < 50, second
    assert first["page_count"] == 1

    pdf = real_client.get(f"/api/v1/pdfs/{first['pdf_id']}")
    assert pdf.status_code == 200
    reader = PdfReader(io.BytesIO(pdf.content))
    assert len(reader.pages) == 1
    assert "Lalit Yadav" in reader.pages[0].extract_text()


def test_health_reports_compiler_ok(real_client: TestClient) -> None:
    body = real_client.get("/api/v1/health").json()

    assert body["compiler"] == "ok"


@pytest.mark.parametrize("fixture", ["lalit", "nasty"])
@pytest.mark.parametrize("template_id", ["jake_ats", "modern_ats", "campus_classic"])
def test_every_template_compiles_each_fixture_to_one_page(
    real_client: TestClient, template_id: str, fixture: str
) -> None:
    data = json.loads((FIXTURES_DIR / f"{fixture}.json").read_text(encoding="utf-8"))
    resume_id = real_client.post(
        "/api/v1/resumes",
        json={"title": "T", "role_label": "T", "template_id": template_id, "data": data},
    ).json()["id"]

    resp = real_client.post(f"/api/v1/resumes/{resume_id}/compile")

    assert resp.status_code == 200, resp.text
    assert resp.json()["page_count"] == 1
