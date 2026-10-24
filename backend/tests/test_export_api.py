import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.compiler_client import TexCompileError
from app.adapters.db.models import MetricEvent
from tests.fakes import FakeCompiler

FIXTURES_DIR = Path(__file__).parent / "fixtures"

pytestmark = pytest.mark.integration


def create_resume(client: TestClient, role_label: str = "ML Engineer", **changes: Any) -> str:
    data = json.loads((FIXTURES_DIR / "lalit.json").read_text(encoding="utf-8"))
    data["basics"].update(changes)
    resp = client.post(
        "/api/v1/resumes", json={"title": "ML", "role_label": role_label, "data": data}
    )
    assert resp.status_code == 201
    return str(resp.json()["id"])


async def exported_events(session: AsyncSession, resume_id: str) -> list[MetricEvent]:
    result = await session.execute(
        select(MetricEvent).where(
            MetricEvent.resume_id == uuid.UUID(resume_id), MetricEvent.name == "pdf_exported"
        )
    )
    return list(result.scalars().all())


async def test_export_downloads_named_pdf(client: TestClient, db_session: AsyncSession) -> None:
    resume_id = create_resume(client)

    resp = client.get(f"/api/v1/resumes/{resume_id}/export")

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF")
    assert resp.headers["content-disposition"] == (
        'attachment; filename="Lalit_Yadav_ML_Engineer_Resume.pdf"'
    )
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["x-page-count"] == "1"
    assert len(resp.headers["x-pdf-id"]) == 64

    events = await exported_events(db_session, resume_id)
    assert len(events) == 1
    assert events[0].props["filename"] == "Lalit_Yadav_ML_Engineer_Resume.pdf"
    assert events[0].props["pdf_id"] == resp.headers["x-pdf-id"]
    assert events[0].props["page_count"] == 1


async def test_export_reuses_the_preview_compile(
    client: TestClient, fake_compiler: FakeCompiler, db_session: AsyncSession
) -> None:
    resume_id = create_resume(client)
    preview = client.post(f"/api/v1/resumes/{resume_id}/compile").json()

    first = client.get(f"/api/v1/resumes/{resume_id}/export")
    second = client.get(f"/api/v1/resumes/{resume_id}/export")

    assert first.headers["x-pdf-id"] == preview["pdf_id"]
    assert len(fake_compiler.compiled) == 1  # previewed once, exported twice from cache
    events = await exported_events(db_session, resume_id)
    assert len(events) == 2  # every download counts
    assert all(e.props["cached"] is True for e in events)
    assert second.status_code == 200


def test_export_uses_utf8_filename_for_non_ascii_names(client: TestClient) -> None:
    resume_id = create_resume(client, role_label="SDE", name="राहुल शर्मा")

    resp = client.get(f"/api/v1/resumes/{resume_id}/export")

    assert resp.headers["content-disposition"] == (
        'attachment; filename="SDE_Resume.pdf"; '
        "filename*=UTF-8''%E0%A4%B0%E0%A4%BE%E0%A4%B9%E0%A5%81%E0%A4%B2_"
        "%E0%A4%B6%E0%A4%B0%E0%A5%8D%E0%A4%AE%E0%A4%BE_SDE_Resume.pdf"
    )


def test_export_missing_resume_is_404(client: TestClient) -> None:
    resp = client.get(f"/api/v1/resumes/{uuid.uuid4()}/export")

    assert resp.status_code == 404
    assert resp.json()["type"] == "not_found"


async def test_failed_export_records_no_event(
    client: TestClient, fake_compiler: FakeCompiler, db_session: AsyncSession
) -> None:
    fake_compiler.error = TexCompileError("! bad")
    resume_id = create_resume(client)

    resp = client.get(f"/api/v1/resumes/{resume_id}/export")

    assert resp.status_code == 422
    assert resp.json()["type"] == "compile_failed"
    assert await exported_events(db_session, resume_id) == []


def test_deleted_resume_cannot_be_exported(client: TestClient) -> None:
    resume_id = create_resume(client)
    client.delete(f"/api/v1/resumes/{resume_id}")

    assert client.get(f"/api/v1/resumes/{resume_id}/export").status_code == 404
