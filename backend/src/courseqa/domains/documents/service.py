"""资料元数据、不可变版本、撤销与私有文件访问规则。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.config import Settings
from courseqa.domains.documents.pdf import validate_upload
from courseqa.domains.documents.storage import Storage
from courseqa.errors import NOT_FOUND, err
from courseqa.infrastructure.orm import (
    Course,
    Document,
    DocumentStatus,
    DocumentVersion,
    IndexVersion,
    Job,
    JobStatus,
    JobType,
    MemberRole,
    VersionStatus,
)


def _now() -> datetime:
    return datetime.now(UTC)


async def list_documents(
    db: AsyncSession, *, course: Course, role: MemberRole
) -> list[tuple[Document, DocumentVersion | None]]:
    documents = list(
        (
            await db.execute(
                select(Document)
                .where(Document.course_id == course.id)
                .order_by(Document.created_at.desc())
            )
        ).scalars()
    )
    results: list[tuple[Document, DocumentVersion | None]] = []
    allowed_versions = await active_version_ids(db, course)
    for document in documents:
        versions = list(
            (
                await db.execute(
                    select(DocumentVersion)
                    .where(DocumentVersion.document_id == document.id)
                    .order_by(DocumentVersion.version_no.desc())
                )
            ).scalars()
        )
        if role == MemberRole.teacher:
            results.append((document, versions[0] if versions else None))
        else:
            published = [v for v in versions if v.id in allowed_versions]
            if document.status == DocumentStatus.active and published:
                results.append((document, published[0]))
    return results


async def active_version_ids(db: AsyncSession, course: Course) -> set[uuid.UUID]:
    if course.active_index_id is None:
        return set()
    rows = (
        await db.execute(
            select(IndexVersion.version_id).where(
                IndexVersion.index_id == course.active_index_id
            )
        )
    ).scalars()
    return set(rows)


async def create_document(
    db: AsyncSession,
    *,
    course: Course,
    created_by: uuid.UUID,
    title: str,
    source: str,
    authorization_basis: str,
    external_processing_allowed: bool,
) -> Document:
    document = Document(
        course_id=course.id,
        title=title.strip()[:256],
        source=source.strip()[:256],
        authorization_basis=authorization_basis.strip()[:256],
        external_processing_allowed=external_processing_allowed,
        created_by=created_by,
    )
    db.add(document)
    await db.flush()
    return document


async def get_document(db: AsyncSession, document_id: uuid.UUID) -> Document:
    row = (
        await db.execute(select(Document).where(Document.id == document_id))
    ).scalar_one_or_none()
    if row is None:
        raise err(*NOT_FOUND)
    return row


async def latest_job(db: AsyncSession, version_id: uuid.UUID) -> Job | None:
    return (
        await db.execute(
            select(Job)
            .where(Job.version_id == version_id)
            .order_by(Job.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def upload_version(
    db: AsyncSession,
    *,
    document: Document,
    uploader_id: uuid.UUID,
    filename: str | None,
    content_type: str | None,
    data: bytes,
    settings: Settings,
    storage: Storage,
) -> tuple[DocumentVersion, Job, DocumentVersion | None]:
    info = validate_upload(
        filename=filename,
        content_type=content_type,
        data=data,
        max_bytes=settings.max_upload_bytes,
        max_pages=settings.max_pdf_pages,
    )
    duplicate = (
        await db.execute(
            select(DocumentVersion).where(
                DocumentVersion.document_id == document.id,
                DocumentVersion.sha256 == info.sha256,
            )
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        job = await latest_job(db, duplicate.id)
        if job is None:
            job = Job(
                job_type=JobType.document_import,
                course_id=document.course_id,
                version_id=duplicate.id,
                status=JobStatus.queued,
                max_attempts=settings.job_max_attempts,
                payload={"version_id": str(duplicate.id)},
                created_by=uploader_id,
            )
            db.add(job)
            await db.flush()
        return duplicate, job, duplicate

    same_file_other = (
        await db.execute(
            select(DocumentVersion)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                Document.course_id == document.course_id,
                Document.id != document.id,
                DocumentVersion.sha256 == info.sha256,
            )
            .limit(1)
        )
    ).scalar_one_or_none()

    max_no = (
        await db.execute(
            select(func.max(DocumentVersion.version_no)).where(
                DocumentVersion.document_id == document.id
            )
        )
    ).scalar_one()
    key = storage.new_key()
    storage.save(key, data)
    version = DocumentVersion(
        document_id=document.id,
        version_no=int(max_no or 0) + 1,
        storage_key=key,
        original_filename=(filename or "upload.pdf")[:256],
        sha256=info.sha256,
        byte_size=info.byte_size,
        page_count=info.page_count,
        status=VersionStatus.uploaded,
        created_by=uploader_id,
    )
    db.add(version)
    await db.flush()
    job = Job(
        job_type=JobType.document_import,
        course_id=document.course_id,
        version_id=version.id,
        status=JobStatus.queued,
        max_attempts=settings.job_max_attempts,
        payload={"version_id": str(version.id)},
        created_by=uploader_id,
    )
    db.add(job)
    await db.flush()
    return version, job, same_file_other


async def revoke_document(db: AsyncSession, document: Document) -> int:
    now = _now()
    document.status = DocumentStatus.revoked
    document.revoked_at = now
    versions = list(
        (
            await db.execute(
                select(DocumentVersion).where(DocumentVersion.document_id == document.id)
            )
        ).scalars()
    )
    for version in versions:
        version.status = VersionStatus.revoked
    version_ids = [version.id for version in versions]
    if version_ids:
        jobs = list(
            (
                await db.execute(
                    select(Job).where(
                        Job.version_id.in_(version_ids),
                        Job.status.in_([JobStatus.queued, JobStatus.running]),
                    )
                )
            ).scalars()
        )
        for job in jobs:
            job.status = JobStatus.cancelled
            job.finished_at = now
            job.lease_until = None
            job.last_error_code = "DOCUMENT_REVOKED"
            job.last_error_message = "资料已撤销，导入任务已取消"
    await db.flush()
    return len(versions)


async def version_for_viewer(
    db: AsyncSession, *, version_id: uuid.UUID, course: Course, role: MemberRole
) -> tuple[DocumentVersion, Document]:
    row = (
        await db.execute(
            select(DocumentVersion, Document)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(DocumentVersion.id == version_id, Document.course_id == course.id)
        )
    ).first()
    if row is None:
        raise err(*NOT_FOUND)
    version, document = row
    if document.status != DocumentStatus.active:
        raise err(*NOT_FOUND)
    if role != MemberRole.teacher:
        allowed = await active_version_ids(db, course)
        if version.id not in allowed:
            raise err(*NOT_FOUND)
    if version.status != VersionStatus.ready:
        raise err(*NOT_FOUND)
    return version, document


async def document_for_viewer(
    db: AsyncSession, *, document_id: uuid.UUID, course: Course, role: MemberRole
) -> Document:
    document = await get_document(db, document_id)
    if document.course_id != course.id:
        raise err(*NOT_FOUND)
    if role != MemberRole.teacher and document.status != DocumentStatus.active:
        raise err(*NOT_FOUND)
    return document
