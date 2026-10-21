import asyncio
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db import get_engine, ping

router = APIRouter(tags=["health"])
log = structlog.get_logger()

DB_PING_TIMEOUT_S = 2.0


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "error"]


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse, "description": "A dependency is down"}},
)
async def health(
    response: Response, engine: Annotated[AsyncEngine, Depends(get_engine)]
) -> HealthResponse:
    try:
        await asyncio.wait_for(ping(engine), timeout=DB_PING_TIMEOUT_S)
    except Exception as exc:
        log.warning("health_db_failed", error=repr(exc))
        # 503 tells Docker / load balancers "don't send traffic here right now".
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="degraded", db="error")
    return HealthResponse(status="ok", db="ok")
