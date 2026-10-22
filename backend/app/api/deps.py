from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db.repo import ResumeRepository
from app.db import get_session

SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def get_resume_repo(
    session: SessionDep,
) -> ResumeRepository:
    return ResumeRepository(session)


ResumeRepoDep = Annotated[ResumeRepository, Depends(get_resume_repo)]
