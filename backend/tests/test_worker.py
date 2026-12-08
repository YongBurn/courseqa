"""FR06：任务领取、租约恢复、重试上限与崩溃孤儿处理。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from courseqa.domains.qa.service import create_message_failed_for_orphans
from courseqa.infrastructure.database import create_engine_and_session
from courseqa.infrastructure.orm import (
    Job,
    JobStatus,
    JobType,
    MessageRole,
    QaMessage,
    QaSession,
)
from courseqa.worker.main import _heartbeat, claim_job, recover_expired
from tests.helpers import setup_course


def _async_insert(settings, factory):
    async def run():
        engine, session_factory = create_engine_and_session(settings)
        try:
            async with session_factory() as db:
                row = factory(db)
                await db.flush()
                await db.commit()
                return row
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _make_job(settings, course_id, teacher_id, **overrides):
    def factory(db):
        values = {
            "job_type": JobType.document_import,
            "course_id": course_id,
            "status": JobStatus.running,
            "attempts": 1,
            "max_attempts": 3,
            "created_by": teacher_id,
            "lease_until": datetime.now(UTC) - timedelta(seconds=30),
        }
        values.update(overrides)
        job = Job(**values)
        db.add(job)
        return job

    return _async_insert(settings, factory)


def test_expired_lease_is_requeued(client_factory, settings):
    ctx = setup_course(client_factory)
    job = _make_job(settings, uuid.UUID(ctx["course_id"]), uuid.UUID(ctx["teacher_id"]))
    engine, factory = create_engine_and_session(settings)

    async def run():
        try:
            count = await recover_expired(factory, settings)
            assert count == 1
            claimed = await claim_job(factory, settings, "test-worker")
            assert claimed is not None
            assert claimed.id == job.id
            assert claimed.status == JobStatus.running
            assert claimed.attempts == 2
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_expired_lease_over_max_attempts_fails(client_factory, settings):
    ctx = setup_course(client_factory)
    job = _make_job(settings, uuid.UUID(ctx["course_id"]), uuid.UUID(ctx["teacher_id"]))
    engine, factory = create_engine_and_session(settings)

    async def run():
        try:
            async with factory() as db:
                row = await db.get(Job, job.id)
                row.attempts = 3
                await db.commit()
            await recover_expired(factory, settings)
            async with factory() as db:
                row = await db.get(Job, job.id)
                assert row.status == JobStatus.failed
                assert row.last_error_code == "LEASE_EXPIRED"
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_malformed_job_retries_then_fails(client_factory, settings):
    ctx = setup_course(client_factory)
    job = _make_job(
        settings,
        uuid.UUID(ctx["course_id"]),
        uuid.UUID(ctx["teacher_id"]),
        status=JobStatus.queued,
        attempts=0,
        max_attempts=1,
        lease_until=None,
    )
    engine, factory = create_engine_and_session(settings)

    async def run():
        try:
            claimed = await claim_job(factory, settings, "test-worker")
            assert claimed is not None
            from courseqa.domains.documents.storage import Storage
            from courseqa.worker.main import execute_job

            await execute_job(factory, claimed, settings, Storage(settings.storage_path))
            async with factory() as db:
                row = await db.get(Job, job.id)
                assert row.status == JobStatus.failed
                assert row.last_error_code == "JOB_MALFORMED"
                assert row.attempts == 1
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_orphan_user_message_gets_failed_answer(client_factory, settings):
    ctx = setup_course(client_factory)
    engine, factory = create_engine_and_session(settings)

    async def run():
        try:
            async with factory() as db:
                session = QaSession(
                    course_id=uuid.UUID(ctx["course_id"]), user_id=uuid.UUID(ctx["student_id"])
                )
                db.add(session)
                await db.flush()
                db.add(
                    QaMessage(
                        session_id=session.id,
                        user_id=uuid.UUID(ctx["student_id"]),
                        course_id=uuid.UUID(ctx["course_id"]),
                        role=MessageRole.user,
                        content="孤儿问题",
                        idempotency_key=uuid.uuid4(),
                        created_at=datetime.now(UTC) - timedelta(minutes=20),
                    )
                )
                await db.commit()
            async with factory() as db:
                count = await create_message_failed_for_orphans(db)
            assert count == 1
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_heartbeat_upsert_is_idempotent(settings):
    engine, factory = create_engine_and_session(settings)

    async def run():
        from sqlalchemy import select

        from courseqa.infrastructure.orm import SystemStatus

        try:
            async with factory() as db:
                await _heartbeat(db, status="idle")
                await db.commit()
            async with factory() as db:
                await _heartbeat(db, status="running")
                await db.commit()
            async with factory() as db:
                rows = {
                    row.key: row.value
                    for row in (await db.execute(select(SystemStatus))).scalars()
                }
                assert rows["worker_status"] == "running"
                assert rows["worker_heartbeat"]
        finally:
            await engine.dispose()

    asyncio.run(run())
