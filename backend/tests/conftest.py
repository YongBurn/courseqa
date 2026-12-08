"""测试夹具：独立测试库、逐用例清理、真实 HTTP 级客户端。"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from courseqa.config import Settings
from courseqa.domains.auth import security
from courseqa.infrastructure.orm import Base, User, UserRole

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

TEST_DB_URL = os.getenv(
    "COURSEQA_TEST_DATABASE_URL",
    "postgresql+asyncpg://courseqa:change-me-local@127.0.0.1:5433/courseqa_test",
)

ADMIN_PASSWORD = "Admin-pass-2026"


def _url_is_test(url: str) -> bool:
    return "/courseqa_test" in url


async def _prepare_schema() -> None:
    if not _url_is_test(TEST_DB_URL):
        raise RuntimeError("测试数据库名必须包含 courseqa_test，拒绝清理其他数据库")
    engine = create_async_engine(TEST_DB_URL, pool_pre_ping=True)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("DROP SCHEMA public CASCADE"))
            await connection.execute(text("CREATE SCHEMA public"))
            await connection.run_sync(Base.metadata.create_all)
            await connection.execute(
                text(
                    "TRUNCATE users, auth_sessions, courses, course_members, documents, "
                    "document_versions, pages, chunks, index_builds, index_versions, jobs, "
                    "qa_sessions, qa_messages, citations, feedback, audit_logs, system_status "
                    "RESTART IDENTITY CASCADE"
                )
            )
    finally:
        await engine.dispose()
    await _insert_admin()


async def _insert_admin() -> None:
    engine = create_async_engine(TEST_DB_URL, pool_pre_ping=True)
    try:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as db:
            db.add(
                User(
                    username="admin",
                    password_hash=security.hash_password(ADMIN_PASSWORD),
                    display_name="测试管理员",
                    role=UserRole.admin,
                )
            )
            await db.commit()
    finally:
        await engine.dispose()


async def _truncate() -> None:
    engine = create_async_engine(TEST_DB_URL, pool_pre_ping=True)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "TRUNCATE users, auth_sessions, courses, course_members, documents, "
                    "document_versions, pages, chunks, index_builds, index_versions, jobs, "
                    "qa_sessions, qa_messages, citations, feedback, audit_logs, system_status "
                    "RESTART IDENTITY CASCADE"
                )
            )
    finally:
        await engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def database_available() -> None:
    try:
        asyncio.run(_prepare_schema())
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"测试数据库不可用：{exc}")


@pytest.fixture(autouse=True)
def clean_database(database_available: None) -> None:
    asyncio.run(_truncate())
    asyncio.run(_insert_admin())
    from courseqa.domains.auth.service import _login_failures

    _login_failures.clear()


@pytest.fixture()
def settings() -> Settings:
    storage = Path(__file__).resolve().parents[1] / ".test-storage" / uuid.uuid4().hex
    storage.mkdir(parents=True, exist_ok=True)
    return Settings(
        environment="test",
        database_url=TEST_DB_URL,
        storage_root=storage,
        embedding_backend="hash",
        generation_backend="fake",
        model_endpoint_mode="local",
        cookie_secure=False,
        qa_rate_per_minute=1000,
        query_rewrite_enabled=False,
        sufficiency_enabled=False,
        claim_support_enabled=False,
        conflict_detection_enabled=False,
    )


@pytest.fixture()
def client(settings: Settings):
    from courseqa.main import create_app

    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def second_client(settings: Settings):
    from courseqa.main import create_app

    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def client_factory(settings: Settings):
    from contextlib import ExitStack

    from courseqa.main import create_app

    stack = ExitStack()

    def make() -> TestClient:
        return stack.enter_context(TestClient(create_app(settings)))

    yield make
    stack.close()


@pytest.fixture()
def client_with(settings: Settings):
    from contextlib import ExitStack

    from courseqa.main import create_app

    stack = ExitStack()

    def make(**overrides) -> TestClient:
        variant = settings.model_copy(update=overrides)
        return stack.enter_context(TestClient(create_app(variant)))

    yield make
    stack.close()


def login(client: TestClient, username: str, password: str) -> str:
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def headers(csrf: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf}


def create_user(client: TestClient, admin_csrf: str, username: str, role: str = "teacher", password: str = "User-pass-2026") -> str:
    response = client.post(
        "/api/v1/admin/users",
        json={
            "username": username,
            "password": password,
            "display_name": username,
            "role": role,
        },
        headers=headers(admin_csrf),
    )
    assert response.status_code == 201, response.text
    return response.json()["user"]["id"]


def create_course(client: TestClient, admin_csrf: str, teacher_id: str, name: str = "测试课程") -> str:
    response = client.post(
        "/api/v1/admin/courses",
        json={"name": name, "description": "", "teacher_id": teacher_id},
        headers=headers(admin_csrf),
    )
    assert response.status_code == 201, response.text
    return response.json()["course"]["id"]


@pytest.fixture(scope="session")
def demo_pdf_bytes() -> bytes:
    from pdfgen import build_pdf

    return build_pdf(
        title="测试用合成讲义",
        blocks=[
            "第3章 关系数据库与规范化",
            "关系模型用二维表表示实体。主键唯一标识元组，外键引用另一关系的主键。",
            "第三范式要求非主属性不传递依赖于候选键。BCNF 要求每个决定因素都是超键。",
            "事务具有原子性、一致性、隔离性和持久性，简称 ACID。",
        ],
    )


@pytest.fixture(scope="session")
def blank_pdf_bytes() -> bytes:
    from pdfgen import PdfBuilder

    builder = PdfBuilder()
    content = builder.add(builder.stream("", b"", compress=True))
    pages = builder.reserve()
    page = builder.add(
        f"<< /Type /Page /Parent {pages} 0 R /MediaBox [0 0 595 842] "
        f"/Resources << >> /Contents {content} 0 R >>".encode()
    )
    builder.set(pages, f"<< /Type /Pages /Kids [{page} 0 R] /Count 1 >>".encode())
    catalog = builder.add(f"<< /Type /Catalog /Pages {pages} 0 R >>".encode())
    return builder.build(catalog)


@pytest.fixture()
def run_jobs(settings: Settings):
    from courseqa.domains.documents.storage import Storage
    from courseqa.infrastructure.database import create_engine_and_session
    from courseqa.worker.main import claim_job, execute_job

    def run() -> int:
        async def _run() -> int:
            engine, factory = create_engine_and_session(settings)
            storage = Storage(settings.storage_path)
            count = 0
            try:
                while True:
                    job = await claim_job(factory, settings, "test-worker")
                    if job is None:
                        break
                    await execute_job(factory, job, settings, storage)
                    count += 1
            finally:
                await engine.dispose()
            return count

        return asyncio.run(_run())

    return run
