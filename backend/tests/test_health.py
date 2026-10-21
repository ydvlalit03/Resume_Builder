from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import create_engine, get_engine

UNREACHABLE_DB = "postgresql+psycopg://nobody:nopass@127.0.0.1:1/nodb"


@pytest.mark.integration
def test_health_ok_when_db_is_up(client: TestClient) -> None:
    resp = client.get("/api/v1/health")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "db": "ok"}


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
    assert resp.json() == {"status": "degraded", "db": "error"}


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
