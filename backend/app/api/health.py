import asyncio
from collections.abc import Awaitable
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.deps import CompilerDep
from app.db import get_engine, ping

router = APIRouter(tags=["health"])
log = structlog.get_logger()

DB_PING_TIMEOUT_S = 2.0
COMPILER_PING_TIMEOUT_S = 2.0


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "error"]
    compiler: Literal["ok", "error"]


async def _check(name: str, check: Awaitable[None], limit_s: float) -> Literal["ok", "error"]:
    try:
        await asyncio.wait_for(check, timeout=limit_s)
    except Exception as exc:
        log.warning(f"health_{name}_failed", error=repr(exc))
        return "error"
    return "ok"


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse, "description": "The database is down"}},
)
async def health(
    response: Response,
    engine: Annotated[AsyncEngine, Depends(get_engine)],
    compiler: CompilerDep,
) -> HealthResponse:
    db_state, compiler_state = await asyncio.gather(
        _check("db", ping(engine), DB_PING_TIMEOUT_S),
        _check("compiler", compiler.ping(), COMPILER_PING_TIMEOUT_S),
    )
    # 503 tells Docker / load balancers "don't send traffic here right now". Only the DB is
    # fatal: without the compiler, editing and saving still work, previews just fail.
    if db_state == "error":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    overall: Literal["ok", "degraded"] = (
        "ok" if db_state == "ok" and compiler_state == "ok" else "degraded"
    )
    return HealthResponse(status=overall, db=db_state, compiler=compiler_state)
