"""响应序列化：集中控制对外字段，避免泄漏内部错误与敏感内容。"""

from __future__ import annotations

import uuid

from courseqa.infrastructure.orm import (
    Course,
    CourseMember,
    Document,
    DocumentVersion,
    IndexBuild,
    Job,
    User,
)


def user_payload(user: User) -> dict:
    return {
        "id": str(user.id),
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role.value,
        "is_active": user.is_active,
    }


def course_payload(course: Course, membership: CourseMember | None = None) -> dict:
    return {
        "id": str(course.id),
        "name": course.name,
        "description": course.description,
        "is_enabled": course.is_enabled,
        "active_index_id": str(course.active_index_id) if course.active_index_id else None,
        "role": membership.role.value if membership else None,
        "created_at": course.created_at.isoformat() if course.created_at else None,
    }


def version_payload(version: DocumentVersion) -> dict:
    return {
        "version_id": str(version.id),
        "document_id": str(version.document_id),
        "version_no": version.version_no,
        "original_filename": version.original_filename,
        "sha256": version.sha256,
        "byte_size": version.byte_size,
        "page_count": version.page_count,
        "chunk_count": version.chunk_count,
        "status": version.status.value,
        "error_code": version.error_code,
        "created_at": version.created_at.isoformat() if version.created_at else None,
        "ready_at": version.ready_at.isoformat() if version.ready_at else None,
    }


def job_payload(job: Job | None) -> dict | None:
    if job is None:
        return None
    return {
        "job_id": str(job.id),
        "job_type": job.job_type.value,
        "status": job.status.value,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "error_code": job.last_error_code,
        "error_message": job.last_error_message,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def document_payload(
    document: Document,
    *,
    version: DocumentVersion | None,
    job: Job | None,
    include_authorization: bool,
) -> dict:
    payload = {
        "document_id": str(document.id),
        "course_id": str(document.course_id),
        "title": document.title,
        "source": document.source,
        "external_processing_allowed": document.external_processing_allowed,
        "status": document.status.value,
        "created_at": document.created_at.isoformat() if document.created_at else None,
        "revoked_at": document.revoked_at.isoformat() if document.revoked_at else None,
        "version": version_payload(version) if version else None,
        "job": job_payload(job),
    }
    if include_authorization:
        payload["authorization_basis"] = document.authorization_basis
    return payload


def index_payload(index: IndexBuild) -> dict:
    return {
        "index_id": str(index.id),
        "course_id": str(index.course_id),
        "status": index.status.value,
        "version_ids": index.version_ids,
        "chunk_count": index.chunk_count,
        "config": index.config,
        "error_code": index.error_code,
        "created_at": index.created_at.isoformat() if index.created_at else None,
        "built_at": index.built_at.isoformat() if index.built_at else None,
    }


def audit_payload(row) -> dict:
    return {
        "audit_id": str(row.id),
        "user_id": str(row.user_id) if row.user_id else None,
        "course_id": str(row.course_id) if row.course_id else None,
        "action": row.action,
        "object_type": row.object_type,
        "object_id": row.object_id,
        "request_id": row.request_id,
        "detail": row.detail,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def uuid_or_none(value: str | None) -> uuid.UUID | None:
    return uuid.UUID(value) if value else None
