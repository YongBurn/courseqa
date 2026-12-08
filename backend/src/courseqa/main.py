"""FastAPI application factory and local ASGI entrypoint。"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from courseqa.api import admin, audit, auth, courses, documents, feedback, indexes, jobs, meta, qa
from courseqa.api.health import router as health_router
from courseqa.config import Settings, get_settings
from courseqa.domains.documents.storage import Storage
from courseqa.errors import AppError, app_error_handler
from courseqa.infrastructure.database import create_engine_and_session
from courseqa.infrastructure.vector_type import detect_vector_mode

logger = logging.getLogger("courseqa.api")


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()
    engine, session_factory = create_engine_and_session(resolved)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = resolved
        app.state.session_factory = session_factory
        storage = Storage(resolved.storage_path)
        storage.ensure_ready()
        app.state.storage = storage
        try:
            async with engine.connect() as connection:
                await detect_vector_mode(connection)
        except SQLAlchemyError:
            logger.warning("Database not reachable during startup; readiness will report not_ready")
        try:
            yield
        finally:
            from courseqa.domains.qa.providers import close_client

            await close_client()
            await engine.dispose()

    app = FastAPI(
        title="课程资料混合检索与证据溯源问答系统 API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if resolved.environment != "production" else None,
        redoc_url=None,
        openapi_url="/openapi.json" if resolved.environment != "production" else None,
    )
    app.state.settings = resolved
    app.state.session_factory = session_factory

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.now = datetime.now(UTC)
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    app.add_exception_handler(AppError, app_error_handler)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        _ = exc
        return JSONResponse(
            status_code=422,
            content={
                "code": "VALIDATION_ERROR",
                "message": "请求参数不合法，请检查字段类型与范围。",
                "request_id": getattr(request.state, "request_id", None),
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        message = "请求的资源不存在。" if exc.status_code == 404 else "请求无法完成。"
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": code,
                "message": message,
                "request_id": getattr(request.state, "request_id", None),
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error request_id=%s", getattr(request.state, "request_id", None))
        _ = exc
        return JSONResponse(
            status_code=500,
            content={
                "code": "INTERNAL_ERROR",
                "message": "服务暂时无法完成请求，请稍后重试。",
                "request_id": getattr(request.state, "request_id", None),
            },
        )

    app.include_router(health_router)
    prefix = resolved.api_prefix
    for router in (
        auth.router,
        admin.router,
        courses.router,
        documents.router,
        jobs.router,
        indexes.router,
        qa.router,
        feedback.router,
        audit.router,
        meta.router,
    ):
        app.include_router(router, prefix=prefix)

    # 单进程演示时可直接由 API 托管已构建的前端；Docker 部署仍由 Nginx 提供静态文件。
    dist = resolved.project_root / "frontend" / "dist"
    if dist.is_dir() and (dist / "index.html").is_file():
        from fastapi.responses import FileResponse
        from fastapi.staticfiles import StaticFiles

        assets = dist / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith(("api/", "health/", "openapi", "docs", "redoc")):
                raise StarletteHTTPException(status_code=404, detail="Not Found")
            candidate = (dist / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and dist.resolve() in candidate.parents
            ):
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("courseqa.main:app", host="127.0.0.1", port=8000, reload=True)
