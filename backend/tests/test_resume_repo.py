import json
import uuid
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db.repo import (
    ResumeNotFoundError,
    ResumeRepository,
    StaleVersionError,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def lalit_data() -> dict[str, Any]:
    fixture_path = FIXTURES_DIR / "lalit.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    return cast(dict[str, Any], data)


@pytest.mark.integration
async def test_create_and_get_resume(
    db_session: AsyncSession, lalit_data: dict[str, Any]
) -> None:
    repo = ResumeRepository(db_session)

    created = await repo.create(
        title="ML Engineer Resume",
        role_label="ML_Engineer",
        data=lalit_data,
        template_id="jake_ats",
    )

    assert created.id is not None
    assert created.version == 1
    assert created.schema_version == 1
    assert created.title == "ML Engineer Resume"
    assert created.role_label == "ML_Engineer"
    assert created.data["basics"]["name"] == "Lalit Yadav"
    assert created.deleted_at is None

    # Fetch it back
    fetched = await repo.get(created.id)
    assert fetched is not None
    assert fetched.id == created.id
    assert fetched.title == "ML Engineer Resume"


@pytest.mark.integration
async def test_list_resumes_excludes_soft_deleted(
    db_session: AsyncSession, lalit_data: dict[str, Any]
) -> None:
    repo = ResumeRepository(db_session)

    r1 = await repo.create(
        title="Resume 1",
        role_label="Role 1",
        data=lalit_data,
    )
    r2 = await repo.create(
        title="Resume 2",
        role_label="Role 2",
        data=lalit_data,
    )

    all_resumes = await repo.list()
    ids = [r.id for r in all_resumes]
    assert r1.id in ids
    assert r2.id in ids

    # Soft delete r1
    await repo.soft_delete(r1.id)

    active_resumes = await repo.list()
    active_ids = [r.id for r in active_resumes]
    assert r1.id not in active_ids
    assert r2.id in active_ids

    # With include_deleted=True
    with_deleted = await repo.list(include_deleted=True)
    all_ids = [r.id for r in with_deleted]
    assert r1.id in all_ids
    assert r2.id in all_ids


@pytest.mark.integration
async def test_optimistic_locking_success_bumps_version(
    db_session: AsyncSession, lalit_data: dict[str, Any]
) -> None:
    repo = ResumeRepository(db_session)

    created = await repo.create(
        title="Original",
        role_label="Role",
        data=lalit_data,
    )
    assert created.version == 1

    # Modify data
    updated_data = dict(lalit_data)
    updated_data["basics"] = dict(lalit_data["basics"])
    updated_data["basics"]["name"] = "Lalit Updated"

    updated = await repo.update_data(
        resume_id=created.id,
        expected_version=1,
        data=updated_data,
    )

    assert updated.version == 2
    assert updated.data["basics"]["name"] == "Lalit Updated"


@pytest.mark.integration
async def test_optimistic_locking_stale_version_conflict(
    db_session: AsyncSession, lalit_data: dict[str, Any]
) -> None:
    repo = ResumeRepository(db_session)

    created = await repo.create(
        title="Original",
        role_label="Role",
        data=lalit_data,
    )
    assert created.version == 1

    # Reader A successfully updates with expected_version = 1 -> version becomes 2
    updated_data_a = dict(lalit_data)
    updated_data_a["basics"] = dict(lalit_data["basics"])
    updated_data_a["basics"]["name"] = "Update A"
    await repo.update_data(
        resume_id=created.id,
        expected_version=1,
        data=updated_data_a,
    )

    # Reader B attempts to update using stale expected_version = 1 -> must fail
    updated_data_b = dict(lalit_data)
    updated_data_b["basics"] = dict(lalit_data["basics"])
    updated_data_b["basics"]["name"] = "Update B"

    with pytest.raises(StaleVersionError) as exc_info:
        await repo.update_data(
            resume_id=created.id,
            expected_version=1,
            data=updated_data_b,
        )

    err = exc_info.value
    assert err.resume_id == created.id
    assert err.expected_version == 1
    assert err.current_version == 2
    assert "version conflict" in str(err)


@pytest.mark.integration
async def test_update_nonexistent_resume_raises_not_found(
    db_session: AsyncSession, lalit_data: dict[str, Any]
) -> None:
    repo = ResumeRepository(db_session)
    random_id = uuid.uuid4()

    with pytest.raises(ResumeNotFoundError):
        await repo.update_data(
            resume_id=random_id,
            expected_version=1,
            data=lalit_data,
        )


@pytest.mark.integration
async def test_update_metadata(
    db_session: AsyncSession, lalit_data: dict[str, Any]
) -> None:
    repo = ResumeRepository(db_session)

    created = await repo.create(
        title="Old Title",
        role_label="Old_Role",
        data=lalit_data,
        template_id="jake_ats",
    )

    updated = await repo.update_metadata(
        resume_id=created.id,
        title="New Title",
        role_label="New_Role",
    )
    assert updated.title == "New Title"
    assert updated.role_label == "New_Role"
    assert updated.template_id == "jake_ats"


@pytest.mark.integration
async def test_soft_delete_lifecycle(
    db_session: AsyncSession, lalit_data: dict[str, Any]
) -> None:
    repo = ResumeRepository(db_session)

    created = await repo.create(
        title="To Delete",
        role_label="Delete_Role",
        data=lalit_data,
    )

    # Soft delete
    deleted = await repo.soft_delete(created.id)
    assert deleted is True

    # Standard get returns None
    assert await repo.get(created.id) is None

    # Get with include_deleted=True returns it
    deleted_rec = await repo.get(created.id, include_deleted=True)
    assert deleted_rec is not None
    assert deleted_rec.deleted_at is not None

    # Double soft delete raises ResumeNotFoundError
    with pytest.raises(ResumeNotFoundError):
        await repo.soft_delete(created.id)
