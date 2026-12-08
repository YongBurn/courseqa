"""Process liveness and dependency readiness endpoints."""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from courseqa.infrastructure.database import check_database

router = APIRouter(tags=["health"])
DatabaseCheck = Callable[[], Awaitable[bool]]


async def get_database_check(request: Request) -> DatabaseCheck:
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    return lambda: check_database(session_factory)


@router.get("/health/live")
async def liveness() -> dict[str, str]:
    return {"status": "alive"}


@router.get("/health/ready")
async def readiness(
    response: Response,
    database_check: Annotated[DatabaseCheck, Depends(get_database_check)],
) -> dict[str, str]:
    if not await database_check():
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready"}
    return {"status": "ready"}
