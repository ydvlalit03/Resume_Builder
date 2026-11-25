import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db.models import (
    AIGeneration,
    Application,
    ApplicationEvent,
    BulletEvent,
    MetricEvent,
    Resume,
    TailorProposal,
)
from app.domain.applications import SUBMITTED


class ResumeNotFoundError(Exception):
    """Raised when a resume is not found or has been soft-deleted."""


class StaleVersionError(Exception):
    """Raised when an update fails because the version does not match (optimistic lock failure)."""

    def __init__(
        self,
        resume_id: uuid.UUID,
        expected_version: int,
        current_version: int | None = None,
    ) -> None:
        self.resume_id = resume_id
        self.expected_version = expected_version
        self.current_version = current_version
        curr = str(current_version) if current_version is not None else "unknown"
        super().__init__(
            f"Resume {resume_id} version conflict: "
            f"expected version {expected_version}, but current version is {curr}"
        )


class ResumeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        title: str,
        role_label: str,
        data: dict[str, Any],
        template_id: str = "jake_ats",
        duplicated_from: uuid.UUID | None = None,
        schema_version: int = 1,
    ) -> Resume:
        resume = Resume(
            title=title,
            role_label=role_label,
            data=data,
            template_id=template_id,
            duplicated_from=duplicated_from,
            schema_version=schema_version,
            version=1,
        )
        self.session.add(resume)
        await self.session.flush()
        return resume

    async def get(self, resume_id: uuid.UUID, include_deleted: bool = False) -> Resume | None:
        stmt = select(Resume).where(Resume.id == resume_id)
        if not include_deleted:
            stmt = stmt.where(Resume.deleted_at.is_(None))
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list(self, include_deleted: bool = False) -> list[Resume]:
        stmt = select(Resume).order_by(Resume.updated_at.desc())
        if not include_deleted:
            stmt = stmt.where(Resume.deleted_at.is_(None))
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def update_data(
        self,
        resume_id: uuid.UUID,
        expected_version: int,
        data: dict[str, Any],
    ) -> Resume:
        """Atomic update with optimistic locking.

        If the expected_version matches, increments version by 1 and returns the updated resume.
        If 0 rows were updated, raises StaleVersionError or ResumeNotFoundError.
        """
        stmt = (
            update(Resume)
            .where(
                Resume.id == resume_id,
                Resume.version == expected_version,
                Resume.deleted_at.is_(None),
            )
            .values(
                data=data,
                version=Resume.version + 1,
                updated_at=func.now(),
            )
            .returning(Resume)
        )
        result = await self.session.execute(stmt)
        updated_resume = result.scalar_one_or_none()

        if updated_resume is not None:
            return updated_resume

        # 0 rows affected - determine whether resume is missing or version was stale
        existing = await self.get(resume_id, include_deleted=True)
        if existing is None or existing.deleted_at is not None:
            raise ResumeNotFoundError(f"Resume {resume_id} not found")

        raise StaleVersionError(
            resume_id=resume_id,
            expected_version=expected_version,
            current_version=existing.version,
        )

    async def update_metadata(
        self,
        resume_id: uuid.UUID,
        title: str | None = None,
        role_label: str | None = None,
        template_id: str | None = None,
    ) -> Resume:
        values: dict[str, Any] = {}
        if title is not None:
            values["title"] = title
        if role_label is not None:
            values["role_label"] = role_label
        if template_id is not None:
            values["template_id"] = template_id

        if not values:
            resume = await self.get(resume_id)
            if resume is None:
                raise ResumeNotFoundError(f"Resume {resume_id} not found")
            return resume

        values["updated_at"] = func.now()
        stmt = (
            update(Resume)
            .where(Resume.id == resume_id, Resume.deleted_at.is_(None))
            .values(**values)
            .returning(Resume)
        )
        result = await self.session.execute(stmt)
        updated_resume = result.scalar_one_or_none()
        if updated_resume is None:
            raise ResumeNotFoundError(f"Resume {resume_id} not found")
        return updated_resume

    async def soft_delete(self, resume_id: uuid.UUID) -> bool:
        stmt = (
            update(Resume)
            .where(Resume.id == resume_id, Resume.deleted_at.is_(None))
            .values(deleted_at=func.now())
            .returning(Resume.id)
        )
        result = await self.session.execute(stmt)
        deleted = result.scalar_one_or_none() is not None
        if not deleted:
            raise ResumeNotFoundError(f"Resume {resume_id} not found")
        return True


