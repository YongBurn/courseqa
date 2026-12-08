"""持久任务查询与受控重试。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from courseqa.api.deps import CurrentUser, DbSession, require_csrf, require_member
from courseqa.api.serializers import job_payload
from courseqa.domains.audit import service as audit
from courseqa.errors import FORBIDDEN, JOB_NOT_RETRYABLE, NOT_FOUND, err
from courseqa.infrastructure.orm import (
    DocumentVersion,
    IndexBuild,
    IndexStatus,
    Job,
    JobStatus,
    JobType,
    MemberRole,
    VersionStatus,
)

router = APIRouter(tags=["jobs"])

NON_RETRYABLE = {
    "UNSUPPORTED_PDF",
    "INVALID_PDF",
    "NO_EXTRACTABLE_TEXT",
    "TOO_MANY_PAGES",
    "UPLOAD_TOO_LARGE",
    "VERSIONS_NOT_READY",
}


@router.get("/jobs/{job_id}")
async def get_job(job_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    job = await db.get(Job, job_id)
    if job is None:
        raise err(*NOT_FOUND)
    await require_member(job.course_id, ctx, db)
    return {"job": job_payload(job)}


@router.get("/courses/{course_id}/jobs")
async def list_course_jobs(course_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    membership = await require_member(course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    jobs = list(
        (
            await db.execute(
                select(Job)
                .where(Job.course_id == course_id)
                .order_by(Job.created_at.desc())
                .limit(50)
            )
        ).scalars()
    )
    return {"items": [job_payload(job) for job in jobs]}


@router.post("/jobs/{job_id}/retry", dependencies=[Depends(require_csrf)])
async def retry_job(
    job_id: uuid.UUID, ctx: CurrentUser, db: DbSession, request: Request
) -> dict:
    job = await db.get(Job, job_id)
    if job is None:
        raise err(*NOT_FOUND)
    membership = await require_member(job.course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    if job.status != JobStatus.failed:
        raise err("JOB_NOT_FAILED", "只有失败的任务可以重试。", 409)
    if job.last_error_code in NON_RETRYABLE:
        raise err(*JOB_NOT_RETRYABLE)
    job.status = JobStatus.queued
    job.attempts = 0
    job.started_at = None
    job.finished_at = None
    job.lease_until = None
    job.worker_id = None
    job.last_error_code = None
    job.last_error_message = None
    if job.job_type == JobType.document_import and job.version_id:
        version = await db.get(DocumentVersion, job.version_id)
        if version is not None:
            version.status = VersionStatus.uploaded
            version.error_code = None
    if job.job_type == JobType.index_build and job.index_id:
        index = await db.get(IndexBuild, job.index_id)
        if index is not None:
            index.status = IndexStatus.building
            index.error_code = None
    audit.record(
        db,
        action="job_retried",
        user_id=ctx.user_id,
        course_id=job.course_id,
        object_type="job",
        object_id=job.id,
        request_id=getattr(request.state, "request_id", None),
    )
    await db.commit()
    return {"job": job_payload(job)}
