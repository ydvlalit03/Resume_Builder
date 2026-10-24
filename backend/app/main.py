"""App factory. Run locally with: uv run uvicorn app.main:app --reload --no-access-log"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import health, resumes, templates
from app.api.errors import register_error_handlers
from app.config import Settings, get_settings
from app.db import create_engine, create_session_factory
from app.logging_config import configure_logging
from app.middleware import request_context_middleware

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Startup: one engine (connection pool) for the whole process.
        app.state.engine = create_engine(settings.database_url)
        app.state.session_factory = create_session_factory(app.state.engine)
        yield
        # Shutdown: close pooled connections cleanly.
        await app.state.engine.dispose()

    app = FastAPI(title="Fresher Resume Builder API", version="0.1.0", lifespan=lifespan)
    app.middleware("http")(request_context_middleware)
    register_error_handlers(app)

    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(resumes.router, prefix=API_PREFIX)
    app.include_router(templates.router, prefix=API_PREFIX)
    return app


app = create_app()