class MetricRepository:
    """Append-only product metric events (HLD §5.2). Rows are never updated."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(
        self, name: str, resume_id: uuid.UUID | None = None, props: dict[str, Any] | None = None
    ) -> MetricEvent:
        event = MetricEvent(name=name, resume_id=resume_id, props=props or {})
        self.session.add(event)
        await self.session.flush()
        return event

    async def events_since(self, since: datetime, names: list[str]) -> list[MetricEvent]:
        stmt = select(MetricEvent).where(
            MetricEvent.created_at >= since, MetricEvent.name.in_(names)
        )
        return list((await self.session.execute(stmt.order_by(MetricEvent.created_at))).scalars())

    async def list_for_resume(
        self, resume_id: uuid.UUID, name: str | None = None
    ) -> list[MetricEvent]:
        stmt = select(MetricEvent).where(MetricEvent.resume_id == resume_id)
        if name is not None:
            stmt = stmt.where(MetricEvent.name == name)
        result = await self.session.execute(stmt.order_by(MetricEvent.created_at))
        return list(result.scalars().all())


class GenerationNotFoundError(Exception):
    """Raised when an AI generation id does not exist."""


class AIRepository:
    """AI generations and what the user did with each bullet (HLD §5.2)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_generation(self, **fields: Any) -> AIGeneration:
        generation = AIGeneration(**fields)
        self.session.add(generation)
        await self.session.flush()
        return generation

    async def get_generation(self, generation_id: uuid.UUID) -> AIGeneration:
        generation = await self.session.get(AIGeneration, generation_id)
        if generation is None:
            raise GenerationNotFoundError(f"AI generation {generation_id} not found")
        return generation

    async def record_event(
        self,
        generation_id: uuid.UUID,
        bullet_index: int,
        action: str,
        final_text: str | None = None,
        similarity: float | None = None,
    ) -> BulletEvent:
        event = BulletEvent(
            generation_id=generation_id,
            bullet_index=bullet_index,
            action=action,
            final_text=final_text,
            similarity=similarity,
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def calls_since(self, since: datetime) -> int:
        """Model calls made since `since` (re-prompts count), for the daily cap."""
        stmt = select(func.coalesce(func.sum(AIGeneration.attempts), 0)).where(
            AIGeneration.created_at >= since
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def generations_since(self, since: datetime) -> list[AIGeneration]:
        stmt = select(AIGeneration).where(AIGeneration.created_at >= since)
        return list((await self.session.execute(stmt)).scalars().all())

    async def final_actions_since(self, since: datetime) -> list[BulletEvent]:
        """The latest event per generated bullet, for generations made since `since`."""
        recent = select(AIGeneration.id).where(AIGeneration.created_at >= since)
        stmt = (
            select(BulletEvent)
            .where(BulletEvent.generation_id.in_(recent))
            .ext(distinct_on(BulletEvent.generation_id, BulletEvent.bullet_index))
            .order_by(
                BulletEvent.generation_id,
                BulletEvent.bullet_index,
                BulletEvent.created_at.desc(),
            )
        )
        return list((await self.session.execute(stmt)).scalars().all())


class ApplicationNotFoundError(Exception):
    """Raised when an application does not exist or was deleted."""


class ApplicationRepository:
    """Tracker rows plus their append-only stage history (T5.7)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, **fields: Any) -> Application:
        application = Application(**fields)
        if application.applied_at is None and application.stage in SUBMITTED:
            application.applied_at = func.now()
        self.session.add(application)
        await self.session.flush()
        self.session.add(
            ApplicationEvent(
                application_id=application.id, from_stage=None, to_stage=application.stage
            )
        )
        await self.session.flush()
        await self.session.refresh(application)
        return application

    async def get(self, application_id: uuid.UUID) -> Application:
        application = await self.session.get(Application, application_id)
        if application is None or application.deleted_at is not None:
            raise ApplicationNotFoundError(f"Application {application_id} not found")
        return application

    async def list_active(
        self, stage: str | None = None, resume_id: uuid.UUID | None = None
    ) -> list[Application]:
        stmt = select(Application).where(Application.deleted_at.is_(None))
        if stage is not None:
            stmt = stmt.where(Application.stage == stage)
        if resume_id is not None:
            stmt = stmt.where(Application.resume_id == resume_id)
        stmt = stmt.order_by(Application.updated_at.desc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def update(self, application_id: uuid.UUID, **fields: Any) -> Application:
        """Apply the given fields. A stage change is recorded in the history."""
        application = await self.get(application_id)
        new_stage = fields.pop("stage", None)
        for name, value in fields.items():
            setattr(application, name, value)
        if new_stage is not None and new_stage != application.stage:
            self.session.add(
                ApplicationEvent(
                    application_id=application.id,
                    from_stage=application.stage,
                    to_stage=new_stage,
                )
            )
            application.stage = new_stage
            if application.applied_at is None and new_stage in SUBMITTED:
                application.applied_at = func.now()
        application.updated_at = func.now()
        await self.session.flush()
        await self.session.refresh(application)
        return application

    async def soft_delete(self, application_id: uuid.UUID) -> None:
        application = await self.get(application_id)
        application.deleted_at = func.now()
        await self.session.flush()

    async def history(self, application_id: uuid.UUID) -> list[ApplicationEvent]:
        stmt = (
            select(ApplicationEvent)
            .where(ApplicationEvent.application_id == application_id)
            .order_by(ApplicationEvent.created_at, ApplicationEvent.id)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def submitted(self) -> list[Application]:
        """Active applications that were sent, oldest first. A "saved" card was not sent,
        even if it was given a date."""
        stmt = (
            select(Application)
            .where(
                Application.deleted_at.is_(None),
                Application.applied_at.is_not(None),
                Application.stage != "saved",
            )
            .order_by(Application.applied_at)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def all_events(self) -> list[ApplicationEvent]:
        stmt = select(ApplicationEvent).order_by(ApplicationEvent.created_at)
        return list((await self.session.execute(stmt)).scalars().all())


class TailorProposalNotFoundError(Exception):
    """No tailor proposal with this id."""


class TailorRepository:
    """Tailor proposals (T5.2). Applying one (T5.3) is the only update."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, **fields: Any) -> TailorProposal:
        proposal = TailorProposal(**fields)
        self.session.add(proposal)
        await self.session.flush()
        await self.session.refresh(proposal)
        return proposal

    async def get(self, proposal_id: uuid.UUID) -> TailorProposal:
        proposal = await self.session.get(TailorProposal, proposal_id)
        if proposal is None:
            raise TailorProposalNotFoundError(f"Tailor proposal {proposal_id} not found")
        return proposal

    async def mark_applied(
        self, proposal: TailorProposal, accepted: list[str], resume_id: uuid.UUID
    ) -> TailorProposal:
        proposal.status = "applied"
        proposal.accepted_edit_ids = accepted
        proposal.applied_resume_id = resume_id
        proposal.applied_at = func.now()
        await self.session.flush()
        await self.session.refresh(proposal)
        return proposal
