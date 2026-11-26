import asyncio
import os
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.adapters.db.models import Base
from app.adapters.github_client import GitHubClient
from app.adapters.pdf_cache import PdfCache
from app.api.deps import get_compiler, get_github, get_llm, get_pdf_cache
from app.config import Settings, get_settings
from app.main import create_app
from tests.fakes import FakeCompiler, FakeGitHub, FakeLLMClient


def _use_test_database() -> None:
    """Point every test at its own database, never the dev one.

    Integration tests TRUNCATE their tables. Run against DATABASE_URL itself they would
    wipe the resumes and applications you use day to day, so tests use TEST_DATABASE_URL,
    or DATABASE_URL with "_test" appended to the database name, created on first run.
    """
    url = make_url(os.environ.get("TEST_DATABASE_URL") or Settings().database_url)
    if not os.environ.get("TEST_DATABASE_URL") and not (url.database or "").endswith("_test"):
        url = url.set(database=f"{url.database}_test")
    if not (url.database or "").endswith("_test"):
        raise RuntimeError(f"Refusing to run tests on '{url.database}': name must end in _test")
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    get_settings.cache_clear()

    admin = create_engine(
        url.set(drivername="postgresql+psycopg", database="postgres"),
        isolation_level="AUTOCOMMIT",
    )
    try:
        with admin.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
            ).scalar()
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    except Exception:
        pass
    finally:
        admin.dispose()


_use_test_database()

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@pytest.fixture(scope="session")
def engine() -> AsyncEngine:
    settings = get_settings()
    return create_async_engine(settings.database_url, pool_pre_ping=True)


@pytest.fixture
async def setup_tables(engine: AsyncEngine) -> AsyncIterator[None]:
    """Fresh tables for tests that touch Postgres (via `client` or `db_session`).

    Not autouse: pure unit tests (schema, escaping, rendering, cache...) must run without
    a database, e.g. `uv run pytest -m "not integration"`.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        tables = ", ".join(Base.metadata.tables)  # every table, so no test sees another's rows
        await conn.execute(text(f"TRUNCATE TABLE {tables} CASCADE"))


@pytest.fixture
def fake_compiler() -> FakeCompiler:
    return FakeCompiler()


@pytest.fixture
def fake_llm() -> FakeLLMClient:
    return FakeLLMClient()


@pytest.fixture
def fake_github() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def github(fake_github: FakeGitHub) -> GitHubClient:
    http = httpx2.AsyncClient(
        base_url="https://api.github.test", transport=httpx2.MockTransport(fake_github.handler)
    )
    return GitHubClient(http)


@pytest.fixture
def pdf_cache(tmp_path: Path) -> PdfCache:
    return PdfCache(tmp_path / "pdf-cache")


@pytest.fixture
def app(
    fake_compiler: FakeCompiler, pdf_cache: PdfCache, fake_llm: FakeLLMClient, github: GitHubClient
) -> FastAPI:
    app = create_app(Settings(env="test"))
    # API tests use an in-memory compiler and a per-test cache folder. The real sandboxed
    # compiler is exercised by tests/test_compile_integration.py and compiler/tests.
    app.dependency_overrides[get_compiler] = lambda: fake_compiler
    app.dependency_overrides[get_pdf_cache] = lambda: pdf_cache
    # No test ever calls a paid model. scripts/llm_smoke.py is the manual check (T3.1).
    app.dependency_overrides[get_llm] = lambda: fake_llm
    app.dependency_overrides[get_github] = lambda: github
    return app


@pytest.fixture
def client(app: FastAPI, setup_tables: None) -> Iterator[TestClient]:
    # Using TestClient as a context manager runs the lifespan (startup/shutdown).
    with TestClient(app) as c:
        yield c


@pytest.fixture
async def db_session(engine: AsyncEngine, setup_tables: None) -> AsyncIterator[AsyncSession]:
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    async with session_maker() as session:
        yield session
