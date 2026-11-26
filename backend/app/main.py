"""App factory. Run locally with: uv run uvicorn app.main:app --reload --no-access-log"""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx2
from fastapi import FastAPI

from app.adapters.compiler_client import HttpCompilerClient
from app.adapters.github_client import GITHUB_API_URL, GitHubClient
from app.adapters.job_sources import (
    ADZUNA_API_URL,
    GREENHOUSE_API_URL,
    LEVER_API_URL,
    build_sources,
)
from app.adapters.llm_client import GROQ_BASE_URL, GroqClient, LLMClient, UnconfiguredLLMClient
from app.adapters.pdf_cache import PdfCache
from app.api import (
    ai,
    applications,
    github,
    health,
    jobs,
    match,
    metrics,
    resumes,
    tailor,
    templates,
)
from app.api import compile as compile_api
from app.api.deps import build_job_fetch_service
from app.api.errors import register_error_handlers
from app.config import Settings, get_settings
from app.db import create_engine, create_session_factory
from app.logging_config import configure_logging
from app.middleware import request_context_middleware
from app.services.job_fetch_service import run_on_schedule

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Startup: one engine (connection pool) for the whole process.
        app.state.engine = create_engine(settings.database_url)
        app.state.session_factory = create_session_factory(app.state.engine)
        # One HTTP connection pool to the compiler, reused by every request.
        compiler_http = httpx2.AsyncClient(
            base_url=settings.compiler_url, timeout=settings.compiler_timeout_s
        )
        app.state.compiler = HttpCompilerClient(compiler_http)
        app.state.pdf_cache = PdfCache(settings.pdf_cache_dir)
        llm_http = httpx2.AsyncClient(base_url=GROQ_BASE_URL, timeout=settings.llm_timeout_s)
        app.state.llm = build_llm_client(settings, llm_http)
        github_http = build_github_http(settings)
        app.state.github = GitHubClient(github_http)
        # Job sources (T5.4-T5.6): public JSON APIs, one pool each.
        greenhouse_http, lever_http, adzuna_http = job_http = [
            httpx2.AsyncClient(base_url=url, timeout=20.0)
            for url in (GREENHOUSE_API_URL, LEVER_API_URL, ADZUNA_API_URL)
        ]
        app.state.job_sources = build_sources(greenhouse_http, lever_http, adzuna_http, settings)
        scheduler: asyncio.Task[None] | None = None
        if settings.jobs_fetch_enabled and settings.env != "test":
            scheduler = asyncio.create_task(
                run_on_schedule(
                    app.state.session_factory,
                    lambda repo: build_job_fetch_service(app.state.job_sources, repo, settings),
                    timedelta(hours=settings.jobs_fetch_interval_hours),
                )
            )
        yield
        # Shutdown: stop the scheduler, close pooled connections cleanly.
        if scheduler is not None:
            scheduler.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await scheduler
        for client in job_http:
            await client.aclose()
        await github_http.aclose()
        await llm_http.aclose()
        await compiler_http.aclose()
        await app.state.engine.dispose()

    app = FastAPI(title="Fresher Resume Builder API", version="0.1.0", lifespan=lifespan)
    app.middleware("http")(request_context_middleware)
    register_error_handlers(app)

    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(resumes.router, prefix=API_PREFIX)
    app.include_router(templates.router, prefix=API_PREFIX)
    app.include_router(compile_api.router, prefix=API_PREFIX)
    app.include_router(ai.router, prefix=API_PREFIX)
    app.include_router(github.router, prefix=API_PREFIX)
    app.include_router(metrics.router, prefix=API_PREFIX)
    app.include_router(applications.router, prefix=API_PREFIX)
    app.include_router(match.router, prefix=API_PREFIX)
    app.include_router(tailor.router, prefix=API_PREFIX)
    app.include_router(jobs.router, prefix=API_PREFIX)
    return app


def build_llm_client(settings: Settings, http: httpx2.AsyncClient) -> LLMClient:
    if settings.groq_api_key is None or not settings.groq_api_key.get_secret_value():
        return UnconfiguredLLMClient()
    return GroqClient(http, settings.groq_api_key.get_secret_value(), settings.llm_model)


def build_github_http(settings: Settings) -> httpx2.AsyncClient:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if settings.github_token is not None and settings.github_token.get_secret_value():
        headers["Authorization"] = f"Bearer {settings.github_token.get_secret_value()}"
    return httpx2.AsyncClient(base_url=GITHUB_API_URL, headers=headers, timeout=10.0)


app = create_app()
