from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import create_engine, get_engine
from tests.fakes import FakeCompiler

# Every test here goes through `client`, which needs Postgres.
pytestmark = pytest.mark.integration

UNREACHABLE_DB = "postgresql+psycopg://nobody:nopass@127.0.0.1:1/nodb"


@pytest.mark.integration
def test_health_ok_when_db_is_up(client: TestClient) -> None:
    resp = client.get("/api/v1/health")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "db": "ok", "compiler": "ok"}


def test_health_503_when_db_is_down(app: FastAPI, client: TestClient) -> None:
    # Swap the real engine for one pointing at a closed port. This is dependency
    # injection paying off: the route doesn't change, only what it is given.
    async def unreachable_engine() -> AsyncIterator[object]:
        engine = create_engine(UNREACHABLE_DB)
        yield engine
        await engine.dispose()

    app.dependency_overrides[get_engine] = unreachable_engine

    resp = client.get("/api/v1/health")

    assert resp.status_code == 503
    assert resp.json() == {"status": "degraded", "db": "error", "compiler": "ok"}


@pytest.mark.integration
def test_health_degraded_but_200_when_compiler_is_down(
    client: TestClient, fake_compiler: FakeCompiler
) -> None:
    # Editing and saving still work without the compiler, so the API stays in rotation.
    fake_compiler.up = False

    resp = client.get("/api/v1/health")

    assert resp.status_code == 200
    assert resp.json() == {"status": "degraded", "db": "ok", "compiler": "error"}


def test_request_id_is_generated(client: TestClient) -> None:
    resp = client.get("/api/v1/health")

    assert len(resp.headers["X-Request-Id"]) == 32


def test_valid_incoming_request_id_is_echoed(client: TestClient) -> None:
    resp = client.get("/api/v1/health", headers={"X-Request-Id": "abc-123"})

    assert resp.headers["X-Request-Id"] == "abc-123"


def test_malformed_incoming_request_id_is_replaced(client: TestClient) -> None:
    resp = client.get("/api/v1/health", headers={"X-Request-Id": "bad id\nwith newline"})

    assert resp.headers["X-Request-Id"] != "bad id\nwith newline"
    assert len(resp.headers["X-Request-Id"]) == 32
