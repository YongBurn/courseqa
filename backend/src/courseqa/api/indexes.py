"""索引快照构建、查询与原子发布。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from courseqa.api.deps import (
    CurrentUser,
    DbSession,
    SettingsDep,
    require_course,
    require_csrf,
    require_member,
)
from courseqa.api.schemas import IndexCreateRequest, PublishRequest
from courseqa.api.serializers import index_payload
from courseqa.domains.audit import service as audit
from courseqa.domains.indexing.service import create_index, publish_index
from courseqa.errors import FORBIDDEN, NOT_FOUND, err
from courseqa.infrastructure.orm import IndexBuild, MemberRole

router = APIRouter(tags=["indexes"])


@router.post(
    "/courses/{course_id}/indexes",
    status_code=202,
    dependencies=[Depends(require_csrf)],
)
async def create_course_index(
    course_id: uuid.UUID,
    payload: IndexCreateRequest,
    ctx: CurrentUser,
    db: DbSession,
    settings: SettingsDep,
    request: Request,
) -> dict:
    membership = await require_member(course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    course = await require_course(course_id, ctx, db)
    index, job = await create_index(
        db,
        course_id=course.id,
        version_ids=payload.version_ids,
        created_by=ctx.user_id,
        settings=settings,
    )
    audit.record(
        db,
        action="index_created",
        user_id=ctx.user_id,
        course_id=course.id,
        object_type="index",
        object_id=index.id,
        request_id=getattr(request.state, "request_id", None),
        detail={"count": len(payload.version_ids)},
    )
    await db.commit()
    from courseqa.api.serializers import job_payload

    return {"index": index_payload(index), "job": job_payload(job)}


@router.get("/courses/{course_id}/indexes")
async def list_course_indexes(course_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    membership = await require_member(course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    rows = list(
        (
            await db.execute(
                select(IndexBuild)
                .where(IndexBuild.course_id == course_id)
                .order_by(IndexBuild.created_at.desc())
                .limit(30)
            )
        ).scalars()
    )
    return {"items": [index_payload(row) for row in rows]}


async def _index_for_member(
    index_id: uuid.UUID, ctx: CurrentUser, db: DbSession
) -> IndexBuild:
    index = await db.get(IndexBuild, index_id)
    if index is None:
        raise err(*NOT_FOUND)
    await require_member(index.course_id, ctx, db)
    return index


@router.get("/indexes/{index_id}")
async def get_index(index_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    index = await _index_for_member(index_id, ctx, db)
    return {"index": index_payload(index)}


@router.post("/indexes/{index_id}/publish", dependencies=[Depends(require_csrf)])
async def publish(
    index_id: uuid.UUID,
    payload: PublishRequest,
    ctx: CurrentUser,
    db: DbSession,
    request: Request,
) -> dict:
    index = await _index_for_member(index_id, ctx, db)
    membership = await require_member(index.course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    published = await publish_index(
        db, index_id=index_id, expected_active_index_id=payload.expected_active_index_id
    )
    audit.record(
        db,
        action="index_published",
        user_id=ctx.user_id,
        course_id=published.course_id,
        object_type="index",
        object_id=published.id,
        request_id=getattr(request.state, "request_id", None),
        detail={"chunk_count": published.chunk_count},
    )
    await db.commit()
    return {"index": index_payload(published)}
