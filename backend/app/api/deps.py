from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db.repo import ResumeRepository
from app.db import get_session
from app.services.render_service import RenderService, get_render_service
from app.services.template_registry import TemplateRegistry, get_template_registry

SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def get_resume_repo(
    session: SessionDep,
) -> ResumeRepository:
    return ResumeRepository(session)


ResumeRepoDep = Annotated[ResumeRepository, Depends(get_resume_repo)]
TemplateRegistryDep = Annotated[TemplateRegistry, Depends(get_template_registry)]
RenderServiceDep = Annotated[RenderService, Depends(get_render_service)]
