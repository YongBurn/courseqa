"""独立 worker：持久任务领取、租约续期、重试与恢复。

任务状态保存在 PostgreSQL，不依赖进程内队列；租约过期任务在启动与轮询时重新入队，
确定性解析错误不重试。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from courseqa.config import Settings, get_settings
from courseqa.domains.documents.storage import Storage
from courseqa.domains.indexing.service import build_index
from courseqa.domains.ingestion.service import DETERMINISTIC_CODES, process_version
from courseqa.errors import FORBIDDEN, AppError
from courseqa.infrastructure.database import create_engine_and_session
from courseqa.infrastructure.orm import (
    Document,
    DocumentStatus,
    DocumentVersion,
    IndexBuild,
    IndexStatus,
    Job,
    JobStatus,
    JobType,
    SystemStatus,
    VersionStatus,
)
from courseqa.infrastructure.vector_type import detect_vector_mode

logger = logging.getLogger("courseqa.worker")


def _now() -> datetime:
    return datetime.now(UTC)


def _worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"[:64]


async def _heartbeat(db: AsyncSession, *, status: str) -> None:
    """使用原子 upsert 写入心跳，避免 ORM 自动 flush 与并发 worker 的行锁冲突。"""
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    stamp = _now()
    for key, value in (("worker_heartbeat", stamp.isoformat()), ("worker_status", status)):
        statement = pg_insert(SystemStatus).values(
            key=key, value=value, updated_at=stamp
        )
        statement = statement.on_conflict_do_update(
            index_elements=[SystemStatus.key],
            set_={"value": statement.excluded.value, "updated_at": statement.excluded.updated_at},
        )
        await db.execute(statement)


async def _job_version_revoked(db: AsyncSession, job: Job) -> bool:
    if job.version_id is None:
        return False
    row = (
        await db.execute(
            select(DocumentVersion.status, Document.status)
            .select_from(DocumentVersion)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(DocumentVersion.id == job.version_id)
        )
    ).first()
    return bool(
        row
        and (
            row[0] == VersionStatus.revoked
            or row[1] == DocumentStatus.revoked
        )
    )


async def recover_expired(
    session_factory: async_sessionmaker[AsyncSession], settings: Settings
) -> int:
    """租约过期任务：未超次数回到 queued，超次数标记 failed。"""
    recovered = 0
    async with session_factory() as db:
        expired = list(
            (
                await db.execute(
                    select(Job).where(
                        Job.status == JobStatus.running, Job.lease_until < _now()
                    )
                )
            ).scalars()
        )
        for job in expired:
            recovered += 1
            if await _job_version_revoked(db, job):
                job.status = JobStatus.cancelled
                job.last_error_code = "DOCUMENT_REVOKED"
                job.last_error_message = "资料已撤销，任务已取消"
                job.finished_at = _now()
                job.lease_until = None
                continue
            if job.attempts >= job.max_attempts:
                job.status = JobStatus.failed
                job.last_error_code = "LEASE_EXPIRED"
                job.last_error_message = "任务租约多次过期，已停止重试"
                job.finished_at = _now()
                await _mark_version_failed(db, job, "INTERRUPTED")
            else:
                job.status = JobStatus.queued
                job.worker_id = None
                job.lease_until = None
                job.last_error_code = "LEASE_EXPIRED"
        await db.commit()
    return recovered


async def claim_job(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    worker_id: str,
) -> Job | None:
    async with session_factory() as db:
        job = (
            await db.execute(
                select(Job)
                .where(Job.status == JobStatus.queued)
                .order_by(Job.created_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if job is None:
            await _heartbeat(db, status="idle")
            await db.commit()
            return None
        job.status = JobStatus.running
        job.attempts += 1
        job.worker_id = worker_id
        job.started_at = _now()
        job.lease_until = _now() + timedelta(seconds=max(settings.job_lease_seconds, 120))
        await _heartbeat(db, status="running")
        await db.commit()
        return job


async def _renew_lease(
    session_factory: async_sessionmaker[AsyncSession],
    job_id: uuid.UUID,
    seconds: int,
    stop: asyncio.Event,
) -> None:
    interval = max(15, seconds // 3)
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
            return
        except TimeoutError:
            pass
        async with session_factory() as db:
            await db.execute(
                update(Job)
                .where(Job.id == job_id, Job.status == JobStatus.running)
                .values(lease_until=_now() + timedelta(seconds=max(seconds, 120)))
            )
            await db.commit()


async def _mark_version_failed(db: AsyncSession, job: Job, code: str) -> None:
    if job.job_type != JobType.document_import or job.version_id is None:
        return
    version = await db.get(DocumentVersion, job.version_id)
    if version is not None and version.status != VersionStatus.revoked:
        version.status = VersionStatus.failed
        version.error_code = code


async def _mark_index_failed(db: AsyncSession, job: Job, code: str) -> None:
    if job.job_type != JobType.index_build or job.index_id is None:
        return
    index = await db.get(IndexBuild, job.index_id)
    if index is not None and index.status == IndexStatus.building:
        index.status = IndexStatus.failed
        index.error_code = code


async def execute_job(
    session_factory: async_sessionmaker[AsyncSession],
    job: Job,
    settings: Settings,
    storage: Storage,
) -> None:
    lease_stop = asyncio.Event()
    renewer = asyncio.create_task(
        _renew_lease(session_factory, job.id, settings.job_lease_seconds, lease_stop)
    )
    try:
        async with session_factory() as db:
            fresh = await db.get(Job, job.id)
            if fresh is None:
                return
            if fresh.job_type == JobType.document_import:
                if fresh.version_id is None:
                    raise AppError("JOB_MALFORMED", "任务缺少版本编号", 500)
                await process_version(db, fresh.version_id, settings, storage)
                fresh.status = JobStatus.succeeded
                fresh.last_error_code = None
                fresh.last_error_message = None
            elif fresh.job_type == JobType.index_build:
                if fresh.index_id is None:
                    raise AppError("JOB_MALFORMED", "任务缺少索引编号", 500)
                await build_index(db, fresh.index_id)
                fresh.status = JobStatus.succeeded
                fresh.last_error_code = None
                fresh.last_error_message = None
            else:  # pragma: no cover - 枚举已限制
                raise AppError("JOB_TYPE_UNKNOWN", "未知任务类型", 500)
            fresh.finished_at = _now()
            fresh.lease_until = None
            await db.commit()
    except AppError as exc:
        await _record_failure(session_factory, job, exc, settings)
        if exc.code == FORBIDDEN[0]:
            logger.warning("Job %s stopped: %s", job.id, exc.code)
        else:
            logger.warning("Job %s failed: %s", job.id, exc.code)
    except Exception as exc:
        logger.exception("Job %s crashed", job.id)
        await _record_failure(
            session_factory,
            job,
            AppError("INTERNAL_ERROR", "任务处理发生内部错误", 500),
            settings,
        )
        _ = exc
    finally:
        lease_stop.set()
        with contextlib.suppress(asyncio.CancelledError):
            await renewer


async def _record_failure(
    session_factory: async_sessionmaker[AsyncSession],
    job: Job,
    exc: AppError,
    settings: Settings,
) -> None:
    async with session_factory() as db:
        fresh = await db.get(Job, job.id)
        if fresh is None:
            return
        if fresh.status == JobStatus.cancelled:
            return
        if exc.code == "FORBIDDEN" or await _job_version_revoked(db, fresh):
            fresh.status = JobStatus.cancelled
            fresh.finished_at = _now()
            fresh.lease_until = None
            fresh.last_error_code = "DOCUMENT_REVOKED"
            fresh.last_error_message = "资料已撤销，任务已取消"
            await db.commit()
            return
        non_retryable = exc.code in DETERMINISTIC_CODES or exc.status_code in (403, 404, 415, 422)
        if non_retryable or fresh.attempts >= fresh.max_attempts:
            fresh.status = JobStatus.failed
            fresh.finished_at = _now()
            fresh.lease_until = None
            fresh.last_error_code = exc.code
            fresh.last_error_message = exc.message[:512]
            await _mark_version_failed(db, fresh, exc.code)
            await _mark_index_failed(db, fresh, exc.code)
        else:
            fresh.status = JobStatus.queued
            fresh.lease_until = None
            fresh.worker_id = None
            fresh.last_error_code = exc.code
            fresh.last_error_message = exc.message[:512]
        await db.commit()


async def run() -> None:
    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
    storage = Storage(settings.storage_path)
    storage.ensure_ready()
    engine, session_factory = create_engine_and_session(settings)
    async with engine.connect() as connection:
        mode = await detect_vector_mode(connection)
    logger.info("Worker starting (vector mode=%s, id=%s)", mode, _worker_id())
    worker_id = _worker_id()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))

    recovered = await recover_expired(session_factory, settings)
    if recovered:
        logger.info("Recovered %s expired job(s)", recovered)
    from courseqa.domains.qa.service import create_message_failed_for_orphans

    async with session_factory() as db:
        orphans = await create_message_failed_for_orphans(db)
        if orphans:
            logger.info("Marked %s interrupted answer(s) as failed", orphans)
    async with session_factory() as db:
        await _heartbeat(db, status="idle")
        await db.commit()

    try:
        while not stop.is_set():
            job = await claim_job(session_factory, settings, worker_id)
            if job is None:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=settings.worker_poll_seconds)
                continue
            logger.info("Claimed job %s (%s, attempt %s)", job.id, job.job_type.value, job.attempts)
            await execute_job(session_factory, job, settings, storage)
            await recover_expired(session_factory, settings)
    finally:
        async with session_factory() as db:
            await _heartbeat(db, status="stopped")
            await db.commit()
        await engine.dispose()
        logger.info("Worker shutdown complete")


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
