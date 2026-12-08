"""课程索引快照：构建、校验与原子发布。

发布事务锁定课程行并比较 expected_active_index_id；任何校验失败整体回滚，
旧活跃快照保持不变。快照一旦发布不可原地修改。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.config import Settings
from courseqa.domains.ingestion.embeddings import embedding_config
from courseqa.errors import (
    INDEX_CONFLICT,
    INDEX_NOT_READY,
    NOT_FOUND,
    VERSIONS_NOT_READY,
    err,
)
from courseqa.infrastructure.orm import (
    Chunk,
    Course,
    Document,
    DocumentStatus,
    DocumentVersion,
    IndexBuild,
    IndexStatus,
    IndexVersion,
    Job,
    JobStatus,
    JobType,
    VersionStatus,
)


def _config(settings: Settings, version_ids: list[uuid.UUID]) -> dict:
    return {
        "version_ids": [str(v) for v in version_ids],
        "chunk_mode": settings.chunk_mode,
        "chunk_target_tokens": settings.chunk_target_tokens,
        "chunk_overlap_tokens": settings.chunk_overlap_tokens,
        "embedding": embedding_config(settings),
        "ocr_backend": settings.ocr_backend,
        "bm25_top_k": settings.bm25_top_k,
        "vector_top_k": settings.vector_top_k,
        "rrf_constant": settings.rrf_constant,
        "final_top_k": settings.final_top_k,
    }


async def create_index(
    db: AsyncSession,
    *,
    course_id: uuid.UUID,
    version_ids: list[uuid.UUID],
    created_by: uuid.UUID,
    settings: Settings,
) -> tuple[IndexBuild, Job]:
    unique_ids = list(dict.fromkeys(version_ids))
    if not unique_ids:
        raise err(*VERSIONS_NOT_READY)
    rows = (
        await db.execute(
            select(DocumentVersion, Document)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(DocumentVersion.id.in_(unique_ids))
        )
    ).all()
    by_version = {version.id: (version, document) for version, document in rows}
    if len(by_version) != len(unique_ids):
        raise err(*VERSIONS_NOT_READY)
    seen_documents: set[uuid.UUID] = set()
    for version_id in unique_ids:
        version, document = by_version[version_id]
        if (
            document.course_id != course_id
            or document.status != DocumentStatus.active
            or version.status != VersionStatus.ready
        ):
            raise err(*VERSIONS_NOT_READY)
        if document.id in seen_documents:
            raise err(
                "DUPLICATE_DOCUMENT_VERSION",
                "同一资料在一次快照中只能选择一个版本。",
                422,
            )
        seen_documents.add(document.id)

    index = IndexBuild(
        course_id=course_id,
        version_ids=[str(v) for v in unique_ids],
        status=IndexStatus.building,
        config=_config(settings, unique_ids),
        created_by=created_by,
    )
    db.add(index)
    await db.flush()
    for version_id in unique_ids:
        db.add(IndexVersion(index_id=index.id, version_id=version_id))
    job = Job(
        job_type=JobType.index_build,
        course_id=course_id,
        index_id=index.id,
        status=JobStatus.queued,
        max_attempts=settings.job_max_attempts,
        payload={"index_id": str(index.id)},
        created_by=created_by,
    )
    db.add(job)
    await db.flush()
    return index, job


async def _snapshot_versions(
    db: AsyncSession, index: IndexBuild
) -> list[tuple[DocumentVersion, Document]]:
    rows = (
        await db.execute(
            select(DocumentVersion, Document)
            .join(Document, Document.id == DocumentVersion.document_id)
            .join(IndexVersion, IndexVersion.version_id == DocumentVersion.id)
            .where(IndexVersion.index_id == index.id)
        )
    ).all()
    return list(rows)


async def build_index(db: AsyncSession, index_id: uuid.UUID) -> int:
    index = (
        await db.execute(select(IndexBuild).where(IndexBuild.id == index_id))
    ).scalar_one_or_none()
    if index is None:
        raise err(*NOT_FOUND)
    if index.status not in (IndexStatus.building, IndexStatus.failed):
        raise err(*INDEX_NOT_READY)
    versions = await _snapshot_versions(db, index)
    if not versions or len(versions) != len(index.version_ids or []):
        index.status = IndexStatus.failed
        index.error_code = "VERSIONS_NOT_READY"
        await db.flush()
        raise err(*VERSIONS_NOT_READY)
    for version, document in versions:
        if version.status != VersionStatus.ready or document.status != DocumentStatus.active:
            index.status = IndexStatus.failed
            index.error_code = "VERSIONS_NOT_READY"
            await db.flush()
            raise err(*VERSIONS_NOT_READY)
    count = (
        await db.execute(
            select(func.count(Chunk.id)).where(
                Chunk.version_id.in_([version.id for version, _ in versions])
            )
        )
    ).scalar_one()
    if not count:
        index.status = IndexStatus.failed
        index.error_code = "NO_EXTRACTABLE_TEXT"
        await db.flush()
        raise err(*VERSIONS_NOT_READY)
    index.chunk_count = int(count)
    index.status = IndexStatus.ready
    index.error_code = None
    index.built_at = datetime.now(UTC)
    await db.flush()
    return int(count)


async def publish_index(
    db: AsyncSession, *, index_id: uuid.UUID, expected_active_index_id: uuid.UUID | None
) -> IndexBuild:
    index = (
        await db.execute(select(IndexBuild).where(IndexBuild.id == index_id))
    ).scalar_one_or_none()
    if index is None:
        raise err(*NOT_FOUND)
    course = (
        await db.execute(select(Course).where(Course.id == index.course_id).with_for_update())
    ).scalar_one()
    if index.status != IndexStatus.ready:
        raise err(*INDEX_NOT_READY)
    if course.active_index_id != expected_active_index_id:
        raise err(*INDEX_CONFLICT)
    if not index.chunk_count:
        raise err(*INDEX_NOT_READY)
    versions = await _snapshot_versions(db, index)
    if len(versions) != len(index.version_ids or []):
        raise err(*VERSIONS_NOT_READY)
    for version, document in versions:
        if version.status != VersionStatus.ready or document.status != DocumentStatus.active:
            raise err(*VERSIONS_NOT_READY)

    if course.active_index_id is not None:
        previous = (
            await db.execute(select(IndexBuild).where(IndexBuild.id == course.active_index_id))
        ).scalar_one_or_none()
        if previous is not None:
            previous.status = IndexStatus.superseded
    index.status = IndexStatus.published
    course.active_index_id = index.id
    await db.flush()
    return index
