"""Database engine and the FastAPI dependencies that hand it to routes."""

from typing import cast

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def create_engine(database_url: str) -> AsyncEngine:
    # pool_pre_ping checks a pooled connection is still alive before using it,
    # so a Postgres restart doesn't surface as a random 500 on the next request.
    return create_async_engine(database_url, pool_pre_ping=True)


def get_engine(request: Request) -> AsyncEngine:
    """Dependency: the engine created at startup (see lifespan in main.py)."""
    return cast(AsyncEngine, request.app.state.engine)


async def ping(engine: AsyncEngine) -> None:
    """Raise if the database can't answer a trivial query."""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
